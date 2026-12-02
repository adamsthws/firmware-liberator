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

#define SECTOR 0x1000

/* What a platform may set otherwise for its chip, by a define in its build
 * (platformio.ini's build_flags, a CMake compile definition): each is
 * ESP-IDF's and LibreTiny's as they are built, which set none of them.
 *
 * The most one POST /write holds in memory: a bootloader, a table or a block
 * of an app, at least a sector and whole sectors.  /info says it ("write
 * limit"), and the computer writes no more at once (helper_protocol.py's
 * write_limit), at most plans.WHOLE_LIMIT, which a test holds this to
 * (tests/autoflash/test_helper_protocol.py). */
#ifndef WRITE_LIMIT
#define WRITE_LIMIT 0x10000
#endif
#if WRITE_LIMIT < SECTOR || WRITE_LIMIT % SECTOR != 0
#error "WRITE_LIMIT is whole sectors, at least one"
#endif
/* The stacks of the core's tasks: its server's (helper_http_sockets.c, as
 * httpd's on ESP-IDF), the station's watch, and a restart of its own. */
#ifndef SERVER_STACK
#define SERVER_STACK 8192
#endif
#ifndef WATCH_STACK
#define WATCH_STACK 3072
#endif
#ifndef RESTART_STACK
#define RESTART_STACK 2048
#endif
/* The SHA-256 every write and read is checked by: mbedTLS's, which ESP-IDF
 * and LibreTiny build in anyway, or, set to 1, the core's own small one
 * (helper_own_sha256.c) for a platform without it. */
#ifndef HELPER_OWN_SHA256
#define HELPER_OWN_SHA256 0
#endif
/* What a platform short of room may leave out, each 1 unless it sets it to
 * 0: POST /restart?again=1 and ?into= (restart_handler), and the page at /
 * with its Wi-Fi form (root_handler), without which this computer knows the
 * helper by /status alone. */
#ifndef HELPER_RESTART_AGAIN
#define HELPER_RESTART_AGAIN 1
#endif
#ifndef HELPER_PAGE
#define HELPER_PAGE 1
#endif
/* Whether this helper's own Wi-Fi joins a network that offers WPA3 alone:
 * ESP-IDF's and LibreTiny's do, their supplicants built with SAE.  A
 * platform whose does not sets it to 0, and a try of details given that does
 * not join such a network says so (GIVEN_WPA3_ONLY), as the station's own
 * reason would not.  Which firmware a device goes to joins one is the
 * computer's to judge (tools/autoflash/wifi_security.py), from the security
 * /status says. */
#ifndef HELPER_JOINS_WPA3
#define HELPER_JOINS_WPA3 1
#endif
/* Whether this helper's own Wi-Fi joins a network that requires protected
 * management frames (PMF, 802.11w): ESP-IDF's and LibreTiny's do, their
 * supplicants offering them on every join.  A platform whose does not sets it
 * to 0, as HELPER_JOINS_WPA3, and a try of such a network then says so
 * (GIVEN_PMF_REQUIRED).  Where either is 0, the core scans a network before
 * it tries it, and one it cannot join is said at once, not tried
 * (helper_core.c's cannot_join). */
#ifndef HELPER_JOINS_PMF
#define HELPER_JOINS_PMF 1
#endif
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

/* `details` filled as every family's helper leaves them: the name
 * (`ssid_length` bytes, 1 to 32) and the password (0 to 64) each NUL-padded
 * to its field, with no NUL where it fills it.  False, and `details`
 * untouched, where either does not fit.  Each family's stock Wi-Fi
 * (plat_stock_wifi), from wherever its firmware keeps it, fills them so. */
bool core_wifi_details(wifi_details_t *details, const void *ssid, size_t ssid_length, const void *password,
                       size_t password_length);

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
/* plat_start_into for a platform whose helper has one link, the one it runs
 * from (ESP-IDF's, LibreTiny's): `at` its own image's start, on the table it
 * started on; else false, the reason in `why`. */
bool core_one_link_start_into(uint32_t at, bool new_table, char *why, size_t room);

#endif
