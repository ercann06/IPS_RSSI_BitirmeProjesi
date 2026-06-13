#include "ips_config_mode.h"
#include "ips_provision.h"
#include "hal.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <stdio.h>
#include <stdlib.h>
#include <ctype.h>

static const char *TAG = "cfg_mode";

static void print_menu(const ips_config_t *cfg) {
    printf("\n=====================================\n");
    printf("  RSSI-IPS · CONFIG MODE\n");
    printf("=====================================\n");
    printf("  Role     : %s\n",
        cfg->role == ROLE_TAG    ? "TAG" :
        cfg->role == ROLE_ANCHOR ? "ANCHOR" : "UNSET");
    if (cfg->role == ROLE_ANCHOR) {
        printf("  Anchor ID: %d  (master=%d)\n", cfg->anchor_id, cfg->is_master);
        printf("  Pos X    : %.2f m\n", cfg->anchor_pos_x);
        printf("  Pos Y    : %.2f m\n", cfg->anchor_pos_y);
    }
    printf("  WiFi ch  : %d\n", cfg->wifi_ch);
    printf("  IMU bias : gx=%d gy=%d gz=%d\n", cfg->imu_bgx, cfg->imu_bgy, cfg->imu_bgz);
    printf("\nRol seç:\n");
    printf("  [1] ANCHOR A1 (master, sync üretir)\n");
    printf("  [2] ANCHOR A2\n");
    printf("  [3] ANCHOR A3\n");
    printf("  [4] ANCHOR A4\n");
    printf("  [5] TAG\n");
    printf("  [c] WiFi kanalı değiştir\n");
    printf("  [x] X pozisyonu değiştir\n");
    printf("  [y] Y pozisyonu değiştir\n");
    printf("  [d] Defaults'a sıfırla\n");
    printf("  [r] Kaydet ve reboot\n");
    printf("> ");
    fflush(stdout);
}

void ips_config_mode_run(ips_config_t *cfg) {
    ESP_LOGI(TAG, "Config mode aktif (LED 1Hz blink)");
    hal_led_set(LED_BLINK_1HZ);

    char line[256];
    for (;;) {
        print_menu(cfg);
        if (fgets(line, sizeof(line), stdin) == NULL) {
            vTaskDelay(pdMS_TO_TICKS(50));
            continue;
        }

        // İlk non-whitespace karakteri bul
        char *p = line;
        while (*p && isspace((unsigned char)*p)) p++;
        if (*p == '\0') continue;

        // Eğer ilk karakter '{' ise, bu bir JSON RPC mesajıdır, handle et ve devam et
        if (*p == '{') {
            handle_json_rpc(line);
            continue;
        }

        // Değilse eski text menü karakter seçimi
        char c = *p;
        switch (c) {
            case '1': case '2': case '3': case '4':
                cfg->role       = ROLE_ANCHOR;
                cfg->anchor_id  = c - '0';
                cfg->is_master  = (c == '1') ? 1 : 0;
                printf("OK: ANCHOR A%d (master=%d)\n", cfg->anchor_id, cfg->is_master);
                break;
            case '5':
                cfg->role       = ROLE_TAG;
                cfg->anchor_id  = 0;
                cfg->is_master  = 0;
                printf("OK: TAG\n");
                break;
            case 'c': {
                printf("Yeni kanal (1-13): ");
                fflush(stdout);
                if (fgets(line, sizeof(line), stdin) != NULL) {
                    int ch = atoi(line);
                    if (ch >= 1 && ch <= 13) {
                        cfg->wifi_ch = (uint8_t)ch;
                        printf("OK: kanal %d\n", ch);
                    } else {
                        printf("Geçersiz\n");
                    }
                }
                break;
            }
            case 'x': {
                printf("Yeni X pozisyonu (metre): ");
                fflush(stdout);
                if (fgets(line, sizeof(line), stdin) != NULL) {
                    cfg->anchor_pos_x = strtof(line, NULL);
                    printf("OK: X = %.2f\n", cfg->anchor_pos_x);
                }
                break;
            }
            case 'y': {
                printf("Yeni Y pozisyonu (metre): ");
                fflush(stdout);
                if (fgets(line, sizeof(line), stdin) != NULL) {
                    cfg->anchor_pos_y = strtof(line, NULL);
                    printf("OK: Y = %.2f\n", cfg->anchor_pos_y);
                }
                break;
            }
            case 'd':
                ips_nvs_set_defaults(cfg);
                printf("Defaults yüklendi\n");
                break;
            case 'r': {
                esp_err_t err = ips_nvs_save(cfg);
                if (err == ESP_OK) {
                    printf("Kaydedildi. 2sn sonra reboot...\n");
                    vTaskDelay(pdMS_TO_TICKS(2000));
                    esp_restart();   // bu fonksiyon dönmez
                } else {
                    printf("HATA: NVS save başarısız (%s)\n", esp_err_to_name(err));
                }
                break;
            }
            default:
                printf("Geçersiz seçim: '%c'\n", c);
                break;
        }
    }
}
