/*
 * The helper on LibreTiny, for a BK7238 device on the Beken SDK's 4 MB table
 * (the S61's): what LibreTiny gives the core (../../core/helper_platform.h) -
 * the flash, the stock firmware's Wi-Fi, the radio, the core's own HTTP
 * server (helper_http_sockets.c), restarts, the watchdog and the log.  The
 * layout's rules are layout_libretiny.c's, apart so the host tests try them.
 *
 * Where it differs from ESP-IDF's (espidf/main/platform_espidf.c), and why:
 * - **No POST /update and no GET /efuse** (404).  The bootloader installs
 *   from the download slot, which POST /write reaches like any other bytes,
 *   so an upload of its own would only be a second way to it; and the chip
 *   has no eFuse the route needs: the MAC is in the backup's factory record.
 * - **The link is polled each second**, never left to events alone:
 *   LibreTiny drops the SDK's deauthentication events, so a station
 *   deauthenticated would otherwise still seem joined.  The SDK's own
 *   station status says whether it has an address, and its stage whether a
 *   try's password was refused, which no event says (watch_link).
 * - **Who is on its own network is counted from events**: LibreTiny's
 *   softAPgetStationNum() always answers 0 on Beken.
 * - **The watchdog is turned on** (WATCHDOG_MS): LibreTiny leaves it off.
 * - **BLE is never started**: on this SDK (BDK 3.0.78) under LibreTiny
 *   1.13.0 a build that starts it erases flash sector 0, the bootloader
 *   (esphome/esphome#18646), and nothing below this helper would stop it.
 */

#include <Arduino.h>
#include <WiFi.h>

#include <algorithm>
#include <cctype>
#include <string>

#include "ef40.h"

extern "C" {
#include <common.h> /* the SDK's types, which rw_msg_pub.h takes as given */
#include <rw_msg_pub.h>
#include <semphr.h>

int bk_rand(void); /* BkDriverRng.c's, as its BkDriverRng.h declares it: docs/beken-research.md */

#include "helper_core.h"
#include "helper_http_sockets.h"
#include "helper_log.h"
#include "helper_platform.h"
#include "layout_libretiny.h"
}

// platformio.ini's board_flash, as LibreTiny builds it, is the layout the rules
// keep to; and a partition reaches the flash's end, so every address reads
// (LibreTiny's flash calls go no further than its last partition).
static_assert(FLASH_APP_OFFSET == APP_AT && FLASH_APP_OFFSET + FLASH_APP_LENGTH == APP_END, "the app partition");
static_assert(FLASH_DOWNLOAD_OFFSET == DOWNLOAD_AT && FLASH_DOWNLOAD_OFFSET + FLASH_DOWNLOAD_LENGTH == DOWNLOAD_END,
              "the download slot");
static_assert(FLASH_LENGTH == 0x400000, "a partition to the 4 MB flash's end");

/* A hang a restart: the helper again, trying its networks. */
#define WATCHDOG_MS 30000
/* The helper's tasks, below lwIP's (THD_LWIP_PRIORITY, 4), as the main task. */
#define TASK_PRIORITY 3
#define HTTP_PORT 80

/* ---- the flash ---- */

bool plat_flash_size(uint32_t *size)
{
    *size = FLASH_LENGTH;
    return lt_flash_get_size() == FLASH_LENGTH;
}

bool plat_flash_read(uint32_t at, void *data, uint32_t length)
{
    return lt_flash_read(at, (uint8_t *)data, length) == length;
}

bool plat_flash_erase(uint32_t at, uint32_t length)
{
    return lt_flash_erase(at, length);
}

/* LibreTiny says it wrote all it was given whatever happened: the core reads
 * every write back, which is the check. */
bool plat_flash_write(uint32_t at, const void *data, uint32_t length)
{
    return lt_flash_write(at, (const uint8_t *)data, length) == length;
}

/* ---- the stock firmware's Wi-Fi ---- */

/* From the stock EasyFlash store, read-only, as the device's ESPHome reads it
 * (devices/shared-esphome/ef40.h): no password saved is an open network.
 * Filled as every family's helper fills them (core_wifi_details). */
bool plat_stock_wifi(wifi_details_t *details)
{
    std::string ssid, password;
    bool found = autoflash::ef40_read("wifi-ssid", ssid);
    if (found) {
        autoflash::ef40_read("wifi-pass", password);
        found = core_wifi_details(details, ssid.data(), ssid.size(), password.data(), password.size());
    }
    std::fill(password.begin(), password.end(), '\0');
    return found;
}

/* ---- what it says of itself ---- */

const char *plat_page_form(void)
{
    return "<h2>Firmware</h2><p>The conversion tool writes the firmware this device goes to into its download "
           "slot; there is nothing to upload here.</p>";
}

/* The chip and its flash, and the memory left, for /info.  Read-only, and no
 * Wi-Fi details, MAC or other identity in it. */
