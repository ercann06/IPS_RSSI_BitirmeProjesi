/**
 * @file ips_tdma_slave.c
 * @brief TDMA Slave — M2.b (A2, A3, A4 için)
 *
 * Mimari:
 *   - M1'den gelen radio_recv_handler tetiklenir (anchor beacon geldi)
 *   - Eğer gelen master (A1) ise -> oneshot timer kur: (id-1)*25ms sonra
 *   - Timer dolunca -> tSlotTx task uyanır -> broadcast
 *   - Watchdog: 300ms (3 sf) master gelmezse free-running (kendi 100ms periyodu)
 */

#include "ips_tdma.h"
#include "ips_radio.h"
#include "ips_protocol.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"

static const char *TAG = "tdma_s";

/* ── Modül State ─────────────────────────────────────────────────── */
static uint8_t            s_anchor_id       = 0;
static SemaphoreHandle_t  s_tx_sem          = NULL;
static esp_timer_handle_t s_slot_timer      = NULL; /* oneshot: sync gelince çalışır */
static esp_timer_handle_t s_free_timer      = NULL; /* periodic: master yoksa çalışır */
static TaskHandle_t       s_tx_task         = NULL;
static TaskHandle_t       s_wd_task         = NULL;

static volatile bool      s_running         = false;
static volatile bool      s_free_running    = true; /* başta master gelene kadar free-running sayalım */
static volatile int64_t   s_last_sync_us    = 0;
static volatile uint32_t  s_last_master_sf  = 0;

/* ── ISR Callback'leri ───────────────────────────────────────────── */

static void IRAM_ATTR on_slot_timer_isr(void *arg) {
    BaseType_t higher_woken = pdFALSE;
    xSemaphoreGiveFromISR(s_tx_sem, &higher_woken);
    if (higher_woken == pdTRUE) {
        portYIELD_FROM_ISR();
    }
}

static void IRAM_ATTR on_free_timer_isr(void *arg) {
    BaseType_t higher_woken = pdFALSE;
    xSemaphoreGiveFromISR(s_tx_sem, &higher_woken);
    if (higher_woken == pdTRUE) {
        portYIELD_FROM_ISR();
    }
}

/* ── Radio Recv Handler (Master Sync Alımı) ───────────────────────── */
static void slave_recv_handler(const ips_beacon_t *b, int8_t rssi, int64_t t_us) {
    (void)rssi;
    (void)t_us;

    /* Sadece master (A1) ilgimizi çeker */
    if (b->is_sync_master == 0 || b->anchor_id != 1) return;

    int64_t now = esp_timer_get_time();
    s_last_sync_us = now;
    s_last_master_sf = b->superframe_no;

    if (s_free_running) {
        ESP_LOGI(TAG, "Re-sync acquired (sf=%lu)", (unsigned long)b->superframe_no);
        esp_timer_stop(s_free_timer); /* periodic timer'ı iptal et */
        s_free_running = false;
    }

    /* Slot hesabı: A2 -> offset 25ms, A3 -> 50ms, A4 -> 75ms */
    uint32_t offset_us = (s_anchor_id - 1) * IPS_SLOT_MS * 1000U;

    esp_timer_stop(s_slot_timer); /* Önceki oneshot timer'ı durdur */
    esp_timer_start_once(s_slot_timer, offset_us);
}

/* ── tSlotTx Task (Beacon Gönderme) ───────────────────────────────── */
static void slot_tx_task(void *arg) {
    ESP_LOGI(TAG, "Slave slot TX task started, anchor_id=%d", s_anchor_id);

    ips_beacon_t beacon = {
        .magic = IPS_BEACON_MAGIC,
        .anchor_id = s_anchor_id,
        .is_sync_master = 0,
        .superframe_no = 0,
        .tx_power_idx = 7,
        .battery_pct = 100,
        .reserved = {0, 0, 0},
    };

    while (s_running) {
        if (xSemaphoreTake(s_tx_sem, pdMS_TO_TICKS(500)) == pdTRUE) {
            if (s_free_running) {
                /* Free-running: kendimiz ilerletiyoruz */
                beacon.superframe_no++;
            } else {
                /* Master'a kilitliyiz: master'ın sf_no'sunu aynen kullan */
                beacon.superframe_no = s_last_master_sf;
            }

            esp_err_t err = ips_radio_broadcast(&beacon);
            if (err != ESP_OK) {
                ESP_LOGW(TAG, "broadcast fail: %s", esp_err_to_name(err));
            }
        }
    }

    ESP_LOGI(TAG, "Slot TX task exiting");
    vTaskDelete(NULL);
}

