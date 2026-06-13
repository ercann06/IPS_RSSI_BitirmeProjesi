#pragma once
#include "esp_err.h"
#include "ips_nvs.h"

typedef enum {
    TAG_TX_USB       = 0,   /* M4 mevcut davranış — USB-UART binary frame stream */
    TAG_TX_BROADCAST = 1,   /* YENİ — ESP-NOW peer broadcast (A1 bridge üzerinden) */
} tag_tx_mode_t;

// Tag app'i başlatır. Bu fonksiyon BMI160 init edilmiş ve ips_radio_init
// çağrılmış olduktan SONRA çağrılmalı. Handler register, task'leri başlat,
// log suppress.
esp_err_t ips_app_tag_start(const ips_config_t *cfg);

// Durdur (test/shutdown için, production'da gerek yok).
void      ips_app_tag_stop(void);

// Debug istatistikleri
typedef struct {
    uint32_t frames_built;
    uint32_t frames_sent;
    uint32_t frames_dropped;     // queue dolu, düşürüldü
    uint32_t uart_errors;
    uint32_t rssi_timeouts[4];   // anchor başına timeout sayısı
} ips_app_tag_stats_t;

void ips_app_tag_get_stats(ips_app_tag_stats_t *out);

#include "ips_protocol.h"

typedef struct {
    int8_t   r[IPS_ANCHOR_COUNT];
    int64_t  t_last_us[IPS_ANCHOR_COUNT];
    uint32_t superframe_no;
} ips_rssi_snapshot_t;

void ips_app_tag_snapshot_rssi(ips_rssi_snapshot_t *out);

