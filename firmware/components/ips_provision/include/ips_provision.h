#pragma once
#include "esp_err.h"
#include "ips_nvs.h"

#define IPS_FW_VERSION "1.1.0"

// Boot sırasında M0.b config mode'a karar verdiğinde bu task başlatılır.
// Hem production mode'da hem provisioning mode'da çağrılır — fark sadece
// "mode" alanının whoami response'da farklı dönmesi.
esp_err_t ips_provision_start(const ips_config_t *cfg, bool is_provisioning_mode);

// Bir kerelik identify (LED hızlı blink) — RPC komutuyla çağrılır.
void ips_provision_identify(uint32_t duration_ms);

// Line input'u JSON RPC olarak ele alan fonksiyon (ips_config_mode.c'nin de çağırabilmesi için)
void handle_json_rpc(const char *line);
