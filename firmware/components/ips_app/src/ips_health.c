#include "ips_health.h"
#include "ips_app_tag.h"
#include "ips_protocol.h"
#include "hal_led.h"
#include "esp_timer.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <string.h>

static const char *TAG = "health";

bool ips_health_anchor_alive(uint8_t i, uint32_t timeout_ms) {
    if (i >= IPS_ANCHOR_COUNT) return false;
    ips_rssi_snapshot_t snap;
    ips_app_tag_snapshot_rssi(&snap);
    int64_t now = esp_timer_get_time();
    int64_t t_last = snap.t_last_us[i];
    return (t_last != 0) && ((now - t_last) < (int64_t)timeout_ms * 1000LL);
}

uint8_t ips_health_anchors_alive_count(uint32_t timeout_ms) {
    uint8_t count = 0;
    for (uint8_t i = 0; i < IPS_ANCHOR_COUNT; i++) {
        if (ips_health_anchor_alive(i, timeout_ms)) {
            count++;
        }
    }
    return count;
}

void ips_health_apply_led_policy(void) {
    uint8_t alive = ips_health_anchors_alive_count(IPS_ANCHOR_TIMEOUT_MS);
    led_mode_t mode;
    if (alive == IPS_ANCHOR_COUNT) {
        mode = LED_ON;            // hepsi iyi -> solid
    } else if (alive >= 3) {
        mode = LED_BLINK_2HZ;     // 1 düştü -> 2 Hz yavaş blink
    } else {
        mode = LED_BLINK_5HZ;     // 2+ düştü -> 5 Hz hızlı blink
    }
    hal_led_set(mode);
}

void ips_health_print_diag(void) {
    // Log seviyesini geçici aç
    esp_log_level_set("*", ESP_LOG_INFO);

    ips_rssi_snapshot_t snap;
    ips_app_tag_snapshot_rssi(&snap);
    int64_t now = esp_timer_get_time();

    ESP_LOGI(TAG, "=== DIAG ===");
    for (int i = 0; i < IPS_ANCHOR_COUNT; i++) {
        int64_t age_ms = (snap.t_last_us[i] == 0) ? -1
                       : (now - snap.t_last_us[i]) / 1000;
        ESP_LOGI(TAG, "A%d: rssi=%d age=%lldms",
                 i + 1, snap.r[i], age_ms);
    }
    ESP_LOGI(TAG, "Superframe: %lu", (unsigned long)snap.superframe_no);

    ips_app_tag_stats_t s;
    ips_app_tag_get_stats(&s);
    ESP_LOGI(TAG, "Frames: built=%lu sent=%lu dropped=%lu uart_err=%lu",
             (unsigned long)s.frames_built, (unsigned long)s.frames_sent,
             (unsigned long)s.frames_dropped, (unsigned long)s.uart_errors);

    ESP_LOGI(TAG, "=== END DIAG ===");
    vTaskDelay(pdMS_TO_TICKS(100));   // log'ları flush et

    // Tekrar suppress
    esp_log_level_set("*", ESP_LOG_NONE);
}

static void health_task(void *arg) {
    led_mode_t last_mode = LED_OFF;
    while (1) {
        uint8_t alive = ips_health_anchors_alive_count(IPS_ANCHOR_TIMEOUT_MS);
        led_mode_t want = (alive == IPS_ANCHOR_COUNT) ? LED_ON
                       : (alive >= 3) ? LED_BLINK_2HZ
                       :                LED_BLINK_5HZ;
        if (want != last_mode) {
            hal_led_set(want);
            last_mode = want;
            // Tag log suppressed iken normalde görünmez, ama debug ederken görünebilir
            ESP_LOGI(TAG, "Anchors alive: %d/%d -> LED mode %d", alive, IPS_ANCHOR_COUNT, want);
        }
        vTaskDelay(pdMS_TO_TICKS(100));   // 10 Hz polling
    }
}

esp_err_t ips_health_start_tag(void) {
    BaseType_t ok = xTaskCreatePinnedToCore(
        health_task, "tHealth", 2048, NULL, 1, NULL, 1);
    return (ok == pdPASS) ? ESP_OK : ESP_ERR_NO_MEM;
}
