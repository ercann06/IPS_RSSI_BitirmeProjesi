/**
 * @file ips_error.h
 * @brief RSSI-IPS Custom Error Codes
 *
 * Ref: firmware_master.md §7.2
 */

#ifndef IPS_ERROR_H
#define IPS_ERROR_H

typedef enum {
    IPS_OK = 0,

    /* NVS errors (0x1000) */
    IPS_ERR_NVS_NO_ROLE         = 0x1000,
    IPS_ERR_NVS_WRITE_FAIL,
    IPS_ERR_NVS_READ_FAIL,
    IPS_ERR_NVS_SCHEMA_MISMATCH,

    /* BMI160 errors (0x1100) */
    IPS_ERR_BMI_BAD_CHIPID      = 0x1100,
    IPS_ERR_BMI_PMU_NOT_NORMAL,
    IPS_ERR_BMI_I2C_FAIL,
    IPS_ERR_BMI_TIMEOUT,

    /* Frame errors (0x1200) */
    IPS_ERR_FRAME_CRC           = 0x1200,
    IPS_ERR_FRAME_MAGIC,

    /* Radio errors (0x1300) */
    IPS_ERR_ANCHOR_ID_INVALID   = 0x1300,
    IPS_ERR_RADIO_INIT_FAIL,
    IPS_ERR_RADIO_SEND_FAIL,

    /* TDMA errors (0x1400) */
    IPS_ERR_TDMA_SYNC_LOST      = 0x1400,
    IPS_ERR_TDMA_TIMER_FAIL,

    /* General (0x1500) */
    IPS_ERR_INVALID_CONFIG      = 0x1500,
    IPS_ERR_TASK_CREATE_FAIL,
} ips_err_t;

/**
 * Error code to human-readable string.
 * Implementasyonu app_main.c veya ayrı bir .c dosyasında olacak.
 */
const char *ips_err_to_name(ips_err_t err);

#endif /* IPS_ERROR_H */
