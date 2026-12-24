/*
 * The flash of an ESP8266 Sonoff on its stock boot.bin, as the helper's three
 * links lay it out: two app slots of 512 KB in its first megabyte, whatever
 * its size, and the SDK's parameters in its last sectors, which its size map
 * places (tools/espressif/esp8266_boot.py's SIZE_MAPS and tools/espressif's
 * stores, which a test holds this to: tests/repo/test_esp8266_helper.py).
 */
#ifndef LAYOUT_ESP8266_H
#define LAYOUT_ESP8266_H

#include "helper_http.h"
#include "helper_platform.h"

/* The flash's layout: its size map, as boot.bin's header in sector 0 names it
 * or the computer told it (MAP_NOT_TOLD before); the flash's size, which bounds
 * every read and write, and where the SDK's parameters begin, both 0 while the
 * map is not told, or is one this build does not serve on this flash chip. */
typedef struct {
    uint8_t map;
    uint32_t size, params;
} flash_layout_t;
#define MAP_NOT_TOLD 0xFF
extern flash_layout_t layout_flash;
/* As the platform starts, before all else reads the flash: the layout read
 * from the header, where boot.bin's is there, for the flash chip whose JEDEC
 * id is `flash_id`.  Under eboot sector 0 no longer names Sonoff's map, nor
 * does anything in the flash: it is not told until POST /layout tells it. */
void layout_find(uint32_t flash_id);
/* POST /layout?map=N: the size map told, by the computer, which knows the
 * device's kind.  Kept in memory alone. */
int layout_handler(hp_req *req);
/* /info's lines on the flash's size, its chip's and its layout. */
void layout_info(info_t *info);
/* The platform's: the SDK's own bound on a read, an erase or a write, the size
 * it was built for, made `size`. */
void layout_bound(uint32_t size);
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
#define PARAMS_A (layout_flash.params)
#define PARAMS_B (layout_flash.params + SECTOR)
#define PARAMS_FLAG (layout_flash.params + 2 * SECTOR)
#define BOOT_HEADER 8
/* Sonoff's settings, the first of their two copies, a store or, up to 3.0.1,
 * the earlier record, read for its Wi-Fi while its app is whole
 * (stock_esp8266.c, esp8266_stores.py, esp8266_record.py). */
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
/* plat_stock_wifi: Sonoff's settings, its stores read with the key in its
 * app, else its earlier record, where this link's build reads them
 * (HELPER_STOCK). */
bool layout_stock_wifi(wifi_details_t *details);
bool stock_wifi_from(uint32_t settings_at, uint32_t app_at, uint32_t app_length, wifi_details_t *details);
bool stock_record_wifi_from(uint32_t settings_at, wifi_details_t *details);

/* What a network's beacon or probe response says it asks of a station: its
 * information elements, from the RSN element (read by the core's
 * core_rsn_security), WPA's vendor element and the privacy bit of its
 * capabilities.  `cut` where
 * the elements heard stop short of the frame's end (the SDK passes 112
 * bytes of a frame at most): with no RSN element among them, unknown, or
 * open where the privacy bit is clear and an element the standard puts after
 * the RSN element's place (HT capabilities, say) was heard whole. */
wifi_security_t layout_security(const uint8_t *elements, size_t length, uint16_t capabilities, bool cut);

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
