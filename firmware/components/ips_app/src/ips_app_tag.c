#include "ips_app_tag.h"
#include "ips_protocol.h"
#include "ips_radio.h"
#include "bmi160_driver.h"
#include "ips_health.h"
#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "esp_now.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "freertos/queue.h"
#include "driver/uart.h"

static const char *TAG = "tag_app";

/* ── Shared State ─────────────────────────────────────────────────── */

typedef struct {
    int8_t   r[IPS_ANCHOR_COUNT];           // son RSSI
    int64_t  t_last_us[IPS_ANCHOR_COUNT];   // son paket geliş zamanı
    uint32_t superframe_no;                  // son alınan sf
} rssi_state_t;

static rssi_state_t      s_rssi;
static SemaphoreHandle_t s_rssi_mux = NULL;

static QueueHandle_t s_imu_q     = NULL;  // bmi160_sample_t
static QueueHandle_t s_uart_tx_q = NULL;  // ips_frame_t (sadece USB modunda)

static tag_tx_mode_t     s_tx_mode = TAG_TX_BROADCAST;  // default broadcast

static ips_app_tag_stats_t s_stats = {0};

static volatile bool s_running = false;

/* ── Radio Handler (M1'den gelir, Core 0'da çalışabilir) ───────────── */

static void on_anchor_beacon(const ips_beacon_t *b, int8_t rssi, int64_t t_us) {
    if (b->anchor_id < 1 || b->anchor_id > IPS_ANCHOR_COUNT) return;
    uint8_t idx = b->anchor_id - 1;

    /* 10ms timeout: Mutex alınamazsa atla, kritik değil (bir sonraki beacon gelir) */
    if (xSemaphoreTake(s_rssi_mux, pdMS_TO_TICKS(10)) == pdTRUE) {
        s_rssi.r[idx] = rssi;
        s_rssi.t_last_us[idx] = t_us;
        if (b->is_sync_master) {
            s_rssi.superframe_no = b->superframe_no;
        }
        xSemaphoreGive(s_rssi_mux);
    }
}

/* ── tImuRead Task (100 Hz, Core 1) ───────────────────────────────── */

static void tag_imu_read_task(void *arg) {
    const TickType_t period = pdMS_TO_TICKS(10);  // 100 Hz
    TickType_t last_wake = xTaskGetTickCount();

    while (s_running) {
        bmi160_sample_t s;
        if (bmi160_read(&s) != ESP_OK) {
            // IMU missing/error: generate dummy sample with current timestamp
            memset(&s, 0, sizeof(s));
            s.t_us = esp_timer_get_time();
        }
        /* Queue dolu ise (pdFAIL dönerse) atla, timeout = 0 (non-blocking) */
        xQueueSend(s_imu_q, &s, 0);

        /* vTaskDelayUntil drift birikmesini önler, tam 100 Hz kalır */
        vTaskDelayUntil(&last_wake, period);
    }
    vTaskDelete(NULL);
}

/* ── ESP-NOW Broadcast (Broadcast Modu) ──────────────────────────────────── */

