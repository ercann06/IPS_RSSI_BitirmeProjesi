# ips_app component — M4, M5.a, M5.b, M6
idf_component_register(
    SRCS "src/ips_app_tag.c" "src/ips_app_anchor_master.c" "src/ips_app_anchor_slave.c" "src/ips_health.c"
    INCLUDE_DIRS "include"
    REQUIRES ips_hal ips_nvs ips_radio bmi160_driver esp_timer ips_common
)

