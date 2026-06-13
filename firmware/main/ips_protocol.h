/**
 * @file ips_protocol.h
 * @brief RSSI-IPS Protocol Constants — Single Source of Truth
 *
 * Bu dosyadaki değerler pc/ips/constants.py ile birebir senkron olmalıdır.
 * Bir değer değişirse her iki dosya AYNI SESSION'da güncellenir.
 *
 * Ref: 00_arch_ref.md §0.6 Sabitler Tablosu
 */

#ifndef IPS_PROTOCOL_H
#define IPS_PROTOCOL_H

#include <stdint.h>

/* ── WiFi / ESP-NOW ────────────────────────────────────────── */
#define IPS_WIFI_CHANNEL        6       /* 2.4 GHz WiFi kanalı, sabit         */
#define IPS_ANCHOR_COUNT        4       /* toplam anchor sayısı                */

/* ── Tag → PC Frame ────────────────────────────────────────── */
#define IPS_FRAME_MAGIC_0       0xAA    /* frame başlangıç byte 0             */
#define IPS_FRAME_MAGIC_1       0x55    /* frame başlangıç byte 1             */
#define IPS_FRAME_SIZE          23      /* toplam frame byte sayısı            */

/* ── Anchor Beacon ─────────────────────────────────────────── */
#define IPS_BEACON_MAGIC        0xA5    /* beacon başlangıç byte               */
#define IPS_BEACON_SIZE         12      /* beacon byte sayısı                  */

/* ── CRC ───────────────────────────────────────────────────── */
#define IPS_CRC8_POLY           0x07    /* CRC-8/CCITT polynomial              */

/* ── UART ──────────────────────────────────────────────────── */
#define IPS_UART_BAUD           921600  /* Tag → PC UART baud rate             */

/* ── TDMA Timing ───────────────────────────────────────────── */
#define IPS_SUPERFRAME_MS       100     /* süperframe periyot (ms)             */
#define IPS_SLOT_MS             25      /* slot süresi (ms)                    */

/* ── Rate ──────────────────────────────────────────────────── */
#define IPS_IMU_RATE_HZ         100     /* BMI160 polling + frame TX rate      */
#define IPS_RSSI_RATE_HZ        10      /* anchor başına broadcast rate        */

/* ── Timeout / Invalid ─────────────────────────────────────── */
#define IPS_ANCHOR_TIMEOUT_MS   1000    /* anchor düştü kabulü                 */
#define IPS_RSSI_INVALID        (-128)  /* i8 0x80, geçersiz RSSI marker       */

/* ── Packed Structs ────────────────────────────────────────── */

/** Anchor → Tag ESP-NOW beacon (12 byte) — Ref: 00_arch_ref.md §0.8 */
typedef struct __attribute__((packed)) {
    uint8_t  magic;             /* IPS_BEACON_MAGIC (0xA5)                */
    uint8_t  anchor_id;         /* 1, 2, 3 veya 4                        */
    uint8_t  is_sync_master;    /* A1: 1, diğerleri: 0                   */
    uint32_t superframe_no;     /* monotonic counter, LE                  */
    uint8_t  tx_power_idx;      /* 0..7 (şimdilik 7=max)                 */
    uint8_t  battery_pct;       /* 0..100 (USB power → 100)              */
    uint8_t  reserved[3];       /* 0x00 padding                          */
} ips_beacon_t;

_Static_assert(sizeof(ips_beacon_t) == IPS_BEACON_SIZE, "beacon size mismatch");

/** Tag → PC binary frame (23 byte) — Ref: 00_arch_ref.md §0.9 */
typedef struct __attribute__((packed)) {
    uint8_t  magic[2];          /* {0xAA, 0x55}                          */
    uint32_t timestamp_us;      /* tag boot'undan beri µs, LE            */
    int8_t   rssi[4];           /* A1..A4 son RSSI, -128 = invalid       */
    int16_t  accel[3];          /* BMI160 raw, ±4g scale, LE             */
    int16_t  gyro[3];           /* BMI160 raw, ±500°/s scale, LE         */
    uint8_t  crc8;              /* poly 0x07, byte 2..21 üzerinde        */
} ips_frame_t;

_Static_assert(sizeof(ips_frame_t) == IPS_FRAME_SIZE, "frame size mismatch");

/* ── CRC-8 Utility ─────────────────────────────────────────── */

/**
 * CRC-8/CCITT — bit-by-bit implementation (LUT YASAK)
 * Ref: 00_arch_ref.md §0.9
 */
static inline uint8_t ips_crc8(const uint8_t *data, size_t len) {
    uint8_t crc = 0x00;
    for (size_t i = 0; i < len; i++) {
        crc ^= data[i];
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x80) ? (uint8_t)((crc << 1) ^ IPS_CRC8_POLY) : (uint8_t)(crc << 1);
        }
    }
    return crc;
}

#endif /* IPS_PROTOCOL_H */
