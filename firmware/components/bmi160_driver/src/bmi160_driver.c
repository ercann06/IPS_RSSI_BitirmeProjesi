#include "bmi160_driver.h"
#include "hal_pins.h"
#include "driver/i2c_master.h"   // ESP-IDF v5 new I²C API
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "bmi160";

#define I2C_PORT     I2C_NUM_0
#define I2C_FREQ_HZ  400000   // 400 kHz Fast mode

static i2c_master_bus_handle_t s_bus  = NULL;
static i2c_master_dev_handle_t s_dev  = NULL;
static uint8_t                  s_addr = 0;  // 0x69 veya 0x68

/* ── I²C Helper Fonksiyonlar ──────────────────────────────────────── */

static esp_err_t i2c_write_reg(uint8_t reg, uint8_t val) {
    uint8_t buf[2] = {reg, val};
    return i2c_master_transmit(s_dev, buf, 2, 100);  // 100ms timeout
}

static esp_err_t i2c_read_reg(uint8_t reg, uint8_t *val) {
    return i2c_master_transmit_receive(s_dev, &reg, 1, val, 1, 100);
}

static esp_err_t i2c_read_burst(uint8_t start_reg, uint8_t *buf, size_t len) {
    return i2c_master_transmit_receive(s_dev, &start_reg, 1, buf, len, 100);
}

/* ── I²C Bus + Device Init ────────────────────────────────────────── */

static esp_err_t i2c_setup(uint8_t addr) {
    i2c_master_bus_config_t bus_cfg = {
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .i2c_port = I2C_PORT,
        .sda_io_num = PIN_I2C_SDA,   // GPIO21
        .scl_io_num = PIN_I2C_SCL,   // GPIO22
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,  // breakout pull-up yoksa içeriden
    };

    esp_err_t err = i2c_new_master_bus(&bus_cfg, &s_bus);
    if (err != ESP_OK) return err;

    i2c_device_config_t dev_cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = addr,
        .scl_speed_hz = I2C_FREQ_HZ,
    };
    err = i2c_master_bus_add_device(s_bus, &dev_cfg, &s_dev);
    if (err == ESP_OK) s_addr = addr;
    return err;
}

static void i2c_teardown(void) {
    if (s_dev) {
        i2c_master_bus_rm_device(s_dev);
        s_dev = NULL;
    }
    if (s_bus) {
        i2c_del_master_bus(s_bus);
        s_bus = NULL;
    }
}

/* ── Init Sequence ────────────────────────────────────────────────── */

esp_err_t bmi160_init(void) {
    ESP_LOGI(TAG, "Init başlıyor...");

    if (s_bus) {
        ESP_LOGW(TAG, "Already initialized. Re-initializing.");
        i2c_teardown();
    }

    // 1. I²C primary adres dene
    esp_err_t err = i2c_setup(BMI160_I2C_ADDR_PRIMARY);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "I2C Bus Init failed");
        return err;
    }

    // 2. CHIPID kontrol — yanlışsa fallback adresi dene
    uint8_t chipid = 0;
    err = i2c_read_reg(BMI160_REG_CHIPID, &chipid);
    if (err != ESP_OK || chipid != BMI160_CHIPID_EXPECTED) {
        ESP_LOGW(TAG, "0x69 fail (chipid=0x%02X, err=%s), 0x68'i deniyorum",
                 chipid, esp_err_to_name(err));
        i2c_teardown();
        err = i2c_setup(BMI160_I2C_ADDR_FALLBACK);
        if (err != ESP_OK) return err;
        err = i2c_read_reg(BMI160_REG_CHIPID, &chipid);
        if (err != ESP_OK) return err;
        if (chipid != BMI160_CHIPID_EXPECTED) {
            ESP_LOGE(TAG, "CHIPID 0x%02X, beklenen 0xD1", chipid);
            return ESP_ERR_NOT_SUPPORTED;
        }
    }
    ESP_LOGI(TAG, "CHIPID OK (0xD1) @ 0x%02X", s_addr);

    // 3. Soft reset → 70ms
    err = i2c_write_reg(BMI160_REG_CMD, BMI160_CMD_SOFTRESET);
    if (err != ESP_OK) return err;
    vTaskDelay(pdMS_TO_TICKS(BMI160_DELAY_SOFTRESET_MS));

    // Yine de chipid'i yeniden teyit et.
    err = i2c_read_reg(BMI160_REG_CHIPID, &chipid);
    if (err != ESP_OK || chipid != BMI160_CHIPID_EXPECTED) {
        ESP_LOGE(TAG, "Soft reset sonrası chipid fail: 0x%02X", chipid);
        return ESP_ERR_INVALID_STATE;
    }

    // 4. Accel normal mode → 5ms
    err = i2c_write_reg(BMI160_REG_CMD, BMI160_CMD_ACC_NORMAL);
    if (err != ESP_OK) return err;
    vTaskDelay(pdMS_TO_TICKS(BMI160_DELAY_ACC_NORMAL_MS));

    // 5. Gyro normal mode → 80ms
    err = i2c_write_reg(BMI160_REG_CMD, BMI160_CMD_GYR_NORMAL);
    if (err != ESP_OK) return err;
    vTaskDelay(pdMS_TO_TICKS(BMI160_DELAY_GYR_NORMAL_MS));

    // 6. PMU sanity check (0x14 = accel+gyro normal)
    uint8_t pmu = 0;
    err = i2c_read_reg(BMI160_REG_PMU_STATUS, &pmu);
    if (err != ESP_OK) return err;
    if (pmu != BMI160_PMU_BOTH_NORMAL) {
        ESP_LOGE(TAG, "PMU status 0x%02X, beklenen 0x14", pmu);
        return ESP_ERR_INVALID_STATE;
    }
    ESP_LOGI(TAG, "PMU OK (0x14)");

    // 7. Konfig: range + ODR
    err = i2c_write_reg(BMI160_REG_ACC_RANGE, BMI160_ACC_RANGE_4G);
    if (err != ESP_OK) return err;
    err = i2c_write_reg(BMI160_REG_ACC_CONF, BMI160_ACC_CONF_100HZ_NORMAL);
    if (err != ESP_OK) return err;
    err = i2c_write_reg(BMI160_REG_GYR_RANGE, BMI160_GYR_RANGE_500DPS);
    if (err != ESP_OK) return err;
    err = i2c_write_reg(BMI160_REG_GYR_CONF, BMI160_GYR_CONF_100HZ_NORMAL);
    if (err != ESP_OK) return err;

    // 8. ERR_REG check (init sonrası hata var mı)
    uint8_t err_reg = 0;
    i2c_read_reg(BMI160_REG_ERR, &err_reg);
    if (err_reg != 0) {
        ESP_LOGW(TAG, "ERR_REG=0x%02X (init sonrası, normalde 0)", err_reg);
    }

    ESP_LOGI(TAG, "Init tamam · 100Hz, accel ±4g, gyro ±500°/s");
    return ESP_OK;
}