static void send_tag_frame_via_espnow(const ips_frame_t *f) {
    ips_bridge_tag_payload_t payload = {
        .source_anchor_id   = 0,     // 0 = tag
        .rssi_seen_by_bridge = 0,    // bridge tarafında doldurulur
        .timestamp_us       = f->timestamp_us,
    };
    memcpy(payload.rssi,  f->rssi,  sizeof(payload.rssi));
    memcpy(payload.accel, f->accel, sizeof(payload.accel));
    memcpy(payload.gyro,  f->gyro,  sizeof(payload.gyro));

    static const uint8_t broadcast_mac[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    esp_now_send(broadcast_mac, (const uint8_t *)&payload, sizeof(payload));
}

/* ── tFramePack Task (100 Hz, Core 1) ───────────────────────────────────── */

static void tag_frame_pack_task(void *arg) {
    const int64_t rssi_timeout_us = 200 * 1000;  // 200 ms timeout

    while (s_running) {
        bmi160_sample_t imu;
        /* IMU sample’ı gelene kadar max 100ms bekle */
        if (xQueueReceive(s_imu_q, &imu, pdMS_TO_TICKS(100)) != pdTRUE) {
            continue;  // IMU stream stuck — bir sonraki sample bekle
        }

        ips_frame_t f = {0};
        f.magic[0] = IPS_FRAME_MAGIC_0;
        f.magic[1] = IPS_FRAME_MAGIC_1;
        f.timestamp_us = (uint32_t)(imu.t_us & 0xFFFFFFFF);

        /* RSSI snapshot (mutex korumalı) */
        int64_t now = imu.t_us;
        if (xSemaphoreTake(s_rssi_mux, pdMS_TO_TICKS(5)) == pdTRUE) {
            for (int i = 0; i < IPS_ANCHOR_COUNT; i++) {
                if (s_rssi.t_last_us[i] == 0 ||
                    (now - s_rssi.t_last_us[i]) > rssi_timeout_us) {
                    f.rssi[i] = IPS_RSSI_INVALID;
                    s_stats.rssi_timeouts[i]++;
                } else {
                    f.rssi[i] = s_rssi.r[i];
                }
            }
            xSemaphoreGive(s_rssi_mux);
        } else {
            /* Mutex alınamadı, tüm RSSI’leri invalid yap */
            for (int i = 0; i < IPS_ANCHOR_COUNT; i++) {
                f.rssi[i] = IPS_RSSI_INVALID;
            }
        }

        f.accel[0] = imu.accel[0];
        f.accel[1] = imu.accel[1];
        f.accel[2] = imu.accel[2];
        f.gyro[0]  = imu.gyro[0];
        f.gyro[1]  = imu.gyro[1];
        f.gyro[2]  = imu.gyro[2];

        /* CRC byte 2..21 üzerinde (magic + crc byte’ı kapsam dışı) */
        f.crc8 = ips_crc8((const uint8_t *)&f + 2, IPS_FRAME_SIZE - 3);

        s_stats.frames_built++;

        if (s_tx_mode == TAG_TX_USB) {
            /* USB modu — M4 mevcut aklış: uart_tx_q’ya iter */
            if (xQueueSend(s_uart_tx_q, &f, 0) != pdTRUE) {
                s_stats.frames_dropped++;
            }
        } else {
            /* Broadcast modu — ESP-NOW */
            send_tag_frame_via_espnow(&f);
            s_stats.frames_sent++;
        }
    }
    vTaskDelete(NULL);
}

/* ── tUartTx Task (Core 1) ────────────────────────────────────────── */

static void tag_uart_tx_task(void *arg) {
    while (s_running) {
        ips_frame_t f;
        if (xQueueReceive(s_uart_tx_q, &f, pdMS_TO_TICKS(100)) == pdTRUE) {
            int n = uart_write_bytes(UART_NUM_0, (const char *)&f, sizeof(f));
            if (n == sizeof(f)) {
                s_stats.frames_sent++;
            } else {
                s_stats.uart_errors++;
            }
        }
    }
    vTaskDelete(NULL);
}

/* ── UART Konfigürasyon ───────────────────────────────────────────── */

static esp_err_t uart_setup_high_baud(void) {
    uart_config_t cfg = {
        .baud_rate = IPS_UART_BAUD,    // 921600
        .data_bits = UART_DATA_8_BITS,
        .parity = UART_PARITY_DISABLE,
        .stop_bits = UART_STOP_BITS_1,
        .flow_ctrl = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_APB,
    };
    ESP_ERROR_CHECK(uart_param_config(UART_NUM_0, &cfg));
    // TX buffer 2048, RX buffer minimum (PC'den veri beklemiyoruz)
    ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0, 256, 2048, 0, NULL, 0));
    return ESP_OK;
}

/* ── Public API ───────────────────────────────────────────────────── */