void plat_info_chip(info_t *info)
{
    char chip[16];
    snprintf(chip, sizeof(chip), "%s", lt_cpu_get_model_name());
    for (char *c = chip; *c; c++) {
        *c = (char)tolower((unsigned char)*c);
    }
    core_info_add(info, "chip: %s\n", chip);
    const lt_flash_id_t id = lt_flash_get_id();
    core_info_add(info, "flash id: %02x%02x%02x\n", id.manufacturer_id, id.chip_id, id.chip_size_id);
    core_info_add(info, "flash size: %lu\n", (unsigned long)FLASH_LENGTH); /* as GET /flash reads it */
    core_info_add(info, "flash chip size: %lu\n", (unsigned long)lt_flash_get_size());
    core_info_add(info, "psram: none, this chip cannot have it\n");
    core_info_add(info, "bootloader: 0x0\n");
    core_info_add(info, "free heap: %lu\nleast free heap: %lu\n", (unsigned long)lt_heap_get_free(),
                  (unsigned long)lt_heap_get_min_free());
}

/* ---- Wi-Fi ---- */

static char s_name[33];
static volatile bool s_trying, s_own;
static volatile uint32_t s_ip; /* network byte order; 0 until it has one */
static volatile uint8_t s_reason;
/* Whether the station's try reached the key handshake and got no further: a
 * password refused (watch_link). */
static volatile bool s_in_handshake;
static volatile int s_own_joined;

void plat_mac(uint8_t mac[6])
{
    lt_get_device_mac(mac);
}

static void on_event(EventId event, EventInfo info)
{
    switch (event) {
    case ARDUINO_EVENT_WIFI_STA_DISCONNECTED:
        /* A leave of its own, Wi-Fi stopped to change networks, says nothing
         * of the try after it, as on ESP-IDF. */
        if (info.wifi_sta_disconnected.reason != WIFI_REASON_ASSOC_LEAVE) {
            s_reason = info.wifi_sta_disconnected.reason;
        }
        break;
    case ARDUINO_EVENT_WIFI_AP_STACONNECTED:
        s_own_joined = s_own_joined + 1;
        break;
    case ARDUINO_EVENT_WIFI_AP_STADISCONNECTED:
        s_own_joined = s_own_joined > 0 ? s_own_joined - 1 : 0;
        break;
    default:
        break;
    }
}

/* The station's address, once a second, from the SDK's own status; and how
 * far its try went.  A password refused ends here as the station's own
 * supplicant leaving the key handshake, which the SDK reports to no event
 * (seen in the emulator, its access point refusing the key), so a try that
 * reached the handshake and never got past it is taken as refused. */
static void watch_link(void *unused)
{
    (void)unused;
    for (;;) {
        delay(1000);
        uint32_t ip = 0;
        if (s_trying && mhdr_get_station_status() == RW_EVT_STA_GOT_IP) {
            ip = (uint32_t)WiFi.localIP();
        }
        const rw_stage_type stage = mhdr_get_station_stage();
        if (s_trying && stage == RW_STG_STA_KEY_HANDSHARK) {
            s_in_handshake = true;
        } else if (stage == RW_STG_STA_GET_IP || stage == RW_STG_STA_COMPLETE) {
            s_in_handshake = false;
        }
        if (ip != 0 && s_ip == 0) {
            core_joined(ip);
        }
        s_ip = ip;
    }
}

void plat_wifi_init(const char *name)
{
    snprintf(s_name, sizeof(s_name), "%s", name); /* kept: LibreTiny 1.13.0 keeps a hostname by pointer */
    WiFi.onEvent(on_event);
    plat_task("link", 2048, watch_link);
}

void plat_wifi_home(const wifi_details_t *home)
{
    static char ssid[33], password[65];
    memset(ssid, 0, sizeof(ssid));
    memset(password, 0, sizeof(password));
    memcpy(ssid, home->ssid, sizeof(home->ssid));
    memcpy(password, home->password, sizeof(home->password));
    s_trying = true;
    s_own = false;
    s_ip = 0;
    s_reason = 0;
    s_in_handshake = false;
    s_own_joined = 0;
    WiFi.mode(WIFI_MODE_NULL);
    WiFi.mode(WIFI_MODE_STA);
    WiFi.setHostname(s_name);
    WiFi.setSleep(false); /* the radio kept awake, as on ESP-IDF */
    /* No channel and no BSSID: the SDK's supplicant scans every channel and
     * joins the strongest of the network's access points
     * (wpa_scan_result_compar), as ESP-IDF's layer asks of its own. */
    WiFi.begin(ssid, password[0] != 0 ? password : NULL);
    memset(password, 0, sizeof(password));
}

/* Its own open network, as ESP-IDF's: channel 1, two at most, at 192.168.4.1. */
void plat_wifi_own(void)
{
    s_trying = false;
    s_ip = 0;
    s_own_joined = 0;
    WiFi.mode(WIFI_MODE_NULL);
    WiFi.mode(WIFI_MODE_AP);
    WiFi.softAPConfig(IPAddress(192, 168, 4, 1), IPAddress(192, 168, 4, 1), IPAddress(255, 255, 255, 0));
    WiFi.softAP(s_name, NULL, 1, false, 2);
    s_own = true;
}

