/*
 * The SDK's NVS, never kept: Wi-Fi is in RAM (WIFI_STORAGE_RAM) and the
 * device has no NVS partition.  Each open succeeds and holds nothing - a read
 * finds no key, a write is taken and forgotten - so the SDK takes the MAC
 * from the OTP (esp_mac_init, which fails start-up where NVS will not open),
 * and the C++ NVS library and libstdc++'s exceptions, which the SDK's system calls and
 * the net80211 blob would otherwise link, are left out.
 */

#include <stddef.h>
#include <stdint.h>

typedef int esp_err_t;
typedef uint32_t nvs_handle;
#define DONE 0
#define NOT_FOUND 0x1102 /* ESP_ERR_NVS_NOT_FOUND */

esp_err_t nvs_flash_init(void) { return DONE; }
esp_err_t nvs_open(const char *name, int mode, nvs_handle *handle) { (void)name; (void)mode; *handle = 1; return DONE; }
void nvs_close(nvs_handle handle) { (void)handle; }
esp_err_t nvs_commit(nvs_handle handle) { (void)handle; return DONE; }
esp_err_t nvs_erase_key(nvs_handle handle, const char *key) { (void)handle; (void)key; return DONE; }
esp_err_t nvs_erase_all(nvs_handle handle) { (void)handle; return DONE; }
esp_err_t nvs_get_blob(nvs_handle handle, const char *key, void *value, size_t *length) { (void)handle; (void)key; (void)value; (void)length; return NOT_FOUND; }
esp_err_t nvs_set_blob(nvs_handle handle, const char *key, const void *value, size_t length) { (void)handle; (void)key; (void)value; (void)length; return DONE; }
esp_err_t nvs_get_u8(nvs_handle handle, const char *key, uint8_t *value) { (void)handle; (void)key; (void)value; return NOT_FOUND; }
esp_err_t nvs_get_i8(nvs_handle handle, const char *key, int8_t *value) { (void)handle; (void)key; (void)value; return NOT_FOUND; }
esp_err_t nvs_get_u16(nvs_handle handle, const char *key, uint16_t *value) { (void)handle; (void)key; (void)value; return NOT_FOUND; }
esp_err_t nvs_get_u32(nvs_handle handle, const char *key, uint32_t *value) { (void)handle; (void)key; (void)value; return NOT_FOUND; }
esp_err_t nvs_set_u8(nvs_handle handle, const char *key, uint8_t value) { (void)handle; (void)key; (void)value; return DONE; }
esp_err_t nvs_set_i8(nvs_handle handle, const char *key, int8_t value) { (void)handle; (void)key; (void)value; return DONE; }
esp_err_t nvs_set_u16(nvs_handle handle, const char *key, uint16_t value) { (void)handle; (void)key; (void)value; return DONE; }
esp_err_t nvs_set_u32(nvs_handle handle, const char *key, uint32_t value) { (void)handle; (void)key; (void)value; return DONE; }
