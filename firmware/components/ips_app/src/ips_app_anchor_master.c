/*
 * ips_app_anchor_master.c — A1 Dual-Role: TDMA Master + ESP-NOW Bridge
 *
 * UPDATE-BRIDGE-01: A1 artık iki görevi paralel yürütür:
 *   1. TDMA Master: sync beacon broadcast (M5.a mevcut akış, değişmez)
 *   2. Bridge: Tüm ESP-NOW broadcast'lerini yakalar, USB-UART'a geçirir
 *
 * KRİTİK: Bridge mode'da UART artık binary stream'e ait.
 *         esp_log_level_set("*", ESP_LOG_NONE) ZORUNLU.
 */

#include "ips_app_anchor.h"
#include "ips_protocol.h"
#include "ips_tdma.h"
#include "ips_radio.h"
#include "hal_led.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "esp_now.h"
#include "driver/uart.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"

#include <string.h>

static const char *TAG = "app_a1";

static QueueHandle_t s_bridge_uart_q = NULL;

/* ─── Bridge UART message type ─────────────────────────────────────── */

typedef struct {
    uint8_t  type;
    uint8_t  length;
    uint8_t  payload[64];  /* telemetry max 16B, tag payload max 24B — bol margin */
} bridge_uart_msg_t;

static void bridge_send_to_uart(uint8_t type, const uint8_t *payload, uint8_t len);

/* ─── MAC Cache and Command Framework (UPDATE-WCONFIG-01) ────────── */

typedef struct {
    uint8_t anchor_id;
    uint8_t mac[6];
    bool valid;
} anchor_mac_entry_t;

static anchor_mac_entry_t s_anchor_macs[4];   /* index = anchor_id - 1 */

static void update_anchor_mac_cache(uint8_t anchor_id, const uint8_t *mac) {
    if (anchor_id < 1 || anchor_id > 4) return;
    anchor_mac_entry_t *e = &s_anchor_macs[anchor_id - 1];
    if (!e->valid || memcmp(e->mac, mac, 6) != 0) {
        e->anchor_id = anchor_id;
        memcpy(e->mac, mac, 6);
        e->valid = true;

        /* ESP-NOW peer olarak da ekle (unicast send için gerekli) */
        esp_now_peer_info_t peer = {
            .channel = IPS_WIFI_CHANNEL,
            .encrypt = false,
            .ifidx = WIFI_IF_STA,
        };
        memcpy(peer.peer_addr, mac, 6);
        if (!esp_now_is_peer_exist(mac)) {
            esp_now_add_peer(&peer);
        }
    }
}

static esp_err_t find_anchor_mac_by_id(uint8_t anchor_id, uint8_t *out_mac) {
    if (anchor_id < 1 || anchor_id > 4) return ESP_ERR_INVALID_ARG;
    anchor_mac_entry_t *e = &s_anchor_macs[anchor_id - 1];
    if (!e->valid) return ESP_ERR_NOT_FOUND;
    memcpy(out_mac, e->mac, 6);
    return ESP_OK;
}

static void handle_command_request(const ips_bridge_command_request_t *req);
static void handle_command_locally(const ips_bridge_command_request_t *req);
static void send_command_ack_ok(uint8_t cmd_id, uint8_t anchor_id, uint16_t request_id, const char *msg);
static void send_command_ack_fail(uint8_t cmd_id, uint8_t anchor_id, uint16_t request_id, const char *err_msg);

