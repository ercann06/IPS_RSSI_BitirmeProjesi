/**
 * @file ips_tdma_master.c
 * @brief TDMA Master — M2.a (sadece A1/is_master=1 için)
 *
 * Mimari:
 *   esp_timer (100ms, ISR dispatch) → xSemaphoreGiveFromISR
 *                                          ↓
 *                           tSyncTx task (Core 0, prio 5)
 *                                    xSemaphoreTake → beacon++ → broadcast
 *
 * ISR'da direkt esp_now_send YASAK (internal mutex alır, deadlock/crash).
 * Bu yüzden ISR sadece semaphore give, asıl iş task'te.
 *
 * Ref: M2.a.md, firmware_master.md §3, §5
 */

#include "ips_tdma.h"
#include "ips_radio.h"
#include "ips_protocol.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"

static const char *TAG = "tdma_m";

/* 100 ms periyot, mikrosaniye cinsinden.
 * esp_timer_start_periodic µs alır — ms DEĞİL! */
#define TX_PERIOD_US  (IPS_SUPERFRAME_MS * 1000U)   /* 100000 µs */

/* ── Modül state ──────────────────────────────────────────────────── */
static SemaphoreHandle_t  s_tx_sem   = NULL;
static esp_timer_handle_t s_timer    = NULL;
static TaskHandle_t       s_task     = NULL;
static volatile uint32_t  s_sf_no   = 0;      /* 32-bit, ESP32'de atomic okuma/yazma */
static volatile bool      s_running  = false;

/* ── HW Timer ISR ────────────────────────────────────────────────────
 * IRAM_ATTR zorunlu: flash cache miss yaşanmadan ISR çalışsın.
 * ISR'da sadece semaphore give + yield tetikle.
 * ─────────────────────────────────────────────────────────────────── */
static void IRAM_ATTR on_timer_isr(void *arg) {
    BaseType_t higher_woken = pdFALSE;
    xSemaphoreGiveFromISR(s_tx_sem, &higher_woken);
    /* Daha yüksek öncelikli task uyandıysa hemen context switch */
    if (higher_woken == pdTRUE) {
        portYIELD_FROM_ISR();
    }
}

/* ── tSyncTx Task ────────────────────────────────────────────────────
 * Core 0, prio 5. Her semaphore alımında:
 *   1. superframe_no artır
 *   2. Beacon hazırla
 *   3. ips_radio_broadcast() çağır
 * ─────────────────────────────────────────────────────────────────── */
static void sync_tx_task(void *arg) {
    ESP_LOGI(TAG, "Master sync TX task started, period=%d ms", IPS_SUPERFRAME_MS);

    /* Beacon template — sadece superframe_no her seferinde güncellenir.
     * Stack'te tutuyoruz, heap allocation yok. */
    ips_beacon_t beacon = {
        .magic          = IPS_BEACON_MAGIC,
        .anchor_id      = 1,           /* A1 sabit */
        .is_sync_master = 1,           /* master bayrağı */
        .superframe_no  = 0,
        .tx_power_idx   = 7,           /* max TX power */
        .battery_pct    = 100,         /* USB power → 100 */
        .reserved       = {0, 0, 0},
    };

    while (s_running) {
        /* 500ms timeout — timer durmuşsa log bas, sonsuz bekleme olmasın */
        if (xSemaphoreTake(s_tx_sem, pdMS_TO_TICKS(500)) == pdTRUE) {
            /* superframe_no: u32, overflow = 0'a döner, 13+ yıl sürer */
            beacon.superframe_no = ++s_sf_no;

            esp_err_t err = ips_radio_broadcast(&beacon);
            if (err != ESP_OK) {
                ESP_LOGW(TAG, "broadcast fail: %s (sf=%lu)",
                         esp_err_to_name(err), (unsigned long)s_sf_no);
            }
        } else {
            /* Sadece s_running=true iken bu log basılır (stop case'de false) */
            if (s_running) {
                ESP_LOGW(TAG, "Timer semaphore timeout — HW timer durdu mu?");
            }
        }
    }

    ESP_LOGI(TAG, "Sync TX task exiting");
    vTaskDelete(NULL);
}

/* ── Public API ───────────────────────────────────────────────────── */

esp_err_t ips_tdma_master_start(void) {
    if (s_running) {
        ESP_LOGW(TAG, "Already running");
        return ESP_OK;
    }

    /* Binary semaphore: ISR give → task take */
    s_tx_sem = xSemaphoreCreateBinary();
    if (!s_tx_sem) {
        ESP_LOGE(TAG, "Semaphore create failed");
        return ESP_ERR_NO_MEM;
    }

    s_running = true;
    s_sf_no   = 0;

    /* tSyncTx task: Core 0 (radio core), prio 5, stack 3072 byte */
    BaseType_t ok = xTaskCreatePinnedToCore(
        sync_tx_task, "tSyncTx",
        /*stack*/ 3072,
        /*arg*/   NULL,
        /*prio*/  5,
        &s_task,
        /*core*/  0);
    if (ok != pdPASS) {
        s_running = false;
        vSemaphoreDelete(s_tx_sem);
        s_tx_sem = NULL;
        ESP_LOGE(TAG, "Task create failed");
        return ESP_ERR_NO_MEM;
    }

    /* esp_timer: ISR dispatch → düşük jitter.
     * CONFIG_ESP_TIMER_SUPPORTS_ISR_DISPATCH_METHOD=y sdkconfig'de olmalı */
    esp_timer_create_args_t timer_cfg = {
        .callback        = on_timer_isr,
        .dispatch_method = ESP_TIMER_ISR,
        .name            = "tdma_master",
        .skip_unhandled_events = false,
    };
    esp_err_t err = esp_timer_create(&timer_cfg, &s_timer);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Timer create failed: %s", esp_err_to_name(err));
        s_running = false;
        return err;
    }

    /* Periodic timer — TX_PERIOD_US mikrosaniye cinsinden (100000) */
    err = esp_timer_start_periodic(s_timer, TX_PERIOD_US);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "Timer start failed: %s", esp_err_to_name(err));
        esp_timer_delete(s_timer);
        s_timer  = NULL;
        s_running = false;
        return err;
    }

    ESP_LOGI(TAG, "Master started — period=%uµs", TX_PERIOD_US);
    return ESP_OK;
}

void ips_tdma_master_stop(void) {
    if (!s_running) return;

    s_running = false;   /* task loop'tan çıkar */

    if (s_timer) {
        esp_timer_stop(s_timer);
        esp_timer_delete(s_timer);
        s_timer = NULL;
    }

    if (s_tx_sem) {
        /* Task'in uyanıp s_running=false görmesi için bir semaphore ver */
        xSemaphoreGive(s_tx_sem);
        vTaskDelay(pdMS_TO_TICKS(20));
        vSemaphoreDelete(s_tx_sem);
        s_tx_sem = NULL;
    }

    s_task = NULL;
    ESP_LOGI(TAG, "Master stopped — total sf=%lu", (unsigned long)s_sf_no);
}

uint32_t ips_tdma_master_get_superframe(void) {
    return s_sf_no;   /* 32-bit read, ESP32'de atomic */
}
