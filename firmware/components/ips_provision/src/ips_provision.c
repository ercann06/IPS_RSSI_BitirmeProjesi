#include "ips_provision.h"
#include "ips_nvs.h"
#include "hal_led.h"
#include "cJSON.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <string.h>
#include <stdio.h>
#include <ctype.h>
#include <math.h>

static const char *TAG = "provision";
static bool s_is_provisioning_mode = false;

static void send_json(cJSON *response) {
    char *str = cJSON_PrintUnformatted(response);
    if (str) {
        printf("%s\n", str);   // newline terminator zorunlu
        fflush(stdout);
        cJSON_free(str);
    }
}

static void send_error(const char *error_code, const char *msg) {
    cJSON *resp = cJSON_CreateObject();
    cJSON_AddStringToObject(resp, "type", "ack");
    cJSON_AddBoolToObject(resp, "ok", false);
    cJSON_AddStringToObject(resp, "error", error_code);
    cJSON_AddStringToObject(resp, "msg", msg);
    send_json(resp);
    cJSON_Delete(resp);
}

static void handle_whoami(void) {
    ips_config_t cfg;
    ips_nvs_load(&cfg);

    uint8_t mac[6];
    esp_read_mac(mac, ESP_MAC_WIFI_STA);

    char mac_str[18];
    snprintf(mac_str, sizeof(mac_str), "%02X:%02X:%02X:%02X:%02X:%02X",
              mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);

    const char *role_str = "UNSET";
    if (cfg.role == ROLE_ANCHOR) {
        switch (cfg.anchor_id) {
            case 1: role_str = "A1"; break;
            case 2: role_str = "A2"; break;
            case 3: role_str = "A3"; break;
            case 4: role_str = "A4"; break;
        }
    } else if (cfg.role == ROLE_TAG) {
        role_str = "TAG";
    }

    cJSON *resp = cJSON_CreateObject();
    cJSON_AddStringToObject(resp, "type", "ack");
    cJSON_AddStringToObject(resp, "mac", mac_str);
    cJSON_AddStringToObject(resp, "role", role_str);
    cJSON_AddNumberToObject(resp, "anchor_id", cfg.anchor_id);
    cJSON_AddBoolToObject(resp, "is_master", cfg.is_master);

    cJSON *pos = cJSON_CreateArray();
    cJSON_AddItemToArray(pos, cJSON_CreateNumber(cfg.anchor_pos_x));
    cJSON_AddItemToArray(pos, cJSON_CreateNumber(cfg.anchor_pos_y));
    cJSON_AddItemToObject(resp, "pos", pos);

    cJSON_AddStringToObject(resp, "fw_ver", IPS_FW_VERSION);
    cJSON_AddNumberToObject(resp, "uptime_s", esp_timer_get_time() / 1000000);
    cJSON_AddStringToObject(resp, "mode",
                             s_is_provisioning_mode ? "provisioning" : "production");

    send_json(resp);
    cJSON_Delete(resp);
}

static void handle_set_role(cJSON *req) {
    cJSON *role_item = cJSON_GetObjectItem(req, "role");
    cJSON *master_item = cJSON_GetObjectItem(req, "is_master");
    cJSON *pos_item = cJSON_GetObjectItem(req, "pos");

    if (!cJSON_IsString(role_item)) {
        send_error("INVALID_ROLE", "role must be string");
        return;
    }

    const char *role_str = role_item->valuestring;
    ips_config_t cfg;
    ips_nvs_load(&cfg);

    // Reset all role fields first
    cfg.role = ROLE_UNSET;
    cfg.anchor_id = 0;
    cfg.is_master = false;
    cfg.anchor_pos_x = 0.0f;
    cfg.anchor_pos_y = 0.0f;

    bool is_master_req = cJSON_IsTrue(master_item);

    if (strcmp(role_str, "A1") == 0) {
        if (!is_master_req) {
            send_error("INVALID_ROLE", "A1 must have is_master=true");
            return;
        }
        cfg.role = ROLE_ANCHOR;
        cfg.anchor_id = 1;
        cfg.is_master = true;
    } else if (strcmp(role_str, "A2") == 0 ||
                strcmp(role_str, "A3") == 0 ||
                strcmp(role_str, "A4") == 0) {
        if (is_master_req) {
            send_error("INVALID_ROLE", "Only A1 can be master");
            return;
        }
        cfg.role = ROLE_ANCHOR;
        cfg.anchor_id = role_str[1] - '0';
    } else if (strcmp(role_str, "TAG") == 0) {
        cfg.role = ROLE_TAG;
    } else if (strcmp(role_str, "UNSET") == 0) {
        // Already reset above
    } else {
        send_error("INVALID_ROLE", "Unknown role");
        return;
    }

    // Pos (sadece anchor için, tag için ignore)
    if (cfg.role == ROLE_ANCHOR && cJSON_IsArray(pos_item) &&
        cJSON_GetArraySize(pos_item) == 2) {
        cJSON *x = cJSON_GetArrayItem(pos_item, 0);
        cJSON *y = cJSON_GetArrayItem(pos_item, 1);
        if (cJSON_IsNumber(x) && cJSON_IsNumber(y)) {
            float fx = (float)x->valuedouble;
            float fy = (float)y->valuedouble;
            if (isnan(fx) || isnan(fy) || isinf(fx) || isinf(fy)) {
                send_error("INVALID_POS", "pos contains NaN or Inf");
                return;
            }
            cfg.anchor_pos_x = fx;
            cfg.anchor_pos_y = fy;
        }
    }

    esp_err_t err = ips_nvs_save(&cfg);
    if (err != ESP_OK) {
        send_error("NVS_ERROR", esp_err_to_name(err));
        return;
    }

    cJSON *resp = cJSON_CreateObject();
    cJSON_AddStringToObject(resp, "type", "ack");
    cJSON_AddBoolToObject(resp, "ok", true);
    cJSON_AddStringToObject(resp, "msg", "Role saved, reboot to apply");
    send_json(resp);
    cJSON_Delete(resp);

    ESP_LOGI(TAG, "Role set: %s, pos=(%.2f, %.2f)",
              role_str, cfg.anchor_pos_x, cfg.anchor_pos_y);
}

