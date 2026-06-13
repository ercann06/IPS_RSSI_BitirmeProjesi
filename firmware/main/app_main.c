/**
 * @file app_main.c
 * @brief M0.a + M0.b + M1 + M2.a entegrasyon testi
 *
 * Boot sırası:
 *   1. HAL init (LED + button)
 *   2. NVS init + config load
 *   3. Gerekirse config mode (role unset veya button basılı)
 *   4. Radio init (WiFi STA + ESP-NOW)
 *   5. Role dispatch:
 *        TAG        → pasif dinleme (handler register)
 *        ANCHOR A1  → M2.a TDMA master (HW timer + tSyncTx task)
 *        ANCHOR A2-4→ simple broadcast (M2.b TDMA slave henüz yok)
 */

#include "hal.h"
#include "ips_nvs.h"
#include "ips_config_mode.h"
#include "ips_radio.h"
#include "ips_tdma.h"
#include "ips_protocol.h"
#include "ips_provision.h"
#include "nvs.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "main";

#include "ips_app_tag.h"
#include "ips_app_anchor.h"
#include "bmi160_driver.h"

/* ── Entry Point ────────────────────────────────────────────────────── */
void app_main(void) {
    /* M0.a — HAL */
    ips_hal_init();
    ESP_LOGI(TAG, "Boot · M4 test");

    /* M0.b — NVS + Config Mode */
    ESP_ERROR_CHECK(ips_nvs_init());

    ips_config_t cfg;
    esp_err_t err = ips_nvs_load(&cfg);

    bool is_config_valid = (err == ESP_OK);
    if (is_config_valid) {
        if (cfg.role == ROLE_UNSET) {
            is_config_valid = false;
        } else if (cfg.role == ROLE_ANCHOR) {
            if (cfg.anchor_id < 1 || cfg.anchor_id > 4) {
                is_config_valid = false;
            }
        } else if (cfg.role != ROLE_TAG) {
            is_config_valid = false;
        }
    }

    bool is_provisioning = !is_config_valid;
    bool manual_override = false;

    if (!is_provisioning) {
        manual_override = hal_button_held_for_ms(2000);
        if (manual_override) {
            ESP_LOGW(TAG, "USER button 2sn basılı → manual config mode");
        }
    } else {
        ESP_LOGW(TAG, "Geçersiz veya atanmamış konfigürasyon (role=%d, anchor_id=%d) → provisioning mode",
                 cfg.role, cfg.anchor_id);
    }

    if (manual_override) {
        // RPC kanalını her durumda aç
        ESP_ERROR_CHECK(ips_provision_start(&cfg, true));
        ips_config_mode_run(&cfg);  /* dönmez, esp_restart */
    }

    if (is_provisioning) {
        // RPC kanalını her durumda aç
        ESP_ERROR_CHECK(ips_provision_start(&cfg, true));
        ESP_LOGI(TAG, "PROVISIONING MODE — bekliyor");
        hal_led_set(LED_BLINK_5HZ);   // hızlı blink = "atanmamış"
        for (;;) {
            vTaskDelay(pdMS_TO_TICKS(60000));
        }
    }

    // Normal production mode
    ESP_ERROR_CHECK(ips_provision_start(&cfg, false));

    ESP_LOGI(TAG, "Role: %s  anchor_id=%d  ch=%d  master=%d",
             cfg.role == ROLE_TAG ? "TAG" :
             cfg.role == ROLE_ANCHOR ? "ANCHOR" : "?",
             cfg.anchor_id, cfg.wifi_ch, cfg.is_master);

    /* ── Rol bazlı dispatch ─────────────────────────────────────── */
    if (cfg.role == ROLE_TAG) {
        ESP_LOGI(TAG, "TAG: BMI160 init");
        esp_err_t imu_err = bmi160_init();
        if (imu_err != ESP_OK) {
            ESP_LOGE(TAG, "BMI160 init failed: %s! Tag running without IMU.", esp_err_to_name(imu_err));
        }

        /* Gravity sanity (tag düz konumda mı?) */
        if (!bmi160_sanity_z_axis_gravity()) {
            ESP_LOGW(TAG, "BMI160 sanity fail — tag yatay değil veya konfig hatalı");
        }

        /* 10 sn statik gyro kalibrasyon, NVS'e yaz */
        int16_t bias[3];
        if (bmi160_calibrate_gyro_static(bias, 10000) == ESP_OK) {
            cfg.imu_bgx = bias[0];
            cfg.imu_bgy = bias[1];
            cfg.imu_bgz = bias[2];
            ips_nvs_save(&cfg);
            ESP_LOGI(TAG, "Bias değerleri NVS'e kaydedildi.");
        }

        /* ipsRadio init (tag tarafı) */
        ESP_ERROR_CHECK(ips_radio_init(cfg.wifi_ch));
        
        /* M4 Tag App Start */
        ESP_LOGI(TAG, "Tag app başlatılıyor...");
        ESP_ERROR_CHECK(ips_app_tag_start(&cfg));

        /* Sonsuza kadar — task'ler arka planda */
        hal_led_set(LED_ON);
        for (;;) {
            /* Debug için her 10 saniyede bir stats basılabilir, 
               ancak UART binary formata gectigi icin console loglari suppress edildi. 
               Bu loop background'da kalmak icin vTaskDelay cagirir. */
            vTaskDelay(pdMS_TO_TICKS(60000));
        }

    } else if (cfg.role == ROLE_ANCHOR && cfg.is_master) {
        /* M1 — ESP-NOW Radio */
        ESP_ERROR_CHECK(ips_radio_init(cfg.wifi_ch));

        /* M5.a — Anchor App Master */
        ESP_LOGI(TAG, "ANCHOR A1 (master) — App başlatılıyor");
        ESP_ERROR_CHECK(ips_app_anchor_master_start(&cfg));

        /* app_main idle, task'ler arka planda çalışacak */
        for (;;) vTaskDelay(pdMS_TO_TICKS(60000));

    } else if (cfg.role == ROLE_ANCHOR) {
        /* M1 — ESP-NOW Radio */
        ESP_ERROR_CHECK(ips_radio_init(cfg.wifi_ch));

        /* M5.b — Anchor App Slave */
        ESP_LOGI(TAG, "ANCHOR A%d (slave) — App başlatılıyor", cfg.anchor_id);
        ESP_ERROR_CHECK(ips_app_anchor_slave_start(&cfg));

        /* app_main idle, task'ler arka planda çalışacak */
        for (;;) vTaskDelay(pdMS_TO_TICKS(60000));
    }
}