/* ── Watchdog Task (Sync Loss Tespiti) ────────────────────────────── */
static void watchdog_task(void *arg) {
    const TickType_t period = pdMS_TO_TICKS(100); /* 10 Hz polling */
    while (s_running) {
        int64_t now = esp_timer_get_time();
        int64_t gap = now - s_last_sync_us;

        /* Eger sync yoksa ve gap 300ms'yi (3 superframe) aşarsa free-running mode */
        if (!s_free_running && gap > (300 * 1000LL)) {
            ESP_LOGW(TAG, "Sync loss (gap=%lldms) — free-running mode", (long long)(gap / 1000));
            s_free_running = true;
            
            /* Kendi periyodik timer'ını baslat (100ms) */
            esp_timer_start_periodic(s_free_timer, IPS_SUPERFRAME_MS * 1000U);
        }

        vTaskDelay(period);
    }

    ESP_LOGI(TAG, "Watchdog task exiting");
    vTaskDelete(NULL);
}

/* ── Public API ───────────────────────────────────────────────────── */

esp_err_t ips_tdma_slave_start(uint8_t anchor_id) {
    if (s_running) return ESP_OK;

    if (anchor_id < 2 || anchor_id > IPS_ANCHOR_COUNT) {
        ESP_LOGE(TAG, "Invalid slave anchor_id=%d", anchor_id);
        return ESP_ERR_INVALID_ARG;
    }

    s_anchor_id = anchor_id;
    s_running = true;
    s_free_running = true; /* İlk basta master yok varsay, watchdog ilk sync ile düzeltecek */
    s_last_sync_us = -1000000; /* Çok eski */

    s_tx_sem = xSemaphoreCreateBinary();
    if (!s_tx_sem) return ESP_ERR_NO_MEM;

    /* Slot Timer (Oneshot - master beacon geldiginde calistirilir) */
    esp_timer_create_args_t slot_cfg = {
        .callback = on_slot_timer_isr,
        .dispatch_method = ESP_TIMER_ISR,
        .name = "tdma_slot",
        .skip_unhandled_events = false,
    };
    ESP_ERROR_CHECK(esp_timer_create(&slot_cfg, &s_slot_timer));

    /* Free-Running Timer (Periodic - master koptugunda calisir) */
    esp_timer_create_args_t free_cfg = {
        .callback = on_free_timer_isr,
        .dispatch_method = ESP_TIMER_ISR,
        .name = "tdma_free",
        .skip_unhandled_events = false,
    };
    ESP_ERROR_CHECK(esp_timer_create(&free_cfg, &s_free_timer));

    /* Kendi radio receiver handler'ımızı takıyoruz */
    ips_radio_register_handler(slave_recv_handler);

    /* Free-running baslat */
    ESP_ERROR_CHECK(esp_timer_start_periodic(s_free_timer, IPS_SUPERFRAME_MS * 1000U));

    /* Task'leri yarat */
    xTaskCreatePinnedToCore(slot_tx_task, "tSlotTx", 3072, NULL, 5, &s_tx_task, 0);
    xTaskCreatePinnedToCore(watchdog_task, "tWdSync", 2048, NULL, 3, &s_wd_task, 1);

    ESP_LOGI(TAG, "Slave started (id=%d)", s_anchor_id);
    return ESP_OK;
}

void ips_tdma_slave_stop(void) {
    if (!s_running) return;
    s_running = false;

    if (s_slot_timer) { esp_timer_stop(s_slot_timer); esp_timer_delete(s_slot_timer); s_slot_timer = NULL; }
    if (s_free_timer) { esp_timer_stop(s_free_timer); esp_timer_delete(s_free_timer); s_free_timer = NULL; }

    if (s_tx_sem) {
        xSemaphoreGive(s_tx_sem);
        vTaskDelay(pdMS_TO_TICKS(20));
        vSemaphoreDelete(s_tx_sem);
        s_tx_sem = NULL;
    }

    /* Receiver handler pointer'ı resetlenmez cunku ips_radio API'sinde null atama garantisi yok, 
     * ama baska role gecerse uzerine yazilabilir. */
     
    s_tx_task = NULL;
    s_wd_task = NULL;
}

bool ips_tdma_slave_is_synced(void) {
    if (!s_running) return false;
    int64_t gap = esp_timer_get_time() - s_last_sync_us;
    return (gap < (IPS_ANCHOR_TIMEOUT_MS * 1000LL));
}

int16_t ips_tdma_slave_get_drift_us(void) {
    /* Slot drift kristal toleransına göre çok küçüktür (ihmal edilebilir) */
    return 0;
}
