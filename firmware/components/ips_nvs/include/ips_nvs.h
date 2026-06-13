#pragma once
#include <stdint.h>
#include <stdbool.h>
#include "esp_err.h"

#define IPS_NVS_SCHEMA_VERSION 3u

typedef enum {
    ROLE_UNSET = 0,
    ROLE_ANCHOR = 1,
    ROLE_TAG = 2,
} ips_role_t;

typedef struct {
    // ─── Schema v1 alanları (korunur) ────────────────────────
    ips_role_t role;
    uint8_t  anchor_id;       // 1..4 (anchor için)
    bool     is_master;       // sadece anchor_id=1 için true
    uint8_t  wifi_ch;         // ESP-NOW kanalı (default 6)
    int16_t  imu_bgx;         // gyro bias (raw int16, BMI160 ±500°/s scale)
    int16_t  imu_bgy;
    int16_t  imu_bgz;

    // ─── Schema v2 yeni alanları ───────────────────────────────
    float    anchor_pos_x;    // m, x koordinatı (sadece anchor için)
    float    anchor_pos_y;    // m, y koordinatı

    // ─── Schema v3 yeni alanları ───────────────────────────────
    uint8_t  tag_tx_mode;     // 0=USB (M4 fallback), 1=BROADCAST (ESP-NOW, yeni)

    // ─── Meta ──────────────────────────────────────────────────
    uint8_t  schema_version;  // her zaman 3 (v3 yazımından sonra)
} ips_config_t;

// Load. Eğer NVS'de v1 schema bulursa otomatik v2'ye migrate eder.
esp_err_t ips_nvs_load(ips_config_t *out);

// Save. Her zaman v2 formatında yazar.
esp_err_t ips_nvs_save(const ips_config_t *cfg);

// NVS init (M0.b mevcut).
esp_err_t ips_nvs_init(void);

// NVS'i tamamen sıfırla. Provisioning sırasında "UNSET" set_role komutu
// veya factory reset için kullanılır.
esp_err_t ips_nvs_erase_all(void);

// Defaults (eski ips_nvs_set_defaults korunur)
void ips_nvs_set_defaults(ips_config_t *cfg);
