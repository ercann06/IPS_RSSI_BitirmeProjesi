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

/* ── Bridge Wrapper Protocol (UPDATE-BRIDGE-01) ─────────────────────
 *
 * A1 master anchor, ESP-NOW'dan yakaladığı frame'leri bu format ile
 * USB-UART üzerinden PC'ye geçirir.
 *
 * Format: [magic 2B] [frame_type 1B] [length 1B] [payload N B] [crc8 1B]
 *
 * magic     = 0xAA 0x55 (mevcut tag frame magic ile aynı)
 * frame_type:
 *   0x01 = tag data    (24 byte payload: ips_bridge_tag_payload_t)
 *   0x02 = anchor telemetry (16 byte payload: ips_bridge_telemetry_payload_t)
 * length    = payload byte sayısı
 * crc8      = ips_crc8(payload, length) — sadece payload üzerinde
 */

#define IPS_BRIDGE_MAGIC_0              IPS_FRAME_MAGIC_0   /* 0xAA */
#define IPS_BRIDGE_MAGIC_1              IPS_FRAME_MAGIC_1   /* 0x55 */

#define BRIDGE_FRAME_TAG_DATA           0x01
#define BRIDGE_FRAME_ANCHOR_TELEMETRY   0x02

/** Bridge wrapper header — 4 byte fixed, payload ve CRC bunu takip eder */
typedef struct __attribute__((packed)) {
    uint8_t  magic[2];     /* 0xAA 0x55 */
    uint8_t  frame_type;   /* BRIDGE_FRAME_* */
    uint8_t  length;       /* payload uzunluğu (byte) */
} ips_bridge_wrapper_header_t;

_Static_assert(sizeof(ips_bridge_wrapper_header_t) == 4, "wrapper header size mismatch");

/** Tag broadcast payload — tag'in ESP-NOW frame'i (24 byte) */
typedef struct __attribute__((packed)) {
    uint8_t  source_anchor_id;    /* 0 = tag */
    int8_t   rssi_seen_by_bridge; /* A1'in tag'i duyduğu güç (dBm) */
    uint32_t timestamp_us;        /* tag boot'undan beri µs */
    int8_t   rssi[4];             /* dBm, -128 = invalid (tag'in 4 anchor'ı duyma seviyesi) */
    int16_t  accel[3];            /* raw int16 (BMI160 ±4g scale) */
    int16_t  gyro[3];             /* raw int16 (BMI160 ±500°/s scale) */
} ips_bridge_tag_payload_t;

_Static_assert(sizeof(ips_bridge_tag_payload_t) == 22, "tag payload size mismatch");

/** Anchor durum telemetry payload — A1-A4 kendi durumunu yayınlar (16 byte) */
typedef struct __attribute__((packed)) {
    uint8_t  source_anchor_id;    /* 1..4 */
    int8_t   rssi_seen_by_bridge; /* A1'in bu anchor'ı duyduğu güç; A1 kendi için 0 */
    uint32_t uptime_s;            /* boot'tan beri saniye */
    uint32_t broadcast_count;     /* boot'tan beri ESP-NOW broadcast sayısı */
    uint8_t  sync_state;          /* 0=lost, 1=synced, 2=master (A1 kendisi için) */
    int16_t  sync_drift_us;       /* master'a göre offset µs (slave için); A1 için 0 */
    uint8_t  reserved[3];         /* gelecek kullanım için, 0x00 */
} ips_bridge_telemetry_payload_t;

_Static_assert(sizeof(ips_bridge_telemetry_payload_t) == 16, "telemetry payload size mismatch");

/* ── Wireless Command Framework (UPDATE-WCONFIG-01) ────────────────────
 *
 * Bridge çift yönlü hale getirildi: PC → A1 → unicast → hedef anchor.
 *
 * Frame tipleri (mevcut 0x01/0x02 yanına):
 *   0x03 = command request  (PC → A1 USB, A1 → target ESP-NOW unicast)
 *   0x04 = command ack      (target → A1 ESP-NOW, A1 → PC USB)
 *
 * Command type'lar (request payload'ının cmd_id alanı):
 *   0x01 = SET_POSITION — anchor NVS'ini güncelle
 */

#define BRIDGE_FRAME_COMMAND_REQUEST     0x03
#define BRIDGE_FRAME_COMMAND_ACK         0x04

#define BRIDGE_CMD_SET_POSITION          0x01
/* İleride: BRIDGE_CMD_IDENTIFY=0x02, BRIDGE_CMD_REBOOT=0x03, ... */

/** PC → A1 (USB) → hedef anchor (ESP-NOW unicast) — 21 byte */
typedef struct __attribute__((packed)) {
    uint8_t  cmd_id;              /* BRIDGE_CMD_* hangi komut */
    uint8_t  target_anchor_id;   /* 1..4 */
    uint16_t request_id;          /* PC eşleştirme — ack ile pair */
    uint8_t  payload[16];         /* komuta özel veri (set_position: 8 byte) */
    uint8_t  payload_len;         /* gerçek kullanılan payload byte sayısı */
} ips_bridge_command_request_t;

_Static_assert(sizeof(ips_bridge_command_request_t) == 21, "cmd_req size mismatch");

/** set_position komutu için payload — 8 byte */
typedef struct __attribute__((packed)) {
    float  pos_x;   /* m */
    float  pos_y;   /* m */
} ips_bridge_set_position_payload_t;

_Static_assert(sizeof(ips_bridge_set_position_payload_t) == 8, "set_pos size mismatch");

/** hedef anchor → A1 (ESP-NOW) → PC (USB) — 20 byte */
typedef struct __attribute__((packed)) {
    uint8_t  cmd_id;               /* hangi komuta cevap */
    uint8_t  responder_anchor_id;  /* yanıt veren anchor */
    uint16_t request_id;           /* PC eşleştirme */
    uint8_t  ok;                   /* 0 = fail, 1 = success */
    uint8_t  error_code;           /* 0 = OK, diğerleri tip-spesifik */
    uint8_t  msg[14];              /* null-terminated string, max 13 char + null */
} ips_bridge_command_ack_t;

_Static_assert(sizeof(ips_bridge_command_ack_t) == 20, "cmd_ack size mismatch");

#endif /* IPS_PROTOCOL_H */
