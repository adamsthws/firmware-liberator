/*
 * The helper on ESP8266_RTOS_SDK v3.4, for an ESP8266 Sonoff on its stock
 * boot.bin: what the SDK gives the core (../../core/helper_platform.h) - the
 * flash, the radio, the core's own HTTP server (helper_http_sockets.c),
 * restarts and the log.  The layout's rules are layout_esp8266.c's and the
 * stock settings' stock_esp8266.c's, apart so the host tests try them.
 *
 * Where it differs from the other families', and why:
 * - **No POST /update and no GET /efuse** (404), as on Beken: every write is
 *   a POST /write, and the chip has no eFuse the route needs (its MAC is in
 *   its OTP, never written; the identity is in the backup's stores).
 * - **A network's security is read from its beacons**, never the SDK's
 *   auth mode: its supplicant is built without SAE, so it may not tell a
 *   WPA3 network apart.  A scan finds each access point of the name, and its
 *   beacon's RSN element is read on its channel (layout_security); the
 *   core judges the network from them all.
 * - **Its own network is open**, as on every family, and the supplicant
 *   is built without hostapd, which only a protected access point uses.
 */

#include <string.h>

#include "esp_event.h"
#include "esp_spi_flash.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "esp8266/rom_functions.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "tcpip_adapter.h"

#include "helper_core.h"
#include "helper_http_sockets.h"
#include "helper_log.h"
#include "helper_platform.h"
#include "layout_esp8266.h"

#define HTTP_PORT 80
/* The helper's tasks, below lwIP's and the Wi-Fi's. */
#define TASK_PRIORITY 3
/* How long a channel is listened on for an access point's beacon: more than
 * one beacon interval (102.4 ms) and a little. */
#define BEACON_WAIT_MS 250
/* The access points a scan for one name keeps: a home network has a few. */
#define SCAN_MOST 6
/* How long a survey answers a scan before joining in its stead: the core asks
 * as soon as plat_wifi_home has surveyed (helper_core.c's cannot_join), and a
 * survey of its own would stop the try and take seconds more. */
#define SURVEY_FRESH_MS 5000

/* ---- the flash ---- */

/* The SDK keeps the chip's size as it was built for (CONFIG_SPI_FLASH_SIZE,
 * 1 MB), and refuses an erase or a write past it, as the ROM's SPI_read_data
 * does a read. */
void layout_bound(uint32_t size)
{
    g_rom_flashchip.chip_size = size;
}

bool plat_flash_read(uint32_t at, void *data, uint32_t length)
{
    return spi_flash_read(at, data, length) == ESP_OK;
}

bool plat_flash_erase(uint32_t at, uint32_t length)
{
    return spi_flash_erase_range(at, length) == ESP_OK;
}

bool plat_flash_write(uint32_t at, const void *data, uint32_t length)
{
    return spi_flash_write(at, data, length) == ESP_OK;
}

bool plat_stock_wifi(wifi_details_t *details)
{
    return layout_stock_wifi(details);
}

bool plat_start_into(uint32_t at, bool new_table, char *why, size_t room)
{
    return layout_start_into(at, new_table, why, room);
}

/* ---- what it says of itself ---- */

const char *plat_page_form(void)
{
    return "<h2>Firmware</h2><p>The conversion tool writes the firmware this device goes to; there is nothing to "
           "upload here.</p>";
}

/* The SDK's own (its spi_flash component), which no public header declares: the flash
 * chip's JEDEC id, as NONOS's spi_flash_get_id answers it (capacity, type,
 * maker). */
extern uint32_t spi_flash_get_id(void);

void plat_info_chip(info_t *info)
{
    const loader_t loader = layout_loader();
    core_info_add(info, "chip: esp8266\n");
    /* What Sonoff's chip seal at 0xF8000 binds its flash to: the chip id
     * (system_get_chip_id, the OTP MAC's last three bytes) XOR the flash id
     * (docs/espressif-research.md, "The chip seal"), which the way back holds
     * a backup to before writing it (tools/espressif/esp8266_seal.py). */
    uint8_t mac[6];
    plat_mac(mac);
    core_info_add(info, "chip id: 0x%06lx\n", (unsigned long)((uint32_t)mac[3] << 16 | mac[4] << 8 | mac[5]));
    core_info_add(info, "flash id: 0x%06lx\n", (unsigned long)(spi_flash_get_id() & 0xFFFFFF));
    layout_info(info);
    core_info_add(info, "psram: none, this chip cannot have it\n");
    core_info_add(info, "bootloader: 0x0 %s\n", loader == LOADER_BOOT_BIN ? "boot.bin" : loader == LOADER_EBOOT ? "eboot"
                                                                                                             : "none");
    core_info_add(info, "free heap: %lu\nleast free heap: %lu\n", (unsigned long)esp_get_free_heap_size(),
                  (unsigned long)esp_get_minimum_free_heap_size());
}

