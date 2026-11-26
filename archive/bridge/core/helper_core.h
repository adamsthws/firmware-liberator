/*
 * The helper's core: its protocol, the same on every chip it is built for.
 * The computer plans every byte a conversion writes; the helper writes it,
 * checks it and refuses what is unsafe (helper_core.c).  What each chip's
 * platform gives it is helper_platform.h; what the core gives the platform
 * back is below.
 */
#ifndef HELPER_CORE_H
#define HELPER_CORE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "helper_http.h"

/* The one version: the wrapper the updater is given and the app description
 * (PROJECT_VER in espidf/CMakeLists.txt) carry the same; a test keeps them
 * equal. */
#define BRIDGE_VERSION "5.0.0"
#define BRIDGE_NAME "bridge " BRIDGE_VERSION

/* The most one POST /write holds in memory: a bootloader, a table or a block of
 * an app.  plans.WHOLE_LIMIT on the computer is the same; a test keeps them,
 * SECTOR and the table's place equal (tests/espressif/test_helper_protocol.py). */
#define WRITE_LIMIT 0x10000
#define SECTOR 0x1000
/* The run's record of itself (tools/autoflash/run_record.py's SIZE, a test
 * keeping them equal): where it goes is the platform's (plat_record_at),
 * and /info says it. */
#define RUN_RECORD_SIZE (2 * SECTOR)

/* An upload silent for this many receive timeouts in a row (20 s each) is
 * given up: a computer gone without closing the connection - asleep, or off
 * the Wi-Fi - otherwise holds the one server task for good, and the bridge
 * answers nothing more until it is switched off and on. */
#define UPLOAD_QUIET_TIMEOUTS 3

/* The helper's answers, one meaning each, which the computer goes by
 * (helper_protocol.py; a test keeps both alike):
 *   200 done;
 *   400 a request badly formed, 409 one refused as unsafe, 416 a range
 *       outside the flash: nothing done, and the same again would be refused;
 *   408 the body stopped coming, 422 it came other than its SHA-256 (an
 *       upload: an image that does not verify): nothing written - an upload
 *       leaves the slot it went into part written, this helper the next
 *       start - and worth sending again;
 *   500 the flash failed or did not read back as written, 503 a restart that
 *       could not be begun, or Wi-Fi details given while others are tried:
 *       worth another go, every write being safe to do again;
 *   202 Wi-Fi details taken, tried once the answer has gone. */
#define STATUS_MALFORMED "400 Bad Request"
#define STATUS_UNSAFE "409 Conflict"
#define STATUS_OUTSIDE "416 Range Not Satisfiable"
#define STATUS_CUT_OFF "408 Request Timeout"
#define STATUS_SPOILT "422 Unprocessable Content"
#define STATUS_FAILED "500 Internal Server Error"
#define STATUS_UNAVAILABLE "503 Service Unavailable"
/* Wi-Fi details taken (POST /wifi), to be tried once this answer has gone. */
#define STATUS_TRYING "202 Accepted"

/* Wi-Fi details, each field NUL-padded, with no NUL needed where it is full:
 * a network's name is 1 to 32 bytes, its password none or 8 to 64. */
typedef struct {
    uint8_t ssid[32];
    uint8_t password[64];
} wifi_details_t;

/* /info's answer as it is put together, line by line: the core's lines and
 * the platform's (plat_info_chip, plat_info_slots). */
typedef struct {
    char *text;
    size_t used, room;
} info_t;

void core_info_add(info_t *info, const char *format, ...) __attribute__((format(printf, 2, 3)));

/* One buffer for streaming: /flash's reads, /info's answer, an upload's
 * blocks.  Never two at once: the server runs one handler at a time.  Kept
 * out of the server task's relatively small stack: a large automatic buffer
 * can reset the bridge on handler entry, before the recovery slot is
 * pinned. */
#define CORE_BUFFER_SIZE 4096
extern char core_buffer[CORE_BUFFER_SIZE];

/* The core's endpoints, for the platform's server to serve beside its own. */
extern const hp_route core_routes[];
extern const size_t core_route_count;

/* Start: the Wi-Fi details read (this helper's sector, or the stock
 * firmware's), Wi-Fi started, and the station watched from then on. */
void core_start(void);
/* The platform's server, as it opens each connection. */
void core_connection_opened(void);
/* The platform, as the station is given address `ip` (network byte order). */
void core_joined(uint32_t ip);

/* A refusal: `status`, and the reason as text, logged as a warning. */
int core_refuse(hp_req *req, const char *status, const char *format, ...) __attribute__((format(printf, 3, 4)));
/* Each sector of `data` not already there erased and written: the number
 * written, or -1. */
int core_put_sectors(uint32_t at, const uint8_t *data, uint32_t length);
/* Whether `length` bytes from `at` read back as `data`. */
bool core_reads_back(uint32_t at, const uint8_t *data, uint32_t length);
/* This helper's Wi-Fi sector cleared, as before any restart of its own. */
bool core_clear_wifi_sector(void);
/* A restart begun, once the answer has had time to go. */
bool core_restart_soon(void);

#endif
