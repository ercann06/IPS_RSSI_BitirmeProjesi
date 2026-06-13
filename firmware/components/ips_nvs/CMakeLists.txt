idf_component_register(
    SRCS "src/ips_nvs.c"
    INCLUDE_DIRS "include"
    REQUIRES nvs_flash ips_hal
)
