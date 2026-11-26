/*
 * The helper's log lines on ESP-IDF: its own tag, raised to info as it starts
 * (app_main), where every other tag logs warnings alone (sdkconfig.defaults).
 * The run's evidence and the emulator's suites read them on the serial port.
 */
#ifndef HELPER_LOG_H
#define HELPER_LOG_H

#include "esp_log.h"

#define LOG_TAG "autoflash_bridge"
#define log_info(...) ESP_LOGI(LOG_TAG, __VA_ARGS__)
#define log_warn(...) ESP_LOGW(LOG_TAG, __VA_ARGS__)
#define log_error(...) ESP_LOGE(LOG_TAG, __VA_ARGS__)

#endif
