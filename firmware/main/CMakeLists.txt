idf_component_register(
    SRCS "app_main.c" "ips_config_mode.c"
    INCLUDE_DIRS "."
    REQUIRES ips_hal ips_nvs ips_common ips_radio bmi160_driver ips_app ips_provision
)
