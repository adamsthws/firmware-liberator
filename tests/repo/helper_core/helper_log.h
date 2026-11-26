/* The helper's log lines in the host tests: kept for the tests to read
 * (fake_platform.c), never printed. */
#ifndef HELPER_LOG_H
#define HELPER_LOG_H

void fake_log(char level, const char *format, ...) __attribute__((format(printf, 2, 3)));

#define log_info(...) fake_log('I', __VA_ARGS__)
#define log_warn(...) fake_log('W', __VA_ARGS__)
#define log_error(...) fake_log('E', __VA_ARGS__)

#endif
