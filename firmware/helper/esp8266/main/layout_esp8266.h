/*
 * The 1 MB flash of an ESP8266 Sonoff on its stock boot.bin, size map 2
 * (512 KB + 512 KB), as the helper's three links lay it out
 * (tools/espressif/esp8266_boot.py's layout_of(2) and tools/espressif's
 * stores, which a test holds this to: tests/repo/test_esp8266_helper.py).
 */
#ifndef LAYOUT_ESP8266_H
#define LAYOUT_ESP8266_H

#include "helper_platform.h"

#define FLASH_SIZE_8266 0x100000
/* The links: user1 and user2, where the stock updater writes; and the high
 * one, placed by the build as high as the helper fits below the tail
 * (build.sh, -DLINK_HIGH), above full Tasmota's end.  A user link's image is
 * at most LINK_MOST. */
#define LINK_USER1 0x1000
#define LINK_USER2 0x81000
#ifndef LINK_HIGH
#error "LINK_HIGH is the high link's address, which the build places"
#endif
#define LINK_MOST 0x50000
/* The helper's own region past every link: the run's record, then its Wi-Fi
 * sector.  Free on stock (past user2's 0x73000 limit, before stock's third
 * store), and Tasmota's only once it runs, by when the record is complete. */
#define RECORD_AT 0xF5000
#define WIFI_SECTOR_AT (RECORD_AT + RUN_RECORD_SIZE)
#define TAIL_END (WIFI_SECTOR_AT + SECTOR)
/* The SDK's parameters: two copies and the flag sector choosing one (its
 * first byte 0 the first, anything else the second); the boot parameter is
 * the first bytes of the live copy (the RTOS SDK's esp8266 port, esp8266_boot.py). */
#define PARAMS_A 0xFD000
#define PARAMS_B 0xFE000
#define PARAMS_FLAG 0xFF000
#define BOOT_HEADER 8
/* Sonoff 3.8.2's settings store, the first of its two copies, read for its
 * Wi-Fi while its app is whole (stock_esp8266.c, esp8266_stores.py). */
#define STOCK_SETTINGS_AT 0x78000
#define STOCK_SLOT_LIMIT 0x73000

/* An image's header: ea 04 (boot.bin's user bin, its IROM block then an e9
 * part) or e9 (eboot's). */
#define IMAGE_EA 0xEA
#define IMAGE_E9 0xE9
/* Where a loader in sector 0 enters: Arduino's eboot runs at the top of
 * IRAM (eboot.ld), Sonoff's boot.bin below it. */
#define EBOOT_ENTRY_FROM 0x4010F000

/* The link this helper runs from, set by the platform as it starts. */
extern uint32_t layout_running;

/* What the boot parameter `param` starts, as boot.bin reads it by the
 * version it keeps there: esp8266_boot.chosen's rule for version 7
 * (Sonoff's boot_v1.7), the SDK's for 3 to 6, and boot_v1.2's
 * slot nibble for 2 and 0x1f; 0 for any other version, not read. */
uint32_t layout_boot_start(const uint8_t param[BOOT_HEADER]);
/* `param` set to start `start` in enhanced mode, falling back to `back`, as
 * esp8266_boot.enhanced sets it; false, and `param` as it was, for a
 * version without enhanced mode or not known.  The version is kept. */
bool layout_boot_enhanced(uint8_t param[BOOT_HEADER], uint32_t start, uint32_t back);
/* `param` set to start user1 or user2 in normal mode, as Sonoff's updater
 * (the SDK's esp_set_v2boot_app1) sets it for its version; false, and
 * `param` as it was, for a version not known.  The version is kept. */
bool layout_boot_normal(uint8_t param[BOOT_HEADER], bool user2);

/* What sector 0 holds: boot.bin, eboot, or neither. */
typedef enum { LOADER_NONE, LOADER_BOOT_BIN, LOADER_EBOOT } loader_t;
loader_t layout_loader(void);
/* Whether `at` holds a whole ea image, and whether it is this helper. */
bool layout_whole_ea(uint32_t at, bool *helper);
/* The end of the e9 image at `at` (0: none whole before `limit`). */
uint32_t layout_e9_end(uint32_t at, uint32_t limit);
/* As the platform starts: the stock slot selected again, in stock's own
 * normal mode, where the parameters name this link and the other user slot
 * holds a whole Sonoff image, so a power cut before any write brings Sonoff
 * back; started by eboot, its Wi-Fi sector found past its own image
 * (plat_wifi_sector). */
void layout_startup(void);
/* plat_start_into's check (helper_platform.h). */
bool layout_start_into(uint32_t at, bool new_table, char *why, size_t room);
/* plat_stock_wifi: Sonoff 3.8.2's settings, read with the key in its app,
 * where this link's build reads them (HELPER_STOCK). */
bool layout_stock_wifi(wifi_details_t *details);
bool stock_wifi_from(uint32_t settings_at, uint32_t app_at, uint32_t app_length, wifi_details_t *details);

/* PSK alone with protected management frames required (MFPR): neither this
 * helper (its pmf_cfg zero) nor an ESP8266 final joins it.  To be replaced,
 * at the rebase onto FW Helper's tip, by the core's own kind for it
 * (wpa2-pmf); until then unknown, which the core's least_security skips. */
#define LAYOUT_SECURITY_WPA2_PMF SECURITY_UNKNOWN

/* What a network's beacon or probe response says it asks of a station: its
 * information elements, from the RSN element (key managements, management
 * frame protection) and the privacy bit of its capabilities.  `cut` where
 * the elements heard stop short of the frame's end (the SDK passes 112
 * bytes of a frame at most): with no RSN element among them, unknown, or
 * open where the privacy bit is clear and an element the standard puts after
 * the RSN element's place (HT capabilities, say) was heard whole. */
wifi_security_t layout_security(const uint8_t *elements, size_t length, uint16_t capabilities, bool cut);

/* A kind of network's name in the log, by a switch over the kinds, never by
 * indexing with the kind's number: a kind the core adds is "unknown" here
 * until the layer names it. */
const char *layout_security_name(wifi_security_t security);

/* A management frame's header, then a beacon's (or probe response's)
 * timestamp, interval and capabilities, then its elements. */
#define MGMT_HEADER 24
#define BEACON_FIXED 12
/* The most of a management frame the SDK passes a promiscuous callback
 * (wifi_promiscuous_pkt_t's payload: min(112, its length)). */
#define PROMISCUOUS_MOST 112
/* Of a frame heard in promiscuous mode, its rx_ctrl's length `reported`
 * (legacy_length, or HT_length for 11n), which counts the frame's four-byte
 * FCS: how many of the bytes the SDK passed are the frame's, and `cut`
 * whether the frame runs on past them. */
size_t layout_heard_length(size_t reported, bool *cut);
/* What a beacon or probe response heard so says (`frame` the bytes the SDK
 * passed): unknown where they are too few to hold its fixed fields. */
wifi_security_t layout_heard_security(const uint8_t *frame, size_t reported);

#endif
