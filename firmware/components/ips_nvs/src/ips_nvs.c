#include "ips_nvs.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "esp_log.h"
#include <string.h>

#define NVS_NAMESPACE "ips_cfg"

static const char *TAG = "ips_nvs";

static esp_err_t read_u8(nvs_handle_t h, const char *key, uint8_t *out, uint8_t default_val) {
    esp_err_t err = nvs_get_u8(h, key, out);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        *out = default_val;
        return ESP_OK;
    }
    return err;
}

static esp_err_t read_i16(nvs_handle_t h, const char *key, int16_t *out, int16_t default_val) {
    esp_err_t err = nvs_get_i16(h, key, out);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        *out = default_val;
        return ESP_OK;
    }
    return err;
}

static esp_err_t read_float_blob(nvs_handle_t h, const char *key, float *out, float default_val) {
    size_t required = sizeof(float);
    esp_err_t err = nvs_get_blob(h, key, out, &required);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        *out = default_val;
        return ESP_OK;
    }
    if (err == ESP_OK && required != sizeof(float)) {
        ESP_LOGW(TAG, "%s blob has wrong size (%u), using default", key, (unsigned)required);
        *out = default_val;
    }
    return err;
}

esp_err_t ips_nvs_init(void) {
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_LOGW(TAG, "NVS corrupt or version changed, erasing");
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    return err;
}

void ips_nvs_set_defaults(ips_config_t *cfg) {
    memset(cfg, 0, sizeof(*cfg));
    cfg->role            = ROLE_UNSET;
    cfg->anchor_id       = 0;
    cfg->is_master       = false;
    cfg->wifi_ch         = 6;
    cfg->imu_bgx         = 0;
    cfg->imu_bgy         = 0;
    cfg->imu_bgz         = 0;
    cfg->anchor_pos_x    = 0.0f;
    cfg->anchor_pos_y    = 0.0f;
    cfg->tag_tx_mode     = 1;   // default: BROADCAST (yeni sistem)
    cfg->schema_version  = IPS_NVS_SCHEMA_VERSION;
}

