# The helper on ESP8266_RTOS_SDK v3.4: one source, built for each link by
# build.sh (make app APP_OFFSET=... APP_SIZE=... LINK_HIGH=... HELPER_STOCK=...).
PROJECT_NAME := helper
# The app description's version, the core's (helper_core.h's BRIDGE_VERSION).
PROJECT_VER := $(shell sed -n 's/^\#define BRIDGE_VERSION "\(.*\)"/\1/p' $(dir $(lastword $(MAKEFILE_LIST)))../core/helper_core.h)

# The SDK's components the helper uses none of, left out of the build.
EXCLUDE_COMPONENTS := mqtt coap protobuf-c protocomm wifi_provisioning esp_http_client esp_http_server \
    esp_https_ota esp-tls tcp_transport openssl json jsmn libsodium fatfs spiffs wear_levelling freemodbus mdns \
    console esp-wolfssl spi_ram http_parser esp_gdbstub

# The image starts at helper_entry (entry_esp8266.c); and what the build
# leaves out of the SDK, each call sent to sdk_trims.c.
EXTRA_LDFLAGS += -Wl,-e,helper_entry -Wl,-u,helper_entry \
    -Wl,--wrap=esp_vfs_dev_uart_register -Wl,--wrap=esp_now_deinit -Wl,--wrap=sha256_vector

include $(IDF_PATH)/make/project.mk
