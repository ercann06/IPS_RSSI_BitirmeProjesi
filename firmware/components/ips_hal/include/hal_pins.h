#pragma once
#include "driver/gpio.h"

// Tag I²C pinleri (BMI160 modülü için)
static const gpio_num_t PIN_I2C_SDA     = GPIO_NUM_21;
static const gpio_num_t PIN_I2C_SCL     = GPIO_NUM_22;

// USER button — GPIO0, modülde zaten BOOT button. Boot anında HIGH (PU),
// boot sonrası input olarak okunur.
static const gpio_num_t PIN_USER_BUTTON = GPIO_NUM_0;

// Status LED — GPIO2, modülde built-in LED. Strapping pin: boot anında LOW
// veya floating olmalı, modülde pull-down ile bu garanti edilir.
static const gpio_num_t PIN_LED         = GPIO_NUM_2;

// Reserved: ileride harici LED veya logic analyzer probe noktası
static const gpio_num_t PIN_DEBUG       = GPIO_NUM_4;
