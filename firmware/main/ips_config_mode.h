#pragma once
#include "ips_nvs.h"

// Bloklayıcı. UART üzerinden menü gösterir, kullanıcı [r] yazana kadar
// `cfg` üzerinde değişiklik yapılır. Çıkışta NVS'e yazılır ve esp_restart()
// çağrılır — bu fonksiyon **dönmez**.
void ips_config_mode_run(ips_config_t *cfg);
