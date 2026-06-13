#pragma once
#include "esp_err.h"
#include "ips_nvs.h"

// A1 (master) için: M2.a master'ı başlat + LED + health loop
esp_err_t ips_app_anchor_master_start(const ips_config_t *cfg);

// A2-A4 (slave) için: M5.b'de implement edilir, header burada deklare
esp_err_t ips_app_anchor_slave_start(const ips_config_t *cfg);

// UPDATE-WCONFIG-01: Wireless command framework
// A1 için: USB'den gelen command_request frame'lerini ESP-NOW unicast iletir.
// ips_app_anchor_master_start içinde çağrılır.
esp_err_t ips_app_anchor_cmd_dispatcher_start(void);

// A2-A4 için: ESP-NOW recv callback'inde komut yakalar + işler.
// ips_app_anchor_slave_start içinde çağrılır.
esp_err_t ips_app_anchor_cmd_handler_start(void);