esp_err_t ips_app_tag_start(const ips_config_t *cfg) {
    if (s_running) return ESP_OK;

    // TX modunu NVS'den oku
    s_tx_mode = (tag_tx_mode_t)cfg->tag_tx_mode;
    ESP_LOGI(TAG, "Tag TX mode: %s",
              s_tx_mode == TAG_TX_USB ? "USB" : "BROADCAST");

    // Shared state
    s_rssi_mux = xSemaphoreCreateMutex();
    if (!s_rssi_mux) return ESP_ERR_NO_MEM;

    s_imu_q = xQueueCreate(8, sizeof(bmi160_sample_t));
    if (!s_imu_q) return ESP_ERR_NO_MEM;

    if (s_tx_mode == TAG_TX_USB) {
        s_uart_tx_q = xQueueCreate(32, sizeof(ips_frame_t));
        if (!s_uart_tx_q) return ESP_ERR_NO_MEM;
    }

    /* State sıfırlama */
    for (int i = 0; i < IPS_ANCHOR_COUNT; i++) {
        s_rssi.r[i] = IPS_RSSI_INVALID;
        s_rssi.t_last_us[i] = 0;
    }
    s_rssi.superframe_no = 0;
    memset(&s_stats, 0, sizeof(s_stats));

    // Radio handler register (M1)
    ESP_ERROR_CHECK(ips_radio_register_handler(on_anchor_beacon));

    if (s_tx_mode == TAG_TX_USB) {
        // USB modu: yüksek baud + log suppress (M4 mevcut aklış)
        ESP_ERROR_CHECK(uart_setup_high_baud());
        esp_log_level_set("*", ESP_LOG_NONE);
    }
    // Broadcast modu: log korunur (UART'a göndermiyor, debug için yararlı)

    s_running = true;

    xTaskCreatePinnedToCore(tag_imu_read_task,   "tImuRead",   4096, NULL, 4, NULL, 1);
    xTaskCreatePinnedToCore(tag_frame_pack_task, "tFramePack", 4096, NULL, 3, NULL, 1);

    // tUartTx sadece USB modunda — broadcast modunda gereksiz
    if (s_tx_mode == TAG_TX_USB) {
        xTaskCreatePinnedToCore(tag_uart_tx_task, "tUartTx", 4096, NULL, 3, NULL, 1);
    }

    ips_health_start_tag();   // tHealth task’i de başlat

    return ESP_OK;
}

void ips_app_tag_stop(void) {
    s_running = false;
    vTaskDelay(pdMS_TO_TICKS(150)); // tasklarin kapanmasi icin sure
    
    if (s_rssi_mux) {
        vSemaphoreDelete(s_rssi_mux);
        s_rssi_mux = NULL;
    }
    if (s_imu_q) {
        vQueueDelete(s_imu_q);
        s_imu_q = NULL;
    }
    if (s_uart_tx_q) {
        vQueueDelete(s_uart_tx_q);
        s_uart_tx_q = NULL;
    }
    // UART deinit
    uart_driver_delete(UART_NUM_0);
}

void ips_app_tag_get_stats(ips_app_tag_stats_t *out) {
    if (out) *out = s_stats;
}

void ips_app_tag_snapshot_rssi(ips_rssi_snapshot_t *out) {
    if (!out) return;
    if (s_rssi_mux && xSemaphoreTake(s_rssi_mux, pdMS_TO_TICKS(5)) == pdTRUE) {
        memcpy(out->r,         s_rssi.r,         sizeof(out->r));
        memcpy(out->t_last_us, s_rssi.t_last_us, sizeof(out->t_last_us));
        out->superframe_no = s_rssi.superframe_no;
        xSemaphoreGive(s_rssi_mux);
    } else {
        memset(out, 0, sizeof(*out));
        for (int i = 0; i < IPS_ANCHOR_COUNT; i++) {
            out->r[i] = IPS_RSSI_INVALID;
        }
    }
}

