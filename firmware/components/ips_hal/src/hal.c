#include "hal.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "hal";

static volatile led_mode_t s_mode = LED_OFF;

static void led_task(void *arg) {
    bool level = false;
    for (;;) {
        led_mode_t m = s_mode;  // volatile read
        TickType_t delay;
        switch (m) {
            case LED_OFF:        gpio_set_level(PIN_LED, 0); vTaskDelay(pdMS_TO_TICKS(100)); continue;
            case LED_ON:         gpio_set_level(PIN_LED, 1); vTaskDelay(pdMS_TO_TICKS(100)); continue;
            case LED_BLINK_1HZ:  delay = pdMS_TO_TICKS(500); break;   // 1 Hz = toggle her 500ms
            case LED_BLINK_2HZ:  delay = pdMS_TO_TICKS(250); break;
            case LED_BLINK_5HZ:  delay = pdMS_TO_TICKS(100); break;
            case LED_BLINK_10HZ: delay = pdMS_TO_TICKS(50);  break;
            default:             delay = pdMS_TO_TICKS(100); break;
        }
        level = !level;
        gpio_set_level(PIN_LED, level);
        vTaskDelay(delay);
    }
}

void hal_led_init(void) {
    // Strapping pini temizle
    gpio_reset_pin(PIN_LED);
    gpio_set_direction(PIN_LED, GPIO_MODE_OUTPUT);
    gpio_set_level(PIN_LED, 0); // Boot anında LOW

    s_mode = LED_OFF;
    xTaskCreatePinnedToCore(led_task, "hal_led", 2048, NULL, 1, NULL, 1);
}

void hal_led_set(led_mode_t mode) {
    s_mode = mode;
}

led_mode_t hal_led_get(void) {
    return s_mode;
}

void hal_button_init(void) {
    gpio_reset_pin(PIN_USER_BUTTON);
    gpio_set_direction(PIN_USER_BUTTON, GPIO_MODE_INPUT);
    gpio_pullup_en(PIN_USER_BUTTON);
}

bool hal_button_is_pressed(void) {
    return gpio_get_level(PIN_USER_BUTTON) == 0;
}

bool hal_button_held_for_ms(uint32_t hold_ms) {
    if (!hal_button_is_pressed()) return false;  // erken çıkış
    const TickType_t step = pdMS_TO_TICKS(20);
    const uint32_t steps = hold_ms / 20;
    for (uint32_t i = 0; i < steps; i++) {
        vTaskDelay(step);
        if (!hal_button_is_pressed()) return false;
    }
    return true;
}

void ips_hal_init(void) {
    hal_led_init();
    hal_button_init();
}
