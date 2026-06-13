/**
 * @file ips_tdma.h
 * @brief TDMA master/slave API — M2.a, M2.b
 * Ref: 00_arch_ref.md §0.7, firmware_master.md §8 M2.a/M2.b
 */
#ifndef IPS_TDMA_H
#define IPS_TDMA_H

#include "esp_err.h"
#include <stdint.h>
#include <stdbool.h>

/* Master (A1) — M2.a */
esp_err_t ips_tdma_master_start(void);
void      ips_tdma_master_stop(void);
uint32_t  ips_tdma_master_get_superframe(void);

/* Slave (A2-A4) — M2.b */
esp_err_t ips_tdma_slave_start(uint8_t anchor_id);
void      ips_tdma_slave_stop(void);
bool      ips_tdma_slave_is_synced(void);
int16_t   ips_tdma_slave_get_drift_us(void);  /* master'a göre offset µs, sync yoksa 0 */

/* TODO: M2.a, M2.b session'larında implement edilecek */

#endif /* IPS_TDMA_H */
