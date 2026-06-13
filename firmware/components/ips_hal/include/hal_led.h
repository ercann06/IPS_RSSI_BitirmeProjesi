#pragma once
#include <stdbool.h>

typedef enum {
    LED_OFF = 0,
    LED_ON,
    LED_BLINK_1HZ,    // config mode
    LED_BLINK_2HZ,    // anchor master normal / tag warning
    LED_BLINK_5HZ,    // anchor slave sync loss / tag critical
    LED_BLINK_10HZ,   // init failure
} led_mode_t;

void hal_led_init(void);             // GPIO init + task start
void hal_led_set(led_mode_t mode);   // mode değiştir (non-blocking, threadsafe)
led_mode_t hal_led_get(void);        // mevcut mode (debug)