esp_err_t ips_nvs_load(ips_config_t *out) {
    if (!out) return ESP_ERR_INVALID_ARG;
    memset(out, 0, sizeof(*out));

    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h);
    if (err == ESP_ERR_NVS_NOT_FOUND) {
        ips_nvs_set_defaults(out);
        return ESP_ERR_NVS_NOT_FOUND;
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "nvs_open failed: %s", esp_err_to_name(err));
        return err;
    }

    // Schema versiyonunu oku — "schema_ver" veya eski "ver" anahtarını tara. Yoksa v1 varsay.
    uint8_t schema_ver = 1;
    esp_err_t ver_err = nvs_get_u8(h, "schema_ver", &schema_ver);
    if (ver_err == ESP_ERR_NVS_NOT_FOUND) {
        ver_err = nvs_get_u8(h, "ver", &schema_ver);
        if (ver_err == ESP_ERR_NVS_NOT_FOUND) {
            schema_ver = 1;
        }
    } else if (ver_err != ESP_OK) {
        nvs_close(h);
        return ver_err;
    }

    bool needs_migration = (schema_ver < IPS_NVS_SCHEMA_VERSION);
    bool from_v1 = (schema_ver == 1);
    bool from_v2 = (schema_ver == 2);

    // ─── v1 alanları (her schema versiyonunda var) ───────────
    uint8_t role_u8 = 0;
    read_u8(h, "role", &role_u8, 0);

    if (needs_migration) {
        // v1 role mapping: ANCHOR(0)->1, TAG(1)->2, UNSET(255)->0
        if (role_u8 == 0) {
            out->role = ROLE_ANCHOR;
        } else if (role_u8 == 1) {
            out->role = ROLE_TAG;
        } else {
            out->role = ROLE_UNSET;
        }
    } else {
        out->role = (ips_role_t)role_u8;
    }

    read_u8(h, "anchor_id", &out->anchor_id, 0);

    uint8_t master_u8 = 0;
    read_u8(h, "is_master", &master_u8, 0);
    out->is_master = (master_u8 != 0);

    read_u8(h, "wifi_ch", &out->wifi_ch, 6);
    read_i16(h, "imu_bgx", &out->imu_bgx, 0);
    read_i16(h, "imu_bgy", &out->imu_bgy, 0);
    read_i16(h, "imu_bgz", &out->imu_bgz, 0);

    // ─── v2 alanları (yoksa default) ─────────────────────────
    read_float_blob(h, "pos_x", &out->anchor_pos_x, 0.0f);
    read_float_blob(h, "pos_y", &out->anchor_pos_y, 0.0f);

    // ─── v3 alanları (yoksa default: BROADCAST) ──────────────
    read_u8(h, "tag_tx_mode", &out->tag_tx_mode, 1);   // default 1=BROADCAST

    out->schema_version = IPS_NVS_SCHEMA_VERSION;

    nvs_close(h);

    // Migration: eski schemadan geliyorsa hemen yeni versiyonu yaz
    if (needs_migration) {
        const char *from_ver = from_v1 ? "v1" : (from_v2 ? "v2" : "?");
        ESP_LOGI(TAG, "Migrating NVS schema %s -> v%u", from_ver, IPS_NVS_SCHEMA_VERSION);
        esp_err_t mig_err = ips_nvs_save(out);
        if (mig_err != ESP_OK) {
            ESP_LOGW(TAG, "Migration save failed: %s", esp_err_to_name(mig_err));
        } else {
            ESP_LOGI(TAG, "Migration complete");
        }
    }

    ESP_LOGI(TAG, "NVS loaded · role=%d anchor_id=%d master=%d ch=%d "
                  "pos=(%.2f, %.2f) tag_tx_mode=%d schema=v%u",
              out->role, out->anchor_id, out->is_master, out->wifi_ch,
              out->anchor_pos_x, out->anchor_pos_y,
              out->tag_tx_mode, out->schema_version);
    return ESP_OK;
}

esp_err_t ips_nvs_save(const ips_config_t *cfg) {
    if (!cfg) return ESP_ERR_INVALID_ARG;

    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;

    // Schema version (her zaman v3)
    nvs_set_u8(h, "schema_ver", IPS_NVS_SCHEMA_VERSION);

    nvs_set_u8(h, "role", (uint8_t)cfg->role);
    nvs_set_u8(h, "anchor_id", cfg->anchor_id);
    nvs_set_u8(h, "is_master", cfg->is_master ? 1 : 0);
    nvs_set_u8(h, "wifi_ch", cfg->wifi_ch);
    nvs_set_i16(h, "imu_bgx", cfg->imu_bgx);
    nvs_set_i16(h, "imu_bgy", cfg->imu_bgy);
    nvs_set_i16(h, "imu_bgz", cfg->imu_bgz);

    float px_val = cfg->anchor_pos_x;
    float py_val = cfg->anchor_pos_y;
    nvs_set_blob(h, "pos_x", &px_val, sizeof(float));
    nvs_set_blob(h, "pos_y", &py_val, sizeof(float));

    // v3 alanı
    nvs_set_u8(h, "tag_tx_mode", cfg->tag_tx_mode);

    err = nvs_commit(h);
    nvs_close(h);

    if (err == ESP_OK) {
        ESP_LOGI(TAG, "NVS saved · role=%d pos=(%.2f, %.2f)",
                  cfg->role, cfg->anchor_pos_x, cfg->anchor_pos_y);
    }
    return err;
}

esp_err_t ips_nvs_erase_all(void) {
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NAMESPACE, NVS_READWRITE, &h);
    if (err != ESP_OK) return err;

    err = nvs_erase_all(h);
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);

    ESP_LOGW(TAG, "NVS erased (factory reset)");
    return err;
}
