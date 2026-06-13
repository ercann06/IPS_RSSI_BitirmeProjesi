idf_component_register(
    SRCS "src/ips_provision.c"
    INCLUDE_DIRS "include"
    REQUIRES driver freertos hal ips_nvs json esp_timer
)