/* ---- Wi-Fi ---- */

static char s_name[33];
static volatile bool s_trying, s_own;
static volatile uint32_t s_ip; /* network byte order; 0 until it has one */
static volatile uint8_t s_reason;
static volatile int s_own_joined;
static wifi_config_t s_config;

/* From the OTP, as ESP-IDF's: the core asks before Wi-Fi is set up, when
 * esp_wifi_get_mac has none to give. */
void plat_mac(uint8_t mac[6])
{
    ESP_ERROR_CHECK(esp_read_mac(mac, ESP_MAC_WIFI_STA));
}

static void on_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START && s_trying) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        /* A leave of its own, Wi-Fi stopped to change networks, says nothing
         * of the try after it, as on ESP-IDF. */
        const uint8_t reason = ((wifi_event_sta_disconnected_t *)data)->reason;
        s_ip = 0;
        if (reason != WIFI_REASON_ASSOC_LEAVE) {
            s_reason = reason;
        }
        if (s_trying) {
            esp_wifi_connect();
        }
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_AP_STACONNECTED) {
        s_own_joined = s_own_joined + 1;
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_AP_STADISCONNECTED) {
        s_own_joined = s_own_joined > 0 ? s_own_joined - 1 : 0;
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        s_ip = ((ip_event_got_ip_t *)data)->ip_info.ip.addr;
        core_joined(s_ip);
    }
}

void plat_wifi_init(const char *name)
{
    snprintf(s_name, sizeof(s_name), "%s", name);
    tcpip_adapter_init();
    esp_event_loop_create_default();
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_event, NULL));
}

/* ---- a network's security, from its beacons ---- */

/* What the promiscuous callback looks for, and what it heard. */
static uint8_t s_wanted_ssid[32], s_wanted_bssid[6];
static size_t s_wanted_length;
static volatile wifi_security_t s_heard;

#define FRAME_BEACON 0x80
#define FRAME_PROBE_RESPONSE 0x50

static void on_frame(void *buffer, wifi_promiscuous_pkt_type_t type)
{
    if (type != WIFI_PKT_MGMT) {
        return;
    }
    const wifi_promiscuous_pkt_t *packet = buffer;
    const uint8_t *frame = packet->payload;
    const size_t reported = packet->rx_ctrl.sig_mode ? packet->rx_ctrl.HT_length : packet->rx_ctrl.legacy_length;
    bool cut;
    const size_t length = layout_heard_length(reported, &cut);
    if (length < MGMT_HEADER + BEACON_FIXED + 2 || (frame[0] != FRAME_BEACON && frame[0] != FRAME_PROBE_RESPONSE) ||
        memcmp(frame + 16, s_wanted_bssid, 6) != 0) {
        return;
    }
    const uint8_t *elements = frame + MGMT_HEADER + BEACON_FIXED;
    const size_t elements_length = length - MGMT_HEADER - BEACON_FIXED;
    if (elements[0] != 0 || elements[1] != s_wanted_length || 2 + s_wanted_length > elements_length ||
        memcmp(elements + 2, s_wanted_ssid, s_wanted_length) != 0) {
        return;
    }
    s_heard = layout_heard_security(frame, reported);
}

/* What each access point of the network last surveyed asks, by its BSSID:
 * read before the station joins, as listening once it has joined would take
 * it off its link. */
static struct {
    uint8_t bssid[6];
    wifi_security_t security;
} s_surveyed[SCAN_MOST];
static int s_surveyed_count;
/* The name surveyed, and when the survey ended (plat_uptime_us). */
static uint8_t s_surveyed_ssid[32];
static int64_t s_surveyed_at;