/* ── Burst Read ───────────────────────────────────────────────────── */

esp_err_t bmi160_read(bmi160_sample_t *out) {
    if (!out) return ESP_ERR_INVALID_ARG;
    if (!s_dev) return ESP_ERR_INVALID_STATE;

    // 0x0C'den 12 byte: gyro 6B + accel 6B
    uint8_t buf[12];
    esp_err_t err = i2c_read_burst(BMI160_REG_DATA_GYRO, buf, sizeof(buf));
    if (err != ESP_OK) return err;

    // Little-endian int16 unpack
    out->gyro[0]  = (int16_t)(buf[0]  | ((int16_t)buf[1]  << 8));
    out->gyro[1]  = (int16_t)(buf[2]  | ((int16_t)buf[3]  << 8));
    out->gyro[2]  = (int16_t)(buf[4]  | ((int16_t)buf[5]  << 8));
    out->accel[0] = (int16_t)(buf[6]  | ((int16_t)buf[7]  << 8));
    out->accel[1] = (int16_t)(buf[8]  | ((int16_t)buf[9]  << 8));
    out->accel[2] = (int16_t)(buf[10] | ((int16_t)buf[11] << 8));
    out->t_us = esp_timer_get_time();
    return ESP_OK;
}

/* ── Static Gyro Calibration ──────────────────────────────────────── */

esp_err_t bmi160_calibrate_gyro_static(int16_t out_bias[3],
                                       uint32_t duration_ms) {
    if (!out_bias || duration_ms < 1000) return ESP_ERR_INVALID_ARG;
    if (!s_dev) return ESP_ERR_INVALID_STATE;

    ESP_LOGI(TAG, "Gyro calib · %lu ms · cihazı SABİT tut", (unsigned long)duration_ms);

    const TickType_t period = pdMS_TO_TICKS(10);  // 100 Hz
    const uint32_t samples_target = duration_ms / 10;
    int64_t sum[3] = {0, 0, 0};
    uint32_t got = 0;

    for (uint32_t i = 0; i < samples_target; i++) {
        bmi160_sample_t s;
        esp_err_t err = bmi160_read(&s);
        if (err == ESP_OK) {
            sum[0] += s.gyro[0];
            sum[1] += s.gyro[1];
            sum[2] += s.gyro[2];
            got++;
        }
        vTaskDelay(period);
    }
    if (got < samples_target / 2) {
        ESP_LOGE(TAG, "Calib fail: sadece %lu/%lu sample alındı",
                 (unsigned long)got, (unsigned long)samples_target);
        return ESP_ERR_TIMEOUT;
    }

    out_bias[0] = (int16_t)(sum[0] / got);
    out_bias[1] = (int16_t)(sum[1] / got);
    out_bias[2] = (int16_t)(sum[2] / got);

    ESP_LOGI(TAG, "Calib OK · bias = gx=%d gy=%d gz=%d (samples=%lu)",
             out_bias[0], out_bias[1], out_bias[2], (unsigned long)got);
    return ESP_OK;
}

/* ── Sanity Check ─────────────────────────────────────────────────── */

bool bmi160_sanity_z_axis_gravity(void) {
    if (!s_dev) return false;
    bmi160_sample_t s;
    if (bmi160_read(&s) != ESP_OK) return false;
    // Tag düz masada accel_z ≈ 1g = 8192 LSB at ±4g, ±%5 tolerans
    const int16_t expected = 8192;
    const int16_t tol = 410;  // ~%5
    bool ok = (s.accel[2] > expected - tol) && (s.accel[2] < expected + tol);
    ESP_LOGI(TAG, "Sanity Z: %d (expected ~8192) %s",
             s.accel[2], ok ? "OK" : "FAIL");
    return ok;
}
