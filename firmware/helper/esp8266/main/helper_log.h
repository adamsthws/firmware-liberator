/*
 * The helper's log lines on the RTOS SDK: its own tag at info, where the SDK
 * logs errors alone (sdkconfig.defaults).  The run's evidence and the
 * emulator read them on the serial port.
 */
#ifndef HELPER_LOG_H
#define HELPER_LOG_H

#include "esp_log.h"

#undef LOG_LOCAL_LEVEL
#define LOG_LOCAL_LEVEL ESP_LOG_INFO
#define LOG_TAG "autoflash_bridge"
#define log_info(...) ESP_LOGI(LOG_TAG, __VA_ARGS__)
#define log_warn(...) ESP_LOGW(LOG_TAG, __VA_ARGS__)
#define log_error(...) ESP_LOGE(LOG_TAG, __VA_ARGS__)

#endif
