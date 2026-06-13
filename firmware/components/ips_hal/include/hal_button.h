#pragma once
#include <stdbool.h>
#include <stdint.h>

void hal_button_init(void);

// Anlık durum (raw, debounce yok)
bool hal_button_is_pressed(void);

// Boot'tan sonra `ms` milisaniye boyunca KESİNTİSİZ basılı tutulduysa true.
// Bloklayıcı: en fazla `ms` kadar bekler.
bool hal_button_held_for_ms(uint32_t hold_ms);
