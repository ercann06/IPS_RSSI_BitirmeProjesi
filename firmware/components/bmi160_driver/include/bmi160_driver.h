#pragma once
#include <stdint.h>
#include <stdbool.h>
#include "esp_err.h"

// ─── BMI160 register adresleri (arch_ref §0.4.2) ────────────────
#define BMI160_REG_CHIPID       0x00
#define BMI160_REG_ERR          0x02
#define BMI160_REG_PMU_STATUS   0x03
#define BMI160_REG_DATA_GYRO    0x0C   // 6 byte: gx_l, gx_h, gy_l, gy_h, gz_l, gz_h
#define BMI160_REG_DATA_ACCEL   0x12   // 6 byte: ax_l, ax_h, ay_l, ay_h, az_l, az_h
#define BMI160_REG_SENSORTIME   0x18   // 3 byte
#define BMI160_REG_STATUS       0x1B
#define BMI160_REG_ACC_CONF     0x40
#define BMI160_REG_ACC_RANGE    0x41
#define BMI160_REG_GYR_CONF     0x42
#define BMI160_REG_GYR_RANGE    0x43
#define BMI160_REG_CMD          0x7E

// ─── CMD register opcode'ları (arch_ref §0.4.3) ─────────────────
#define BMI160_CMD_ACC_SUSPEND  0x10
#define BMI160_CMD_ACC_NORMAL   0x11
#define BMI160_CMD_GYR_SUSPEND  0x14
#define BMI160_CMD_GYR_NORMAL   0x15
#define BMI160_CMD_FIFO_FLUSH   0xB0
#define BMI160_CMD_SOFTRESET    0xB6

// ─── Beklenen değerler ──────────────────────────────────────────
#define BMI160_CHIPID_EXPECTED  0xD1
#define BMI160_PMU_BOTH_NORMAL  0x14   // accel normal + gyro normal

// ─── Konfigürasyon (arch_ref §0.4.4) ────────────────────────────
#define BMI160_ACC_CONF_100HZ_NORMAL  0x28  // bwp=normal, odr=100Hz
#define BMI160_ACC_RANGE_4G           0x05  // ±4g
#define BMI160_GYR_CONF_100HZ_NORMAL  0x28
#define BMI160_GYR_RANGE_500DPS       0x02

// ─── I²C adresler ───────────────────────────────────────────────
#define BMI160_I2C_ADDR_PRIMARY   0x69   // SDO=VDDIO (modülde standart)
#define BMI160_I2C_ADDR_FALLBACK  0x68   // SDO=GND

// ─── Bekleme süreleri (datasheet rev 1.0) ───────────────────────
#define BMI160_DELAY_SOFTRESET_MS  70
#define BMI160_DELAY_ACC_NORMAL_MS  5
#define BMI160_DELAY_GYR_NORMAL_MS 80


// ─── Veri tipleri ───────────────────────────────────────────────

typedef struct {
    int16_t accel[3];    // raw int16, ±4g scale (1g = 8192 LSB)
    int16_t gyro[3];     // raw int16, ±500°/s scale (1°/s ≈ 65.6 LSB)
    int64_t t_us;        // okuma anı (esp_timer_get_time())
} bmi160_sample_t;


// ─── Public API ─────────────────────────────────────────────────

// Datasheet sırasına göre tam init. Tek I²C bus'a tek BMI160 varsayımı.
// 0x69'a sorar, 0xD1 alamazsa 0x68 dener.
esp_err_t bmi160_init(void);

// Tek seferlik okuma. 0x0C'den 12 byte burst, accel + gyro.
esp_err_t bmi160_read(bmi160_sample_t *out);

// Statik gyro bias kalibrasyonu. duration_ms boyunca 100Hz okuma yapar,
// ortalamayı out_bias'a yazar. Kalibrasyon sırasında tag SABİT olmalı.
esp_err_t bmi160_calibrate_gyro_static(int16_t out_bias[3],
                                       uint32_t duration_ms);

// Sanity check: datasheet rev 1.0 §1.2, "tag düz masada accel_z ≈ 8192 LSB"
// Bu fonksiyon tek bir read alır, accel_z'yi 7700-8700 aralığında bekler.
bool bmi160_sanity_z_axis_gravity(void);