/* A blocking scan for the name, into `scanned`; how many it found. */
static uint16_t scan_for(const wifi_details_t *network, wifi_ap_record_t *scanned)
{
    uint8_t ssid[sizeof(network->ssid) + 1] = {0};
    memcpy(ssid, network->ssid, sizeof(network->ssid));
    wifi_scan_config_t scan = {.ssid = ssid, .show_hidden = true};
    uint16_t count = SCAN_MOST;
    if (esp_wifi_scan_start(&scan, true) != ESP_OK || esp_wifi_scan_get_ap_records(&count, scanned) != ESP_OK) {
        return 0;
    }
    s_wanted_length = strnlen((const char *)ssid, sizeof(network->ssid));
    memcpy(s_wanted_ssid, ssid, s_wanted_length);
    return count;
}

/* The station on no network: a scan for the name, then each access point
 * found listened to on its channel until its beacon says what it asks. */
static void survey(const wifi_details_t *network)
{
    static wifi_ap_record_t scanned[SCAN_MOST];
    const uint16_t count = scan_for(network, scanned);
    esp_wifi_set_promiscuous_rx_cb(on_frame);
    s_surveyed_count = 0;
    for (uint16_t i = 0; i < count; i++) {
        memcpy(s_wanted_bssid, scanned[i].bssid, 6);
        s_heard = SECURITY_UNKNOWN;
        esp_wifi_set_promiscuous(true);
        esp_wifi_set_channel(scanned[i].primary, WIFI_SECOND_CHAN_NONE);
        vTaskDelay(pdMS_TO_TICKS(BEACON_WAIT_MS));
        esp_wifi_set_promiscuous(false);
        memcpy(s_surveyed[s_surveyed_count].bssid, scanned[i].bssid, 6);
        s_surveyed[s_surveyed_count++].security = s_heard;
        const char *text = core_security_text(s_heard);
        log_info("an access point of the network asks %s", text != NULL ? text : "what it cannot tell");
    }
    esp_wifi_set_promiscuous_rx_cb(NULL);
    memcpy(s_surveyed_ssid, network->ssid, sizeof(s_surveyed_ssid));
    s_surveyed_at = esp_timer_get_time();
}

/* Whether the station is trying to join `network` and surveyed it as it began
 * to (plat_wifi_home), within SURVEY_FRESH_MS. */
static bool surveyed_lately(const wifi_details_t *network)
{
    return s_trying && s_surveyed_at != 0 && esp_timer_get_time() - s_surveyed_at < SURVEY_FRESH_MS * 1000LL &&
           memcmp(s_surveyed_ssid, network->ssid, sizeof(s_surveyed_ssid)) == 0;
}

/* Not joined, from the survey made as the station began to try the network,
 * where that was moments ago, the try going on; else the try stopped and the
 * network surveyed afresh.  Joined, it stays joined: a scan says which access
 * points of the name are there, each what its beacon said when it was last
 * surveyed, before the station joined (one not heard then, unknown). */
int plat_wifi_scan(const wifi_details_t *network, wifi_security_t *found, int most)
{
    int kept = 0;
    if (s_ip == 0) {
        if (!surveyed_lately(network)) {
            s_trying = false;
            esp_wifi_disconnect();
            survey(network);
        }
        for (int i = 0; i < s_surveyed_count && kept < most; i++) {
            found[kept++] = s_surveyed[i].security;
        }
        return kept;
    }
    static wifi_ap_record_t scanned[SCAN_MOST];
    const uint16_t count = scan_for(network, scanned);
    for (uint16_t i = 0; i < count && kept < most; i++) {
        found[kept] = SECURITY_UNKNOWN;
        for (int j = 0; j < s_surveyed_count; j++) {
            if (memcmp(s_surveyed[j].bssid, scanned[i].bssid, 6) == 0) {
                found[kept] = s_surveyed[j].security;
            }
        }
        kept++;
    }
    return kept;
}

/* ---- the networks ---- */

void plat_wifi_home(const wifi_details_t *home)
{
    esp_wifi_stop();
    s_trying = false;
    s_own = false;
    s_ip = 0;
    s_reason = 0;
    s_own_joined = 0;
    esp_wifi_set_mode(WIFI_MODE_STA);
    esp_wifi_start();
    survey(home); /* what it asks, read before joining it */
    esp_wifi_stop();
    memset(&s_config, 0, sizeof(s_config));
    memcpy(s_config.sta.ssid, home->ssid, sizeof(home->ssid));
    memcpy(s_config.sta.password, home->password, sizeof(home->password));
    /* Every channel scanned and the strongest of the network's access points
     * joined, as on ESP-IDF (station_for): the SDK's default fast scan joins
     * the first it hears, which in a home with several can be a far one. */
    s_config.sta.scan_method = WIFI_ALL_CHANNEL_SCAN;
    s_config.sta.sort_method = WIFI_CONNECT_AP_BY_SIGNAL;
    esp_wifi_set_config(ESP_IF_WIFI_STA, &s_config);
    memset(&s_config, 0, sizeof(s_config));
    tcpip_adapter_set_hostname(TCPIP_ADAPTER_IF_STA, s_name);
    s_trying = true; /* STA_START connects (on_event) */
    esp_wifi_start();
    if (esp_wifi_set_ps(WIFI_PS_NONE) != ESP_OK) {
        log_warn("modem sleep stays on");
    }
}

