# The helper's core (../../core), the same on every chip, built with this
# platform's own half of it.
idf_component_register(SRCS "platform_espidf.c" "layout_espidf.c" "../../core/helper_core.c"
                            "../../core/helper_http_sockets.c"
                       INCLUDE_DIRS "." "../../core"
                       REQUIRES bootloader_support esp_timer esp_wifi app_update esp_partition nvs_flash esp_event esp_netif lwip mbedtls spi_flash)
