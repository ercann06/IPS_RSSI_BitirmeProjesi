#pragma once
#include "hal_pins.h"
#include "hal_led.h"
#include "hal_button.h"

// LED + button birlikte init. app_main'in en başında bir kez çağrılır.
// ips_ prefix: ESP-IDF dahili hal_init() ile çakışmayı önler.
void ips_hal_init(void);
