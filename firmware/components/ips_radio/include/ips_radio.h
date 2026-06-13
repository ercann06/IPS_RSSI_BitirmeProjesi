/**
 * @file ips_radio.h
 * @brief ESP-NOW radio layer API — M1
 * Ref: M1.md, 00_arch_ref.md §0.5, §0.8
 */
#pragma once
#include <stdint.h>
#include "esp_err.h"
#include "ips_protocol.h"

/**
 * Tag tarafı recv handler.
 * @param beacon  Gelen anchor beacon (12 byte, already validated)
 * @param rssi    dBm cinsinden signed RSSI, info->rx_ctrl->rssi'den
 * @param t_us    esp_timer_get_time() — monotonic microsaniye
 */
typedef void (*ips_recv_handler_t)(const ips_beacon_t *beacon,
                                    int8_t rssi,
                                    int64_t t_us);

/**
 * WiFi STA mode (AP'ye bağlanma!) + ESP-NOW init + broadcast peer ekle.
 * NVS daha önce init edilmiş olmalı (M0.b).
 * esp_wifi_connect() ASLA çağrılmaz — kanal sabit tutulmalı.
 */
esp_err_t ips_radio_init(uint8_t channel);

/**
 * Tag rolündeyse handler register et. Sadece geçerli beacon geldiğinde
 * (magic OK, anchor_id 1-4, boyut 12B) handler tetiklenir.
 */
esp_err_t ips_radio_register_handler(ips_recv_handler_t handler);

struct esp_now_recv_info;
typedef void (*ips_radio_custom_recv_handler_t)(const struct esp_now_recv_info *info,
                                                const uint8_t *data, int len);
void ips_radio_register_custom_handler(ips_radio_custom_recv_handler_t handler);

/**
 * Anchor rolündeyse broadcast yap (FF:FF:FF:FF:FF:FF).
 * Send callback'inde success/fail sayaçları tutulur.
 */
esp_err_t ips_radio_broadcast(const ips_beacon_t *beacon);

/** Send/recv istatistikleri (debug) */
typedef struct {
    uint32_t sent_ok;
    uint32_t sent_fail;
    uint32_t recv_ok;
    uint32_t recv_bad_magic;
    uint32_t recv_bad_size;
} ips_radio_stats_t;

void ips_radio_get_stats(ips_radio_stats_t *out);
void ips_radio_reset_stats(void);
