# ips_radio component — M1, M2.a, M2.b
idf_component_register(
    SRCS "src/ips_radio.c" "src/ips_tdma_master.c" "src/ips_tdma_slave.c"
    INCLUDE_DIRS "include"
    REQUIRES esp_wifi esp_event esp_netif esp_timer ips_hal ips_common
)
