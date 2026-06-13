/**
 * @file ips_radio.c
 * @brief ESP-NOW radio layer — M1
 * Ref: M1.md, firmware_master.md §8 M1, 00_arch_ref.md §0.5, §0.8
 *
 * ESP-IDF v5.x ZORUNLU — v4 recv callback signature burada OLMAYACAK.
 */

#include "ips_radio.h"
#include "ips_protocol.h"
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_now.h"
#include "esp_netif.h"
#include "esp_event.h"
#include "esp_timer.h"
#include <string.h>

static const char *TAG = "ips_radio";

/* Broadcast MAC (FF:FF:FF:FF:FF:FF) */
static const uint8_t BROADCAST_MAC[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

/* Global handler pointer — init phase'de register edilir, sonra sabit */
static ips_recv_handler_t s_handler = NULL;
static ips_radio_custom_recv_handler_t s_custom_handler = NULL;

/* Send/recv istatistikleri — debug amaçlı, mutex gerek yok */
static ips_radio_stats_t s_stats = {0};

/* ──────────────────────────────────────────────────────────────────────
 * TX Callback — ESP-IDF v5.5 signature ZORUNLU
 * v5.5+: void cb(const esp_now_send_info_t *tx_info, esp_now_send_status_t status)
 * v4/v5.0-v5.3: void cb(const uint8_t *mac_addr, ...)  ← YANLIŞ, derleme hatası
 * ────────────────────────────────────────────────────────────────────── */
static void on_esp_now_send(const esp_now_send_info_t *tx_info,
                             esp_now_send_status_t status) {
    (void)tx_info;
    if (status == ESP_NOW_SEND_SUCCESS) {
        s_stats.sent_ok++;
    } else {
        s_stats.sent_fail++;
        ESP_LOGD(TAG, "Send fail (total fail=%lu)", (unsigned long)s_stats.sent_fail);
    }
}

/* ──────────────────────────────────────────────────────────────────────
 * RX Callback — ESP-IDF v5 signature ZORUNLU
 * v4: void cb(const uint8_t *mac, const uint8_t *data, int len)  ← YANLIŞ
 * v5: void cb(const esp_now_recv_info_t *info, ...)              ← DOĞRU
 * ────────────────────────────────────────────────────────────────────── */
static void on_esp_now_recv(const esp_now_recv_info_t *info,
                             const uint8_t *data, int len) {
    /* Custom frame (command) yönlendirmesi */
    if (len == (int)sizeof(ips_bridge_command_request_t)) {
        if (s_custom_handler) {
            s_custom_handler(info, data, len);
        }
        return;
    }

    /* Boyut kontrolü */
    if (len != IPS_BEACON_SIZE) {
        s_stats.recv_bad_size++;
        return;
    }

    /* Magic byte kontrolü — IPS_BEACON_MAGIC kullan, inline 0xA5 YASAK */
    const ips_beacon_t *beacon = (const ips_beacon_t *)data;
    if (beacon->magic != IPS_BEACON_MAGIC) {
        s_stats.recv_bad_magic++;
        return;
    }

    /* Anchor ID range kontrolü */
    if (beacon->anchor_id < 1 || beacon->anchor_id > IPS_ANCHOR_COUNT) {
        s_stats.recv_bad_magic++;   /* aynı "geçersiz beacon" sayacı */
        return;
    }

    /* RSSI ve monotonic µs timestamp */
    int8_t  rssi = (int8_t)info->rx_ctrl->rssi;
    int64_t t_us = esp_timer_get_time();

    s_stats.recv_ok++;

    /* Handler varsa tetikle */
    if (s_handler) {
        s_handler(beacon, rssi, t_us);
    }
}

void ips_radio_register_custom_handler(ips_radio_custom_recv_handler_t handler) {
    s_custom_handler = handler;
}

/* ──────────────────────────────────────────────────────────────────────
 * Public API
 * ────────────────────────────────────────────────────────────────────── */

esp_err_t ips_radio_init(uint8_t channel) {
    esp_err_t err;

    /* 1. TCP/IP stack — ESP-NOW için minimum gerekli */
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    /* 2. WiFi init */
    wifi_init_config_t wifi_cfg = WIFI_INIT_CONFIG_DEFAULT();
    err = esp_wifi_init(&wifi_cfg);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "wifi_init failed: %s", esp_err_to_name(err));
        return err;
    }

    /* WIFI_STORAGE_RAM: config NVS'te kalmasın, boot'ta AP bağlantısı denemesin */
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());

    /* !! esp_wifi_connect() ASLA ÇAĞIRMA — kanal kayar !! */

    /* 3. Kanal sabitle — esp_wifi_start() SONRASINDA yapılmalı */
    err = esp_wifi_set_channel(channel, WIFI_SECOND_CHAN_NONE);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "set_channel(%d) failed: %s", channel, esp_err_to_name(err));
        return err;
    }

    /* 4. ESP-NOW init */
    err = esp_now_init();
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "esp_now_init failed: %s", esp_err_to_name(err));
        return err;
    }

    ESP_ERROR_CHECK(esp_now_register_recv_cb(on_esp_now_recv));
    ESP_ERROR_CHECK(esp_now_register_send_cb(on_esp_now_send));

    /* 5. Broadcast peer ekle — bir kez, encrypt yok */
    esp_now_peer_info_t peer = {0};
    peer.channel = channel;
    peer.ifidx   = WIFI_IF_STA;
    peer.encrypt  = false;
    memset(peer.peer_addr, 0xFF, 6);
    err = esp_now_add_peer(&peer);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "add_peer failed: %s", esp_err_to_name(err));
        return err;
    }

    ESP_LOGI(TAG, "Radio init OK — channel=%d", channel);
    return ESP_OK;
}

esp_err_t ips_radio_register_handler(ips_recv_handler_t handler) {
    s_handler = handler;
    return ESP_OK;
}

esp_err_t ips_radio_broadcast(const ips_beacon_t *beacon) {
    return esp_now_send(BROADCAST_MAC,
                        (const uint8_t *)beacon,
                        sizeof(*beacon));
}

void ips_radio_get_stats(ips_radio_stats_t *out) {
    *out = s_stats;  /* basit copy, debug için yeterli */
}

void ips_radio_reset_stats(void) {
    memset(&s_stats, 0, sizeof(s_stats));
}
