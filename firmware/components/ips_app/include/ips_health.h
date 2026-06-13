#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

// Tag tarafı: anchor i için son paket `timeout_ms`'den daha yakın mı?
// `i` 0..3 (anchor 1..4 mapped).
bool ips_health_anchor_alive(uint8_t i, uint32_t timeout_ms);

// Tag tarafı: kaç anchor canlı (timeout_ms eşiği ile)
uint8_t ips_health_anchors_alive_count(uint32_t timeout_ms);

// Tag tarafı: alive count'a göre LED moduna karar verir ve set eder.
// 4/4 → LED_ON, 3/4 → LED_BLINK_2HZ, ≤2/4 → LED_BLINK_5HZ
void ips_health_apply_led_policy(void);

// Diagnostic: tüm system stats text olarak print eder (anchor durumları,
// frame sayaçları, EKF için tag-side info).
void ips_health_print_diag(void);

// Tag tarafında health task'i başlatır
esp_err_t ips_health_start_tag(void);
