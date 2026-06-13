# bmi160_driver component — M3
idf_component_register(
    SRCS "src/bmi160_driver.c"
    INCLUDE_DIRS "include"
    REQUIRES driver esp_timer ips_hal ips_common
)