/* USB'den gelen wrapper frame'leri parse eden task */
static void bridge_cmd_dispatcher_task(void *arg) {
    uint8_t buf[64];
    size_t buf_len = 0;

    while (1) {
        /* UART read non-blocking (driver TX/RX queue zaten install) */
        int n = uart_read_bytes(UART_NUM_0, buf + buf_len,
                                  sizeof(buf) - buf_len, pdMS_TO_TICKS(100));
        if (n <= 0) {
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        buf_len += n;

        /* Parse: magic + type + length + payload + crc */
        while (buf_len >= 5) {
            if (buf[0] != IPS_BRIDGE_MAGIC_0 || buf[1] != IPS_BRIDGE_MAGIC_1) {
                /* Sync kayıp, 1 byte at */
                memmove(buf, buf + 1, --buf_len);
                continue;
            }

            uint8_t frame_type = buf[2];
            uint8_t length = buf[3];
            size_t total = 4 + length + 1;

            if (buf_len < total) break;   /* tam frame değil, bekle */

            /* CRC kontrol */
            uint8_t calc_crc = ips_crc8(&buf[4], length);
            uint8_t recv_crc = buf[4 + length];
            if (calc_crc != recv_crc) {
                /* CRC fail, 1 byte at */
                memmove(buf, buf + 1, --buf_len);
                continue;
            }

            /* Frame OK — tipi kontrol et */
            if (frame_type == BRIDGE_FRAME_COMMAND_REQUEST &&
                length == sizeof(ips_bridge_command_request_t)) {
                handle_command_request((const ips_bridge_command_request_t *)&buf[4]);
            }

            /* Frame'i buffer'dan çıkar */
            memmove(buf, buf + total, buf_len - total);
            buf_len -= total;
        }
    }
}

/* PC'den gelen komutu hedef anchor'a ESP-NOW unicast olarak ilet */
static void handle_command_request(const ips_bridge_command_request_t *req) {
    if (req->target_anchor_id < 1 || req->target_anchor_id > 4) {
        /* Invalid target, ack gönder */
        send_command_ack_fail(req->cmd_id, 0, req->request_id, "INVALID_TARGET");
        return;
    }

    if (req->target_anchor_id == 1) {
        /* Komut A1 (kendisi) için — lokal işle, ESP-NOW yok */
        handle_command_locally(req);
        return;
    }

    /* A2/A3/A4 için MAC'i bul (peer table'dan) */
    uint8_t target_mac[6];
    if (find_anchor_mac_by_id(req->target_anchor_id, target_mac) != ESP_OK) {
        send_command_ack_fail(req->cmd_id, req->target_anchor_id, req->request_id, "MAC_NOT_FOUND");
        return;
    }

    /* Komutu hedef MAC'e unicast gönder */
    esp_err_t err = esp_now_send(target_mac, (const uint8_t *)req, sizeof(*req));
    if (err != ESP_OK) {
        send_command_ack_fail(req->cmd_id, req->target_anchor_id, req->request_id, "ESPNOW_SEND_FAIL");
    }
}

/* A1 kendisi için komut — lokal işle */
static void handle_command_locally(const ips_bridge_command_request_t *req) {
    if (req->cmd_id == BRIDGE_CMD_SET_POSITION) {
        if (req->payload_len < 8) {
            send_command_ack_fail(req->cmd_id, 1, req->request_id, "BAD_PAYLOAD");
            return;
        }
        ips_bridge_set_position_payload_t sp;
        memcpy(&sp, req->payload, sizeof(sp));

        ips_config_t cfg;
        ips_nvs_load(&cfg);
        cfg.anchor_pos_x = sp.pos_x;
        cfg.anchor_pos_y = sp.pos_y;
        esp_err_t err = ips_nvs_save(&cfg);

        if (err == ESP_OK) {
            send_command_ack_ok(req->cmd_id, 1, req->request_id, "OK");
        } else {
            send_command_ack_fail(req->cmd_id, 1, req->request_id, "NVS_FAIL");
        }
    }
}

static void send_command_ack_ok(uint8_t cmd_id, uint8_t anchor_id,
                                  uint16_t request_id, const char *msg) {
    ips_bridge_command_ack_t ack = {
        .cmd_id = cmd_id,
        .responder_anchor_id = anchor_id,
        .request_id = request_id,
        .ok = 1,
        .error_code = 0,
    };
    strncpy((char *)ack.msg, msg, sizeof(ack.msg) - 1);
    ack.msg[sizeof(ack.msg) - 1] = 0; /* Tuzak #6 */
    bridge_send_to_uart(BRIDGE_FRAME_COMMAND_ACK, (const uint8_t *)&ack, sizeof(ack));
}

static void send_command_ack_fail(uint8_t cmd_id, uint8_t anchor_id,
                                    uint16_t request_id, const char *err_msg) {
    ips_bridge_command_ack_t ack = {
        .cmd_id = cmd_id,
        .responder_anchor_id = anchor_id,
        .request_id = request_id,
        .ok = 0,
        .error_code = 1,
    };
    strncpy((char *)ack.msg, err_msg, sizeof(ack.msg) - 1);
    ack.msg[sizeof(ack.msg) - 1] = 0; /* Tuzak #6 */
    bridge_send_to_uart(BRIDGE_FRAME_COMMAND_ACK, (const uint8_t *)&ack, sizeof(ack));
}

esp_err_t ips_app_anchor_cmd_dispatcher_start(void) {
    xTaskCreatePinnedToCore(bridge_cmd_dispatcher_task, "cmd_dispatch",
                              4096, NULL, 3, NULL, 0);
    return ESP_OK;
}

/* ─── ESP-NOW Recv Callback (ESP-IDF v5.5 signature) ────────────────── */
/* TUZAK: ESP-IDF v5.5'te ilk parametre esp_now_recv_info_t* (eski uint8_t *mac) */

static void on_espnow_recv(const esp_now_recv_info_t *info,
                            const uint8_t *data, int len) {
    if (!data || len <= 0) return;

    /* Frame tipi: payload boyutuna göre ayırt et */
    if (len == (int)sizeof(ips_bridge_tag_payload_t)) {
        /* Tag broadcast — 24 byte */
        ips_bridge_tag_payload_t payload;
        memcpy(&payload, data, sizeof(payload));
        /* Bridge'in tag'i duyduğu RSSI'yı doldur */
        payload.rssi_seen_by_bridge = (int8_t)info->rx_ctrl->rssi;

        bridge_send_to_uart(BRIDGE_FRAME_TAG_DATA,
                             (const uint8_t *)&payload, sizeof(payload));

    } else if (len == (int)sizeof(ips_bridge_telemetry_payload_t)) {
        /* Slave anchor telemetry — 16 byte */
        ips_bridge_telemetry_payload_t payload;
        memcpy(&payload, data, sizeof(payload));
        payload.rssi_seen_by_bridge = (int8_t)info->rx_ctrl->rssi;

        /* MAC CACHE GÜNCELLEME */
        update_anchor_mac_cache(payload.source_anchor_id, info->src_addr);

        bridge_send_to_uart(BRIDGE_FRAME_ANCHOR_TELEMETRY,
                             (const uint8_t *)&payload, sizeof(payload));
    } else if (len == (int)sizeof(ips_bridge_command_ack_t)) {
        /* Command ACK — 20 byte */
        bridge_send_to_uart(BRIDGE_FRAME_COMMAND_ACK, data, len);
    }
    /* Bilinmeyen uzunluk: TDMA beacon (12B) veya diğer — ignore */
}

/* ─── A1 Kendi Telemetry'sini Üretir (broadcast YAPMAZ — tuzak #7) ─── */

static void a1_self_telemetry_task(void *arg) {
    uint32_t broadcast_count = 0;
    while (1) {
        vTaskDelay(pdMS_TO_TICKS(1000));   /* 1 Hz */

        /* A1 kendi telemetry'sini doğrudan UART'a yazar — broadcast yapmaz.
         * Eğer broadcast yapsaydı, kendi recv callback'inde kendi telemetry'sini
         * yakalayarak sonsuz döngüye girerdi. */
        ips_bridge_telemetry_payload_t telem = {
            .source_anchor_id    = 1,
            .rssi_seen_by_bridge = 0,        /* kendisi, anlamsız */
            .uptime_s            = (uint32_t)(esp_timer_get_time() / 1000000),
            .broadcast_count     = broadcast_count++,
            .sync_state          = 2,        /* 2 = master */
            .sync_drift_us       = 0,
            .reserved            = {0, 0, 0},
        };
        bridge_send_to_uart(BRIDGE_FRAME_ANCHOR_TELEMETRY,
                             (const uint8_t *)&telem, sizeof(telem));
    }
}

/* ─── Bridge UART TX Path ────────────────────────────────────────────── */

static void bridge_send_to_uart(uint8_t type, const uint8_t *payload, uint8_t len) {
    if (!s_bridge_uart_q) return;
    if (len > sizeof(((bridge_uart_msg_t *)0)->payload)) return;  /* güvenlik */

    bridge_uart_msg_t msg;
    msg.type   = type;
    msg.length = len;
    memcpy(msg.payload, payload, len);

    xQueueSend(s_bridge_uart_q, &msg, 0);  /* drop if full — non-blocking */
}

static void bridge_uart_tx_task(void *arg) {
    while (1) {
        bridge_uart_msg_t msg;
        if (xQueueReceive(s_bridge_uart_q, &msg, pdMS_TO_TICKS(100)) != pdTRUE) {
            continue;
        }

        /* Wrapper frame: header(4) + payload(N) + crc8(1) = N+5 byte */
        uint8_t buf[64 + 5];
        buf[0] = IPS_BRIDGE_MAGIC_0;
        buf[1] = IPS_BRIDGE_MAGIC_1;
        buf[2] = msg.type;
        buf[3] = msg.length;
        memcpy(&buf[4], msg.payload, msg.length);
        /* CRC sadece payload üzerinde */
        buf[4 + msg.length] = ips_crc8(msg.payload, msg.length);

        uart_write_bytes(UART_NUM_0, (const char *)buf, (size_t)(msg.length + 5));
    }
}

/* ─── Public start fonksiyonu ────────────────────────────────────────── */

esp_err_t ips_app_anchor_master_start(const ips_config_t *cfg) {
    if (cfg->anchor_id != 1 || !cfg->is_master) {
        /* Suppress edilmeden önce hata logla */
        esp_log_level_set("app_a1", ESP_LOG_ERROR);
        ESP_LOGE(TAG, "Bu fonksiyon sadece A1 (master) icin");
        return ESP_ERR_INVALID_STATE;
    }

    /* ─── BRIDGE setup ────────────────────────────────────────────── */

    /* UART 921600 — A1 bridge USB'ye yüksek throughput stream yapacak */
    uart_config_t uart_cfg = {
        .baud_rate  = IPS_UART_BAUD,   /* 921600, ips_protocol.h */
        .data_bits  = UART_DATA_8_BITS,
        .parity     = UART_PARITY_DISABLE,
        .stop_bits  = UART_STOP_BITS_1,
        .flow_ctrl  = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_APB,
    };
    ESP_ERROR_CHECK(uart_param_config(UART_NUM_0, &uart_cfg));
    ESP_ERROR_CHECK(uart_driver_install(UART_NUM_0, 256, 4096, 0, NULL, 0));

    /* !! LOG SUPPRESS — bridge mode'da UART artık binary stream'e ait !!
     * Bu satırdan sonra ESP_LOG* çağrıları UART'a karışır → PC parser bozulur. */
    esp_log_level_set("*", ESP_LOG_NONE);

    /* Bridge UART queue: 64 slot, her slot max 64+2 byte */
    s_bridge_uart_q = xQueueCreate(64, sizeof(bridge_uart_msg_t));
    if (!s_bridge_uart_q) return ESP_ERR_NO_MEM;

    /* ESP-NOW recv handler — ESP-IDF v5.5 signature: esp_now_recv_info_t* */
    ESP_ERROR_CHECK(esp_now_register_recv_cb(on_espnow_recv));

    /* Bridge UART TX task — Core 0 (radio Core 1'den ayrı) */
    xTaskCreatePinnedToCore(bridge_uart_tx_task, "bridge_uart_tx",
                              4096, NULL, 3, NULL, 0);

    /* Command dispatcher task'ı başlat */
    ESP_ERROR_CHECK(ips_app_anchor_cmd_dispatcher_start());

    /* A1 self-telemetry task — kendi durumunu PC'ye bildirir, broadcast YAPMAZ */
    xTaskCreatePinnedToCore(a1_self_telemetry_task, "a1_self_telem",
                              2048, NULL, 1, NULL, 1);

    /* ─── MASTER setup (M5.a mevcut akış) ────────────────────────── */
    esp_err_t err = ips_tdma_master_start();
    if (err != ESP_OK) {
        hal_led_set(LED_BLINK_10HZ);   /* init failure: hızlı blink */
        return err;
    }

    /* 2 Hz blink: M5.a ile aynı (tuzak #8 — davranış değişmemeli) */
    hal_led_set(LED_BLINK_2HZ);

    /* esp_log_level_set("*", ESP_LOG_NONE) çağrıldı, bu log görünmez — OK */
    return ESP_OK;
}