/* Its own open network, as the other families': channel 1, two at most, at
 * 192.168.4.1 (the SDK's default for its access point). */
void plat_wifi_own(void)
{
    esp_wifi_stop();
    s_trying = false;
    s_ip = 0;
    s_own_joined = 0;
    memset(&s_config, 0, sizeof(s_config));
    memcpy(s_config.ap.ssid, s_name, strlen(s_name));
    s_config.ap.ssid_len = (uint8_t)strlen(s_name);
    s_config.ap.channel = 1;
    s_config.ap.max_connection = 2;
    s_config.ap.authmode = WIFI_AUTH_OPEN;
    esp_wifi_set_mode(WIFI_MODE_AP);
    esp_wifi_set_config(ESP_IF_WIFI_AP, &s_config);
    esp_wifi_start();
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
    return s_reason;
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

/* ---- the system ---- */

int64_t plat_uptime_us(void)
{
    return esp_timer_get_time();
}

uint32_t plat_random(void)
{
    return esp_random();
}

void plat_sleep_ms(uint32_t ms)
{
    vTaskDelay(pdMS_TO_TICKS(ms));
}

void plat_yield(void)
{
    vTaskDelay(1);
}

static SemaphoreHandle_t s_lock;

void plat_lock(void)
{
    xSemaphoreTake(s_lock, portMAX_DELAY);
}

void plat_unlock(void)
{
    xSemaphoreGive(s_lock);
}

/* StackType_t is a byte here, so a stack is given in bytes, as the core
 * gives it. */
bool plat_task(const char *name, uint32_t stack, void (*run)(void *unused))
{
    return xTaskCreate(run, name, stack / sizeof(StackType_t), NULL, TASK_PRIORITY, NULL) == pdPASS;
}

void plat_restart(void)
{
    esp_restart();
}

/* ---- the HTTP server: the core's own ---- */

/* The core's routes, then this platform's own. */
static hp_route s_routes[16];

static bool start_web_server(void)
{
    if (core_route_count + 1 > sizeof(s_routes) / sizeof(s_routes[0])) {
        return false;
    }
    memcpy(s_routes, core_routes, core_route_count * sizeof(s_routes[0]));
    s_routes[core_route_count] = (hp_route){"/layout", true, layout_handler};
    return hs_start(s_routes, core_route_count + 1, HTTP_PORT);
}

/* ---- start ---- */

static const char *reset_name(esp_reset_reason_t reason)
{
    switch (reason) {
    case ESP_RST_POWERON: return "power-on";
    case ESP_RST_EXT: return "the reset pin";
    case ESP_RST_SW: return "a software restart";
    case ESP_RST_PANIC: return "a crash";
    case ESP_RST_INT_WDT: return "the interrupt watchdog";
    case ESP_RST_TASK_WDT: return "the task watchdog";
    case ESP_RST_WDT: return "a watchdog";
    case ESP_RST_DEEPSLEEP: return "deep sleep";
    case ESP_RST_BROWNOUT: return "a brownout";
    case ESP_RST_SDIO: return "SDIO";
    case ESP_RST_FAST_SW: return "a fast software restart";
    default: return "an unknown reset";
    }
}

void app_main(void)
{
    layout_running = APP_OFFSET;
    const esp_reset_reason_t reason = esp_reset_reason();
    log_info("started by %s (reset reason %d)", reset_name(reason), (int)reason);
    s_lock = xSemaphoreCreateMutex();
    log_info("own image: 0x%x to 0x%lx", APP_OFFSET, (unsigned long)(APP_OFFSET == LINK_HIGH ? RECORD_AT
                                                                                         : APP_OFFSET + LINK_MOST));
    layout_find(spi_flash_get_id());
    layout_startup();
    core_start();
    if (!start_web_server()) {
        log_error("no HTTP server: the helper answers nothing");
    }
}
