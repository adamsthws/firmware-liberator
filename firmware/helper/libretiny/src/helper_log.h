/*
 * The helper's log lines on LibreTiny: its logger's, on the UART the stock
 * firmware and ESPHome print to (the emulator's serial log).  The run's
 * evidence and the emulator's suites read the core's words there, as on
 * ESP-IDF (espidf/main/helper_log.h), each line after LibreTiny's level and
 * time where ESP-IDF's has its tag.
 */
#ifndef HELPER_LOG_H
#define HELPER_LOG_H

#include <libretiny.h>

#define log_info(...) LT_I(__VA_ARGS__)
#define log_warn(...) LT_W(__VA_ARGS__)
#define log_error(...) LT_E(__VA_ARGS__)

#endif