static void identify_task(void *arg) {
    uint32_t duration_ms = (uint32_t)(uintptr_t)arg;
    led_mode_t saved = hal_led_get();
    hal_led_set(LED_BLINK_10HZ);
    vTaskDelay(pdMS_TO_TICKS(duration_ms));
    hal_led_set(saved);
    vTaskDelete(NULL);
}

void ips_provision_identify(uint32_t duration_ms) {
    if (duration_ms == 0) duration_ms = 3000;
    if (duration_ms > 30000) duration_ms = 30000;   // güvenlik üst sınır
    xTaskCreate(identify_task, "identify", 2048,
                 (void *)(uintptr_t)duration_ms, 2, NULL);
}

static void handle_identify(cJSON *req) {
    cJSON *dur = cJSON_GetObjectItem(req, "duration_ms");
    uint32_t duration_ms = 3000;
    if (cJSON_IsNumber(dur)) {
        duration_ms = (uint32_t)dur->valuedouble;
    }
    ips_provision_identify(duration_ms);

    cJSON *resp = cJSON_CreateObject();
    cJSON_AddStringToObject(resp, "type", "ack");
    cJSON_AddBoolToObject(resp, "ok", true);
    send_json(resp);
    cJSON_Delete(resp);
}

static void reboot_task(void *arg) {
    vTaskDelay(pdMS_TO_TICKS(500));
    esp_restart();
}

static void handle_reboot(void) {
    cJSON *resp = cJSON_CreateObject();
    cJSON_AddStringToObject(resp, "type", "ack");
    cJSON_AddBoolToObject(resp, "ok", true);
    cJSON_AddStringToObject(resp, "msg", "Rebooting in 500ms");
    send_json(resp);
    cJSON_Delete(resp);

    xTaskCreate(reboot_task, "reboot", 2048, NULL, 5, NULL);
}

void handle_json_rpc(const char *line) {
    cJSON *req = cJSON_Parse(line);
    if (!req) {
        send_error("PARSE_ERROR", "JSON parse failed");
        return;
    }

    cJSON *cmd = cJSON_GetObjectItem(req, "cmd");
    if (!cJSON_IsString(cmd)) {
        send_error("PARSE_ERROR", "cmd field missing or not a string");
        cJSON_Delete(req);
        return;
    }

    const char *c = cmd->valuestring;
    if      (strcmp(c, "whoami")   == 0) handle_whoami();
    else if (strcmp(c, "set_role") == 0) handle_set_role(req);
    else if (strcmp(c, "identify") == 0) handle_identify(req);
    else if (strcmp(c, "reboot")   == 0) handle_reboot();
    else {
        char msg[64];
        snprintf(msg, sizeof(msg), "Unknown command: %s", c);
        send_error("UNKNOWN_CMD", msg);
    }

    cJSON_Delete(req);
}

static void provision_input_task(void *arg) {
    char line[256];
    while (1) {
        if (fgets(line, sizeof(line), stdin) != NULL) {
            char *p = line;
            while (*p && isspace((unsigned char)*p)) p++;
            if (*p == '{') {
                handle_json_rpc(line);
            }
        }
        vTaskDelay(pdMS_TO_TICKS(50));
    }
}

esp_err_t ips_provision_start(const ips_config_t *cfg, bool is_provisioning_mode) {
    s_is_provisioning_mode = is_provisioning_mode;

    bool need_rpc = is_provisioning_mode;
    if (!is_provisioning_mode) {
        // In production mode, we only run RPC if UART0 is NOT used for binary stream.
        if (cfg->role == ROLE_ANCHOR && cfg->is_master) {
            // A1 master uses binary UART
            need_rpc = false;
        } else if (cfg->role == ROLE_TAG && cfg->tag_tx_mode == 0) {
            // TAG in USB mode uses binary UART
            need_rpc = false;
        } else {
            // Slaves or TAG in broadcast mode can run RPC safely
            need_rpc = true;
        }
    }

    if (need_rpc) {
        xTaskCreatePinnedToCore(provision_input_task, "provision_rpc",
                                  4096, NULL, 1, NULL, 0);
    }

    ESP_LOGI(TAG, "Provision RPC active=%d · mode=%s",
              need_rpc, is_provisioning_mode ? "provisioning" : "production");
    return ESP_OK;
}
