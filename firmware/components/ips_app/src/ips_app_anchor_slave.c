#include "ips_app_anchor.h"
#include "ips_protocol.h"
#include "ips_tdma.h"
#include "ips_radio.h"
#include "hal_led.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "esp_now.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include <string.h>
#include <math.h>

static const char *TAG = "app_slv";

static uint8_t s_anchor_id = 0;

/* ─── Wireless Command Handler (UPDATE-WCONFIG-01) ───────────────── */

static void send_ack(const uint8_t *dest_mac,
                       const ips_bridge_command_request_t *req,
                       bool ok, const char *msg) {
    ips_bridge_command_ack_t ack = {
        .cmd_id = req->cmd_id,
        .responder_anchor_id = s_anchor_id,
        .request_id = req->request_id,
        .ok = ok ? 1 : 0,
        .error_code = ok ? 0 : 1,
    };
    strncpy((char *)ack.msg, msg, sizeof(ack.msg) - 1);
    ack.msg[sizeof(ack.msg) - 1] = 0; /* Tuzak #6 */

    /* dest_mac (A1) ile peer kayıtlı değilse ekle (Tuzak #2) */
    if (!esp_now_is_peer_exist(dest_mac)) {
        esp_now_peer_info_t peer = {
            .channel = IPS_WIFI_CHANNEL,
            .encrypt = false,
            .ifidx = WIFI_IF_STA,
        };
        memcpy(peer.peer_addr, dest_mac, 6);
        esp_now_add_peer(&peer);
    }
    esp_now_send(dest_mac, (const uint8_t *)&ack, sizeof(ack));
}

static void handle_command(const ips_bridge_command_request_t *req,
                             const uint8_t *src_mac) {
    if (req->cmd_id == BRIDGE_CMD_SET_POSITION) {
        if (req->payload_len < 8) {
            send_ack(src_mac, req, 0, "BAD_PAYLOAD");
            return;
        }
        ips_bridge_set_position_payload_t sp;
        memcpy(&sp, req->payload, sizeof(sp));

        /* Sanity check — pozisyon mantıklı mı? (Tuzak #7) */
        if (isnan(sp.pos_x) || isnan(sp.pos_y) || isinf(sp.pos_x) || isinf(sp.pos_y) ||
            sp.pos_x < -100.0f || sp.pos_x > 100.0f ||
            sp.pos_y < -100.0f || sp.pos_y > 100.0f) {
            send_ack(src_mac, req, 0, "INVALID_POS");
            return;
        }

        /* NVS güncelle */
        ips_config_t cfg;
        ips_nvs_load(&cfg);
        cfg.anchor_pos_x = sp.pos_x;
        cfg.anchor_pos_y = sp.pos_y;
        esp_err_t err = ips_nvs_save(&cfg);

        if (err == ESP_OK) {
            send_ack(src_mac, req, 1, "OK");
            ESP_LOGI(TAG, "Position updated: (%.2f, %.2f)", sp.pos_x, sp.pos_y);
        } else {
            send_ack(src_mac, req, 0, "NVS_FAIL");
        }
    }
}

static void slave_on_esp_now_recv_custom(const esp_now_recv_info_t *info,
                                         const uint8_t *data, int len) {
    if (len == sizeof(ips_bridge_command_request_t)) {
        const ips_bridge_command_request_t *req =
            (const ips_bridge_command_request_t *)data;
        if (req->target_anchor_id == s_anchor_id) {
            handle_command(req, info->src_addr);
        }
    }
}

esp_err_t ips_app_anchor_cmd_handler_start(void) {
    ips_radio_register_custom_handler(slave_on_esp_now_recv_custom);
    return ESP_OK;
}

static void slave_health_task(void *arg) {
    led_mode_t last_mode = LED_OFF;
    ips_radio_stats_t prev_stats = {0};
    int summary_tick = 0;

    while (1) {
        bool synced = ips_tdma_slave_is_synced();
        led_mode_t want = synced ? LED_ON : LED_BLINK_5HZ;
        if (want != last_mode) {
            hal_led_set(want);
            last_mode = want;
            ESP_LOGI(TAG, "A%d sync state: %s",
                     s_anchor_id, synced ? "OK" : "LOST");
        }

        // 10 sn'de bir özet log
        summary_tick++;
        if (summary_tick >= 10) {
            summary_tick = 0;
            ips_radio_stats_t now;
            ips_radio_get_stats(&now);
            uint32_t dsent = now.sent_ok - prev_stats.sent_ok;
            ESP_LOGI(TAG, "A%d · synced=%d · last10s sent=%lu",
                     s_anchor_id, synced, (unsigned long)dsent);
            prev_stats = now;
        }

        vTaskDelay(pdMS_TO_TICKS(1000));   // 1 Hz polling
    }
}

/* ─── Slave Telemetry Task (A2-A4) — 1 Hz ESP-NOW broadcast ─────────── */

static void slave_telemetry_task(void *arg) {
    uint32_t broadcast_count = 0;
    static const uint8_t broadcast_mac[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

    while (1) {
        vTaskDelay(pdMS_TO_TICKS(1000));   /* 1 Hz — 16 byte payload, bandwidth minimal */

        ips_bridge_telemetry_payload_t telem = {
            .source_anchor_id    = s_anchor_id,
            .rssi_seen_by_bridge = 0,    /* A1 tarafından doldurulacak */
            .uptime_s            = (uint32_t)(esp_timer_get_time() / 1000000),
            .broadcast_count     = broadcast_count++,
            .sync_state          = ips_tdma_slave_is_synced() ? 1 : 0,
            .sync_drift_us       = ips_tdma_slave_get_drift_us(),
            .reserved            = {0, 0, 0},
        };

        esp_now_send(broadcast_mac, (const uint8_t *)&telem, sizeof(telem));
    }
}

esp_err_t ips_app_anchor_slave_start(const ips_config_t *cfg) {
    if (cfg->anchor_id < 2 || cfg->anchor_id > 4 || cfg->is_master) {
        ESP_LOGE(TAG, "Slave için anchor_id 2..4, is_master=0 olmalı");
        return ESP_ERR_INVALID_STATE;
    }
    s_anchor_id = cfg->anchor_id;

    esp_err_t err = ips_tdma_slave_start(cfg->anchor_id);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "TDMA slave start fail: %s", esp_err_to_name(err));
        hal_led_set(LED_BLINK_10HZ);
        return err;
    }

    // İlk durum: sync henüz yok, hızlı blink
    hal_led_set(LED_BLINK_5HZ);
    ESP_LOGI(TAG, "A%d slave running, sync bekleniyor", cfg->anchor_id);

    xTaskCreatePinnedToCore(slave_health_task, "a_slv_health", 2048, NULL,
                             1, NULL, 1);

    /* 1 Hz telemetry broadcast — A1 bridge bu broadcast'leri yakalar */
    xTaskCreatePinnedToCore(slave_telemetry_task, "slv_telem", 2048, NULL,
                             1, NULL, 1);

    /* Wireless command handler'ı başlat */
    ESP_ERROR_CHECK(ips_app_anchor_cmd_handler_start());

    return ESP_OK;
}