void plat_wifi_start(const wifi_details_t *home)
{
    if (home != NULL) {
        plat_wifi_home(home);
    } else {
        plat_wifi_own();
    }
}

uint32_t plat_wifi_ip(void)
{
    return s_ip;
}

bool plat_wifi_trying(void)
{
    return s_trying;
}

uint8_t plat_wifi_reason(void)
{
    return s_reason != 0 ? s_reason : s_in_handshake ? WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT : 0;
}

join_failure_t plat_wifi_failure(uint8_t reason)
{
    if (reason == WIFI_REASON_NO_AP_FOUND) {
        return JOIN_NOT_FOUND;
    }
    if (reason == WIFI_REASON_AUTH_FAIL || reason == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT ||
        reason == WIFI_REASON_HANDSHAKE_TIMEOUT || reason == WIFI_REASON_AUTH_EXPIRE ||
        reason == WIFI_REASON_MIC_FAILURE) {
        return JOIN_REFUSED;
    }
    return JOIN_FAILED;
}

bool plat_wifi_own_joined(void)
{
    return s_own && s_own_joined > 0;
}

/* LibreTiny's auth modes (the SDK's security types, as LibreTiny maps them:
 * a WPA3 one alone or with WPA2 - its beken-72xx securityTypeToAuthMode has
 * no other, no WPA3 of the longer hash as ESP-IDF's EXT_PSK) as the core says
 * them; enterprise and WAPI unknown, as no firmware the computer installs is
 * given those. */
static wifi_security_t security_of(WiFiAuthMode mode)
{
    switch (mode) {
    case WIFI_AUTH_OPEN: return SECURITY_OPEN;
    case WIFI_AUTH_WEP: return SECURITY_WEP;
    case WIFI_AUTH_WPA:
    case WIFI_AUTH_WPA_PSK: return SECURITY_WPA;
    case WIFI_AUTH_WPA2:
    case WIFI_AUTH_WPA2_PSK:
    case WIFI_AUTH_WPA_WPA2_PSK: return SECURITY_WPA2;
    case WIFI_AUTH_WPA2_WPA3_PSK: return SECURITY_WPA2_WPA3;
    case WIFI_AUTH_WPA3_PSK: return SECURITY_WPA3;
    default: return SECURITY_UNKNOWN;
    }
}

/* A blocking scan (WiFi.scanNetworks), those of the name kept.  Not joined,
 * the station's try is stopped first, as on ESP-IDF; joined, the link stays
 * up. */
int plat_wifi_scan(const wifi_details_t *network, wifi_security_t *found, int most)
{
    if (s_ip == 0) {
        s_trying = false;
        WiFi.disconnect();
    }
    char ssid[sizeof(network->ssid) + 1] = {0};
    memcpy(ssid, network->ssid, sizeof(network->ssid));
    int kept = 0;
    const int16_t count = WiFi.scanNetworks(false);
    for (int16_t i = 0; i < count && kept < most; i++) {
        if (WiFi.SSID(i) == ssid) {
            found[kept++] = security_of(WiFi.encryptionType(i));
        }
    }
    WiFi.scanDelete();
    return kept;
}

/* ---- the system ---- */

/* One link, where it runs in place, as the core's (core_one_link_start_into). */
bool plat_start_into(uint32_t at, bool new_table, char *why, size_t room)
{
    return core_one_link_start_into(at, new_table, why, room);
}

int64_t plat_uptime_us(void)
{
    return (int64_t)millis() * 1000;
}

/* The SDK's, from the chip's true random number generator, 31 bits a call
 * (RAND_MAX's; docs/beken-research.md, "The helper on LibreTiny"): the top
 * one is taken from another call. */
uint32_t plat_random(void)
{
    return (uint32_t)bk_rand() ^ ((uint32_t)bk_rand() << 1);
}

void plat_sleep_ms(uint32_t ms)
{
    delay(ms);
}

void plat_yield(void)
{
    lt_wdt_feed();
    delay(1);
}

/* A mutex: the SDK's critical sections open and close in one function. */
static SemaphoreHandle_t s_lock;

void plat_lock(void)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
}

void plat_unlock(void)
{
    xSemaphoreGive(s_lock);
}

bool plat_task(const char *name, uint32_t stack, void (*run)(void *unused))
{
    return xTaskCreate(run, name, stack / sizeof(StackType_t), NULL, TASK_PRIORITY, NULL) == pdPASS;
}

void plat_restart(void)
{
    lt_reboot();
}

/* ---- start ---- */

void setup(void)
{
    lt_wdt_enable(WATCHDOG_MS);
    /* What started the chip, so a restart nobody asked for says what it was. */
    const lt_reboot_reason_t reason = lt_get_reboot_reason();
    log_info("started by %s (reset reason %d)", lt_get_reboot_reason_name(reason), (int)reason);
    s_lock = xSemaphoreCreateMutex();
    log_info("own image: 0x%x to 0x%x", APP_AT, APP_END);
    core_start();
    if (!hs_start(core_routes, core_route_count, HTTP_PORT)) {
        log_error("no HTTP server: the helper answers nothing");
    }
}

void loop(void)
{
    lt_wdt_feed();
    delay(1000);
}
