/*
 * One-shot OTA bridge.
 *
 * The bridge is an ESP32-C3 application image intended for an OTA slot of a
 * plug on its stock firmware. It does not contain or replace a bootloader or
 * partition table.
 *
 * Recovery invariant:
 *   1. At startup, confirm this bridge so bootloader rollback cannot discard it.
 *   2. Select the untouched peer app slot for the next boot.
 *   3. Before erasing that peer for an upload, select this bridge again.
 *   4. Only select the uploaded app after esp_ota_end validates it.
 *
 * This cannot protect against failure before app_main starts, but it makes a
 * later Wi-Fi/HTTP failure recoverable by power-cycling back to stock.
 *
 * v4: the stock firmware keeps its Wi-Fi details where ESP-IDF does
 * (nvs.net80211 sta.ssid / sta.pswd).  The bridge reads them, read-only, and
 * joins that network as well as making its own, so the host can upload over
 * the home network.  If they are missing or the join fails within
 * STA_WINDOW_MS, the bridge drops to its own network alone, exactly as v3.
 * Wi-Fi's own NVS use stays off (sdkconfig.defaults): nothing Wi-Fi does is
 * saved, and the stock firmware's data is only read.
 *
 * v5: POST /tasmota-settings takes a Tasmota settings template (no Wi-Fi in
 * it), fills in the network the bridge joined, and saves it where Tasmota
 * reads its settings at boot (NVS "main"/"Settings").  Tasmota then joins the
 * home network on its first boot instead of making a setup network.  Only
 * done once the bridge has joined with those details, so they are known good.
 *
 * 4.4.1 (tried as "v6"): from here the bridge is named by the version the
 * updater is given, and the next is 4.4.2.  With the stock Wi-Fi details it
 * joins that network alone and raises its own only if it has had no address
 * there for STA_WINDOW_MS, at start-up or later.  v5 ran both at once, and on a plug the joined network
 * dropped out for seconds at a time while the bridge's own was up.  Without
 * stock details it raises its own network at once, as before.
 *
 * 4.4.2: GET /flash streams the whole flash chip from address 0, GET
 * /flash-sha256 the SHA-256 of it worked out here, and GET /efuse the eFuse
 * read registers, all read-only, so the run keeps a backup of the stock plug -
 * checked byte for byte against the chip - before Tasmota is written over its
 * Sonoff firmware.
 *
 * 4.4.3: starts even when the peer slot holds no bootable Sonoff firmware (an
 * upload into it cut off part way), so it can be uploaded again; on its own
 * network with nobody joined, tries the home one again every three minutes;
 * and its own network is open, where it was S60-OTA-Bridge-XXXX with a fixed
 * password.
 *
 * 4.4.4: named as the tool's every firmware a plug runs part way through a
 * conversion is, on the home network and as its own: autoflash-recovery-XXXX,
 * the last two bytes of the plug's Wi-Fi MAC (4.4.3's own network was
 * Sonoff-Setup-XXXX, and it joined the home one as s60-ota-bridge).  On its
 * own network, POST /tasmota-settings saves the template with no Wi-Fi in it
 * where 4.4.3 refused it: Tasmota then starts with the name the run gave it,
 * and makes its own network under that name, not Tasmota's default.
 *
 * 4.4.6: POST /restart starts the plug again into the firmware chosen for the
 * next start - Sonoff's, chosen as the bridge starts - as switching it off and
 * on would, so the run need not ask anyone to.  Refused while an upload is
 * under way, and where the next start would be this bridge again (an upload
 * cut off part way left no Sonoff firmware to start).  It also starts on a
 * device whose partition table is at 0xC000 (the BASICR4), taking the table
 * from there without writing anything, and there only reads:
 * register_later_table.
 *
 * 4.4.5: GET /info says what a backup cannot: the chip's exact revision, the
 * flash chip's id and real size, whether PSRAM is in the chip's package, the
 * slots, and the input pins' levels.  All read-only.
 *
 * 4.4.7: the station keeps its radio awake, with no modem sleep:
 * start_station.  And on a device whose table is at 0xC000 it no longer only
 * reads: /update first copies that table to 0x8000, where everything the tool
 * installs looks for it, and /tasmota-settings saves Tasmota's settings as on
 * any device: copy_later_table.
 *
 * 5.0.0, the helper: the computer plans every byte a conversion writes, and
 * the helper writes it, checks it and refuses what is unsafe.  GET /flash and
 * /flash-sha256 take a range (at, len); POST /write writes up to WRITE_LIMIT
 * bytes held in memory, POST /erase clears a range.  Every write names the
 * partition table it expects (table, its sector's SHA-256) and the SHA-256
 * of its bytes, and is refused (409) where the table differs, where it would
 * reach this helper's own image or past the flash, or below the end of the
 * partition table unless it is the bootloader or the table, whole - read back
 * in full and the old bytes put back if it does not read back right.  Each
 * answer's status says what the computer can do about it (STATUS_*), never
 * its words.  The protocol is addresses,
 * lengths and hashes alone, so another chip's helper can serve it.  The
 * helper also starts with no peer slot to fall back to (a table with one
 * app, Tasmota's), and then only declines /update.  On a device whose table
 * is at 0xC000 (4.4.7's), a write names that table until one is at 0x8000
 * too (table_in_use), and every table write puts its first entry last
 * (put_sector): the computer copies the table there itself as it plans, and
 * /update still copies it first.  Built for size (sdkconfig.defaults).
 * POST /tasmota-settings is gone: the computer builds Tasmota's settings
 * itself and writes them as any other bytes.  The helper makes itself the
 * next start only where something else would start (pin_self), as Tasmota's
 * Safeboot is written over Sonoff's boot selection, and holds no slot without
 * an app that verifies for a fallback; and it restarts once the partition
 * table is no longer the one it started on, or, with no slot beside it and
 * the boot selection cleared, once the factory app the bootloader then starts
 * (Tasmota's safeboot, written again under it) verifies.  POST /wifi takes Wi-Fi
 * details typed on its page or sent by the computer, kept in memory and tried
 * at once on its own network's radio, which /status then reports on.  Sent
 * as another firmware's update - ESPHome's, or Tasmota's safeboot's, on a
 * move from it - it joins the network in the sector the computer sends
 * trailing its image in the same upload, the first past its image
 * (read_wifi_sector), where none of Sonoff's is to be read: so the image is
 * byte for byte the published one on every device.  Before any restart of
 * its own it erases that sector and reads it back clear (clear_wifi_sector):
 * the firmware it starts never finds the password left behind, and a helper
 * the bootloader falls back to raises its own network.
 */

#include <ctype.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "esp_chip_info.h"
#include "esp_err.h"
#include "esp_event.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "esp_flash.h"
#include "esp_flash_partitions.h"
#include "esp_image_format.h"
#include "mbedtls/md5.h"
#include "mbedtls/sha256.h"
#include "soc/efuse_reg.h"
#include "soc/gpio_periph.h"
#include "soc/gpio_reg.h"
#include "soc/io_mux_reg.h"
#include "soc/soc.h"
#include "soc/soc_caps.h"

#define BRIDGE_MAX_IMAGE_SIZE 0x1f0000
#define UPLOAD_BUFFER_SIZE 4096
/* An upload silent for this many receive timeouts in a row (20 s each) is
 * given up: a computer gone without closing the connection - asleep, or off
 * the Wi-Fi - otherwise holds the one server task for good, and the bridge
 * answers nothing more until it is switched off and on. */
#define UPLOAD_QUIET_TIMEOUTS 3
/* Its name on the home network and its own network's: the last two bytes of
 * the plug's Wi-Fi MAC after it. */
#define BRIDGE_NAME_FORMAT "autoflash-recovery-%02X%02X"
/* On its own network, how often to try the home network again - only while
 * nobody is joined to it - and for how long each time. */
#define HOME_RETRY_EVERY_MS 180000
#define HOME_RETRY_FOR_MS 20000
/* How long to try the home network before keeping to the bridge's own. */
#define STA_WINDOW_MS 45000
/* Wi-Fi details given (POST /wifi): tried this long after the answer has had
 * this long to go, the bridge's own network down meanwhile. */
#define GIVEN_AFTER_MS 1500
#define GIVEN_TRY_MS HOME_RETRY_FOR_MS
/* Details given that joined are kept only once something reaches the helper
 * there - the computer that gave them, finding it on that network: without,
 * they are taken back this long after they joined, the details before kept
 * and the helper's own network raised.  A guest network, say, joins but keeps
 * devices apart, and nothing would find it there.  Longer than the computer
 * looks for it (installer.GIVEN_WAIT). */
#define GIVEN_UNHEARD_MS 90000
/* A POST /wifi body: ssid= and password=, form-encoded as a page's form sends
 * them, each character at most three ("%XX"). */
#define GIVEN_BODY_MOST 320
/* The one version: the wrapper the updater is given and the app description
 * (PROJECT_VER in ../CMakeLists.txt) carry the same; a test keeps them equal. */
#define BRIDGE_VERSION "5.0.0"
#define BRIDGE_NAME "bridge " BRIDGE_VERSION

/* The Wi-Fi details a move gives this helper (tools/espressif/helper_protocol.py's
 * wifi_sector, a test keeping both alike), in the sector past its own image
 * in its slot: WIFI_MAGIC, the network name's length (1 to 32) and the
 * password's (0 to 64), the name and the password each NUL-padded to its
 * field, then the SHA-256 of all before it.  None there, or one that does not
 * check, is no details: Sonoff's own are read (read_stock_wifi). */
#define WIFI_MAGIC "AFWIFIDT"
#define WIFI_SSID_AT 10
#define WIFI_PASSWORD_AT 42
#define WIFI_DIGEST_AT 106

/* The most one POST /write holds in memory: a bootloader, a table or a block of
 * an app.  plans.WHOLE_LIMIT on the computer is the same; a test keeps them,
 * SECTOR and the table's place equal (tests/espressif/test_helper_protocol.py). */
#define WRITE_LIMIT 0x10000
#define SECTOR 0x1000
/* Where the ROM looks for the bootloader (0x1000 on a classic ESP32, 0x0 on
 * the ESP32-C3: chips.Chip.bootloader_at), and the partition table after it.
 * Below TABLE_END a write is one of the two, whole. */
#define BOOTLOADER_AT CONFIG_BOOTLOADER_OFFSET_IN_FLASH
#define TABLE_AT CONFIG_PARTITION_TABLE_OFFSET
#define TABLE_END (TABLE_AT + SECTOR)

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

static const char *TAG = "autoflash_bridge";
static const esp_partition_t *s_running;
static const esp_partition_t *s_peer;
static volatile bool s_sta_trying;
static volatile uint32_t s_sta_ip; /* network byte order; 0 until joined */
/* The bridge's own network, raised only when the home network fails. */
static wifi_config_t s_ap_config;
/* The home network, as the stock firmware saved it, or as given (POST /wifi)
 * once they joined, for trying it again; none at all where s_have_home is
 * false.  Kept in memory alone: nothing here writes Wi-Fi details to flash. */
static wifi_config_t s_sta_config;
static volatile bool s_have_home;
/* Details given and not yet tried (s_try_given), handed from the server's task
 * to station_watch's under s_given_lock; and what the last try came to. */
static wifi_config_t s_given_config;
static volatile bool s_try_given;
static portMUX_TYPE s_given_lock = portMUX_INITIALIZER_UNLOCKED;
static volatile uint8_t s_sta_reason;  /* the station's last disconnect reason */
typedef enum { GIVEN_NONE, GIVEN_TRYING, GIVEN_JOINED, GIVEN_NOT_FOUND, GIVEN_REFUSED, GIVEN_NO_ADDRESS,
               GIVEN_FAILED, GIVEN_UNHEARD } given_t;
static volatile given_t s_given;
/* Details given that joined and nothing has reached the helper through yet
 * (GIVEN_UNHEARD_MS), and the home network's before them, to go back to. */
static volatile bool s_given_unheard;
static volatile bool s_heard;
static wifi_config_t s_before_config;
static bool s_had_home;
/* The partition table's SHA-256 as this helper started: once the table is
 * another, the next start is the new table's to choose (restart_handler). */
static char s_start_table[65];
/* Keep the flash buffer out of the HTTP server task's relatively small stack.
 * A large automatic buffer can reset the bridge on handler entry, before the
 * recovery slot is pinned. */
static char s_upload_buffer[UPLOAD_BUFFER_SIZE];
/* A POST /write's bytes, padded with 0xFF to a whole sector; and what a whole
 * write found there, to put back. */
static uint8_t s_block[WRITE_LIMIT];
/* What the checks read back, apart from s_upload_buffer, which /info writes its
 * answer into. */
static uint8_t s_read[SECTOR];
/* This helper's own image, which nothing may be written over: from the start
 * of the slot it runs from, as long as its image (the whole slot if that
 * cannot be read). */
static uint32_t s_own_start, s_own_end;

static const char INDEX_HEAD[] =
    "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
    "<title>Autoflash bridge</title>"
    "<style>body{font:16px system-ui;max-width:42rem;margin:3rem auto;padding:0 1rem}"
    "button{padding:.7rem 1rem}code{background:#eee;padding:.1rem .3rem}</style>"
    "<h1>Autoflash bridge</h1>";
static const char INDEX_FALLBACK[] =
    "<p>The untouched stock slot is selected for the next power cycle.</p>";
static const char INDEX_NO_FALLBACK[] =
    "<p>The stock slot no longer holds firmware that can start: an upload into it "
    "was cut off. This bridge starts again after a power cycle; upload an image to carry on.</p>";
/* Wi-Fi details typed here go to POST /wifi, as the computer sends them. */
static const char INDEX_WIFI[] =
    "<h2>Your Wi-Fi</h2><form method=post action=/wifi>"
    "<p><input name=ssid placeholder=Name maxlength=32 required> "
    "<input name=password type=password placeholder=Password maxlength=64> "
    "<button>Join it</button></form><p>";
static const char INDEX_FORM[] =
    "<h2>Firmware</h2><p>Choose a native " CONFIG_IDF_TARGET " application image no larger than 0x1f0000 "
    "bytes. The peer slot is erased only after you press Upload.</p>"
    "<input id=f type=file accept='.bin,application/octet-stream'> "
    "<button id=u>Upload</button><pre id=o></pre>"
    "<script>u.onclick=async()=>{let x=f.files[0];if(!x){o.textContent='Choose a file';return}"
    "if(!confirm('Overwrite the stock slot with '+x.name+' ('+x.size+' bytes)?'))return;"
    "u.disabled=true;o.textContent='Uploading. Do not remove power...';try{let r=await fetch('/update',"
    "{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:x});"
    "o.textContent=await r.text()}catch(e){o.textContent='Connection ended: '+e+'\nReconnect to the bridge and retry.'}}</script>";

static void delayed_restart(void *unused)
{
    (void)unused;
    vTaskDelay(pdMS_TO_TICKS(1500));
    esp_restart();
}

/* The slot the plug starts next, when it is not this bridge: read from otadata,
 * not kept from start-up, as an upload pins the bridge before it erases the
 * peer, and one cut off then leaves no fallback until the next.  A slot that
 * holds no app that verifies is no fallback: the bootloader goes on from it
 * to the next app, this helper (a spoilt boot selection names the first app
 * slot, as ESP-IDF takes it); nor is one that holds this helper again, as the
 * slot it moved from does (POST /update of itself).  Worked out again only
 * after a write, an erase or an upload (s_fallback_known), as verifying an
 * image reads it whole. */
static bool s_fallback_known;
static const esp_partition_t *s_fallback;

static bool app_verifies(const esp_partition_t *slot)
{
    const esp_partition_pos_t position = {.offset = slot->address, .size = slot->size};
    esp_image_metadata_t image;
    return esp_image_verify(ESP_IMAGE_VERIFY_SILENT, &position, &image) == ESP_OK;
}

/* Whether `slot` holds firmware other than this helper that would start: an
 * app that verifies, named other than this helper's project. */
static bool other_app_in(const esp_partition_t *slot)
{
    esp_app_desc_t app;
    return esp_ota_get_partition_description(slot, &app) == ESP_OK &&
           strncmp(app.project_name, esp_app_get_description()->project_name, sizeof(app.project_name)) != 0 &&
           app_verifies(slot);
}

static const esp_partition_t *fallback_slot(void)
{
    if (!s_fallback_known) {
        const esp_partition_t *next = s_peer != NULL ? esp_ota_get_boot_partition() : NULL;
        s_fallback = next != NULL && next->address != s_running->address && other_app_in(next) ? next : NULL;
        s_fallback_known = true;
    }
    return s_fallback;
}

/* What the last Wi-Fi details given came to (POST /wifi), as /status and the
 * page say it after "wifi given: "; NULL where none were given.  The computer
 * goes by these words (helper_protocol.GIVEN_*; a test keeps them alike). */
static const char *given_text(void)
{
    switch (s_given) {
    case GIVEN_TRYING: return "trying";
    case GIVEN_JOINED: return "joined";
    case GIVEN_NOT_FOUND: return "not joined: no network of that name";
    case GIVEN_REFUSED: return "not joined: refused, the password may be wrong";
    case GIVEN_NO_ADDRESS: return "not joined: the network gave no address";
    case GIVEN_FAILED: return "not joined";
    case GIVEN_UNHEARD: return "not joined: it joined, but nothing reached it there, as on a guest network";
    default: return NULL;
    }
}

static esp_err_t root_handler(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/html");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    const char *given = given_text();
    const char *parts[] = {INDEX_HEAD, fallback_slot() != NULL ? INDEX_FALLBACK : INDEX_NO_FALLBACK, INDEX_WIFI,
                           given != NULL ? "The last details given: " : "", given != NULL ? given : "",
                           INDEX_FORM};
    for (size_t i = 0; i < sizeof(parts) / sizeof(parts[0]); i++) {
        if (parts[i][0] == 0) {
            continue; /* a chunk of nothing ends the answer (httpd_resp_send_chunk) */
        }
        esp_err_t err = httpd_resp_send_chunk(req, parts[i], HTTPD_RESP_USE_STRLEN);
        if (err != ESP_OK) {
            return err;
        }
    }
    return httpd_resp_send_chunk(req, NULL, 0);
}

#ifdef BRIDGE_NVS_READOUT
/* Research build only: stream the stock NVS partition exactly as it is, so the
 * host can see where the stock firmware keeps its Wi-Fi details.  Read-only:
 * nothing here writes flash, and NVS is never initialised. */
static esp_err_t nvs_handler(httpd_req_t *req)
{
    const esp_partition_t *nvs = esp_partition_find_first(
        ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_NVS, NULL);
    if (nvs == NULL) {
        httpd_resp_set_status(req, "404 Not Found");
        return httpd_resp_sendstr(req, "No NVS partition.\n");
    }
    httpd_resp_set_type(req, "application/octet-stream");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    for (size_t offset = 0; offset < nvs->size; offset += sizeof(s_upload_buffer)) {
        size_t length = nvs->size - offset < sizeof(s_upload_buffer)
                            ? nvs->size - offset
                            : sizeof(s_upload_buffer);
        if (esp_partition_read(nvs, offset, s_upload_buffer, length) != ESP_OK ||
            httpd_resp_send_chunk(req, s_upload_buffer, length) != ESP_OK) {
            httpd_resp_send_chunk(req, NULL, 0);
            return ESP_FAIL;
        }
    }
    return httpd_resp_send_chunk(req, NULL, 0);
}
#endif

static bool query_number(const char *query, const char *key, size_t *value);

/* The range a read asks for: `at` and `len` in the query, decimal or 0x hex,
 * or the whole chip without them.  False, with the reply sent, for one
 * outside the flash. */
static bool read_range(httpd_req_t *req, uint32_t *at, uint32_t *length, uint32_t *size)
{
    *size = 0;
    if (esp_flash_get_size(NULL, size) != ESP_OK || *size == 0) {
        httpd_resp_set_status(req, STATUS_FAILED);
        httpd_resp_sendstr(req, "Could not read the flash size.\n");
        return false;
    }
    char query[96];
    size_t from = 0, count = *size;
    if (httpd_req_get_url_query_str(req, query, sizeof(query)) == ESP_OK) {
        bool has_at = httpd_query_key_value(query, "at", (char[2]){0}, 2) != ESP_ERR_NOT_FOUND;
        bool has_len = httpd_query_key_value(query, "len", (char[2]){0}, 2) != ESP_ERR_NOT_FOUND;
        if ((has_at && !query_number(query, "at", &from)) || (has_len && !query_number(query, "len", &count)) ||
            (has_at && !has_len)) {
            httpd_resp_set_status(req, STATUS_MALFORMED);
            httpd_resp_sendstr(req, "A range is at= and len=, in bytes.\n");
            return false;
        }
    }
    if (from > *size || count > *size - from) {
        httpd_resp_set_status(req, STATUS_OUTSIDE);
        httpd_resp_sendstr(req, "That range is outside the flash.\n");
        return false;
    }
    *at = from;
    *length = count;
    return true;
}

/* Stream the flash chip, bootloader and partition table included, exactly as
 * it reads: the whole chip, or the range asked for.  Read-only. */
static esp_err_t flash_handler(httpd_req_t *req)
{
    uint32_t at, length, size;
    if (!read_range(req, &at, &length, &size)) {
        return ESP_OK;
    }
    char size_text[12];
    snprintf(size_text, sizeof(size_text), "%lu", (unsigned long)size);
    httpd_resp_set_type(req, "application/octet-stream");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "X-Flash-Size", size_text);
    for (uint32_t offset = 0; offset < length; offset += sizeof(s_upload_buffer)) {
        uint32_t chunk = length - offset < sizeof(s_upload_buffer) ? length - offset : sizeof(s_upload_buffer);
        if (esp_flash_read(NULL, s_upload_buffer, at + offset, chunk) != ESP_OK ||
            httpd_resp_send_chunk(req, s_upload_buffer, chunk) != ESP_OK) {
            /* End without the final chunk so the host sees a broken transfer. */
            return ESP_FAIL;
        }
    }
    return httpd_resp_send_chunk(req, NULL, 0);
}

/* Long flash work - the whole chip hashed, a block written, a range erased or
 * checked - lets the idle task run once a second, or the task watchdog warns
 * (seen in the emulator on a classic ESP32's second core).  Called for every
 * sector, those skipped as already right too: else a long range already right
 * or clear is read through with no pause at all. */
static void breathe(void)
{
    static int64_t last;
    if (esp_timer_get_time() - last > 1000000) {
        vTaskDelay(1);
        last = esp_timer_get_time();
    }
}

static void hex(const unsigned char *digest, size_t length, char *text)
{
    for (size_t i = 0; i < length; i++) {
        snprintf(text + 2 * i, 3, "%02x", digest[i]);
    }
}

/* The SHA-256 of `length` bytes of flash from `at`, as lower-case hex. */
static esp_err_t flash_digest(uint32_t at, uint32_t length, char text[65])
{
    mbedtls_sha256_context sha;
    mbedtls_sha256_init(&sha);
    mbedtls_sha256_starts(&sha, 0);
    esp_err_t err = ESP_OK;
    for (uint32_t offset = 0; offset < length && err == ESP_OK; offset += sizeof(s_read)) {
        uint32_t chunk = length - offset < sizeof(s_read) ? length - offset : sizeof(s_read);
        err = esp_flash_read(NULL, s_read, at + offset, chunk);
        if (err == ESP_OK) {
            mbedtls_sha256_update(&sha, s_read, chunk);
        }
        breathe();
    }
    unsigned char digest[32];
    mbedtls_sha256_finish(&sha, digest);
    mbedtls_sha256_free(&sha);
    hex(digest, sizeof(digest), text);
    return err;
}

/* The SHA-256 of the whole flash chip, or of the range asked for, read here,
 * in lower-case hex, so the host can check what /flash sent it, or what it
 * wrote, byte for byte.  Read-only. */
static esp_err_t flash_sha256_handler(httpd_req_t *req)
{
    uint32_t at, length, size;
    if (!read_range(req, &at, &length, &size)) {
        return ESP_OK;
    }
    char text[66];
    if (flash_digest(at, length, text) != ESP_OK) {
        httpd_resp_set_status(req, STATUS_FAILED);
        return httpd_resp_sendstr(req, "Could not read the flash.\n");
    }
    text[64] = '\n';
    text[65] = 0;
    char size_text[12];
    snprintf(size_text, sizeof(size_text), "%lu", (unsigned long)size);
    httpd_resp_set_type(req, "text/plain");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    httpd_resp_set_hdr(req, "X-Flash-Size", size_text);
    return httpd_resp_sendstr(req, text);
}

/* The eFuse read registers, little-endian words in register order: on an
 * ESP32-C3 EFUSE_RD_WR_DIS_REG to EFUSE_RD_SYS_PART2_DATA7_REG, on a classic
 * ESP32 its four blocks' (flashmap.py reads either).  Reading them does not
 * program anything. */
static esp_err_t efuse_handler(httpd_req_t *req)
{
    size_t length = 0;
#if CONFIG_IDF_TARGET_ESP32
    static const struct { uint32_t first, last; } blocks[] = {
        {EFUSE_BLK0_RDATA0_REG, EFUSE_BLK0_RDATA6_REG},
        {EFUSE_BLK1_RDATA0_REG, EFUSE_BLK1_RDATA7_REG},
        {EFUSE_BLK2_RDATA0_REG, EFUSE_BLK2_RDATA7_REG},
        {EFUSE_BLK3_RDATA0_REG, EFUSE_BLK3_RDATA7_REG},
    };
    for (size_t block = 0; block < sizeof(blocks) / sizeof(blocks[0]); block++) {
        for (uint32_t reg = blocks[block].first; reg <= blocks[block].last; reg += 4) {
            uint32_t word = REG_READ(reg);
            memcpy(s_upload_buffer + length, &word, sizeof(word));
            length += sizeof(word);
        }
    }
#else
    for (uint32_t reg = EFUSE_RD_WR_DIS_REG; reg <= EFUSE_RD_SYS_PART2_DATA7_REG; reg += 4) {
        uint32_t word = REG_READ(reg);
        memcpy(s_upload_buffer + length, &word, sizeof(word));
        length += sizeof(word);
    }
#endif
    httpd_resp_set_type(req, "application/octet-stream");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_send(req, s_upload_buffer, length);
}

/* The pins the chip reaches its flash through, always busy: their levels say
 * nothing about the board. */
#if CONFIG_IDF_TARGET_ESP32
#define FLASH_PINS (0x3FULL << 6)
#else
#define FLASH_PINS (0x3FULL << 12)
#endif

__attribute__((format(printf, 2, 3)))
static void info_add(size_t *used, const char *format, ...)
{
    if (*used >= sizeof(s_upload_buffer)) {
        return;
    }
    va_list args;
    va_start(args, format);
    int added = vsnprintf(s_upload_buffer + *used, sizeof(s_upload_buffer) - *used, format, args);
    va_end(args);
    *used += added > 0 ? (size_t)added : 0;
}

/* Each pin's level as the chip's input register has it.  Nothing is set: a pin
 * whose input is off reads 0 whatever is on it, so it is named, not read -
 * turning its input on would be changing how the plug's board is set up. */
static void info_gpio(size_t *used)
{
    uint64_t levels = REG_READ(GPIO_IN_REG);
#if SOC_GPIO_PIN_COUNT > 32
    levels |= (uint64_t)REG_READ(GPIO_IN1_REG) << 32;
#endif
    uint64_t input_off = 0;
    info_add(used, "gpio levels:");
    for (int pin = 0; pin < SOC_GPIO_PIN_COUNT; pin++) {
        const uint64_t bit = 1ULL << pin;
        if (!(bit & (uint64_t)SOC_GPIO_VALID_GPIO_MASK) || (bit & FLASH_PINS)) {
            continue;
        }
        if (REG_READ(GPIO_PIN_MUX_REG[pin]) & FUN_IE) {
            info_add(used, " %d=%d", pin, (int)((levels >> pin) & 1));
        } else {
            input_off |= bit;
        }
    }
    info_add(used, "\ngpio input off:");
    for (int pin = 0; pin < SOC_GPIO_PIN_COUNT; pin++) {
        if (input_off & (1ULL << pin)) {
            info_add(used, " %d", pin);
        }
    }
    info_add(used, "\n");
}

/* Sonoff's later firmware - the BASICR4's - is built for its partition table
 * at 0xC000, and its bootloader reads it there; this bridge, as ESP-IDF builds
 * it, reads 0x8000. Where that holds no table and 0xC000 one whose MD5 record
 * matches, the bridge takes the device's own table from there, registering each
 * entry before anything looks for a partition: nothing is written to flash. */
#define LATER_TABLE_OFFSET 0xC000
static bool s_later_table;

static void register_later_table(void)
{
    if (esp_partition_find_first(ESP_PARTITION_TYPE_ANY, ESP_PARTITION_SUBTYPE_ANY, NULL) != NULL) {
        return;
    }
    static esp_partition_info_t table[ESP_PARTITION_TABLE_MAX_ENTRIES];
    if (esp_flash_read(NULL, table, LATER_TABLE_OFFSET, sizeof(table)) != ESP_OK) {
        ESP_LOGE(TAG, "no partition table at 0x8000, and 0x%x could not be read", LATER_TABLE_OFFSET);
        return;
    }
    size_t count = 0;
    while (count < ESP_PARTITION_TABLE_MAX_ENTRIES && table[count].magic == ESP_PARTITION_MAGIC) {
        count++;
    }
    uint8_t digest[16];
    if (count == 0 || count == ESP_PARTITION_TABLE_MAX_ENTRIES || table[count].magic != ESP_PARTITION_MAGIC_MD5 ||
        mbedtls_md5((const unsigned char *)table, count * sizeof(table[0]), digest) != 0 ||
        memcmp(digest, (const uint8_t *)&table[count] + ESP_PARTITION_MD5_OFFSET, sizeof(digest)) != 0) {
        ESP_LOGE(TAG, "no partition table at 0x8000, nor a whole one at 0x%x", LATER_TABLE_OFFSET);
        return;
    }
    /* By name: ESP-IDF 5.3 takes no NULL for the main flash here. */
    for (size_t i = 0; i < count; i++) {
        char label[sizeof(table[i].label) + 1] = {0};
        memcpy(label, table[i].label, sizeof(table[i].label));
        esp_err_t err = esp_partition_register_external(esp_flash_default_chip, table[i].pos.offset, table[i].pos.size, label,
                                                        (esp_partition_type_t)table[i].type,
                                                        (esp_partition_subtype_t)table[i].subtype, NULL);
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "partition %s from 0x%x not taken: %s", label, LATER_TABLE_OFFSET, esp_err_to_name(err));
            return;
        }
    }
    s_later_table = true;
    ESP_LOGI(TAG, "partition table read from 0x%x: %u entries", LATER_TABLE_OFFSET, (unsigned)count);
}

/* Where the device's partition table is now: TABLE_AT once a table is there,
 * else, on a device started with its table at 0xC000, there.  A write names
 * the table it was planned for, checked against this one; the table's copy to
 * TABLE_AT, its bytes the same, changes nothing a write names. */
static uint32_t table_in_use(void)
{
    uint16_t magic = 0xFFFF;
    if (s_later_table && (esp_flash_read(NULL, &magic, TABLE_AT, sizeof(magic)) != ESP_OK ||
                          magic != ESP_PARTITION_MAGIC)) {
        return LATER_TABLE_OFFSET;
    }
    return TABLE_AT;
}

/* What a backup cannot tell, as plain "name: value" lines.  Read-only: nothing
 * here writes flash or sets a pin, and no Wi-Fi details, MAC or other identity
 * are in it.  PSRAM on a chip of its own could only be found by talking to it,
 * which drives pins a board without one may use for something else, so this
 * build does not set PSRAM up and only the package's is reported. */
static esp_err_t info_handler(httpd_req_t *req)
{
    size_t used = 0;
    esp_chip_info_t chip;
    esp_chip_info(&chip);
    info_add(&used, BRIDGE_NAME "\nchip: " CONFIG_IDF_TARGET "\nchip revision: %d.%d\ncores: %d\n",
             chip.revision / 100, chip.revision % 100, chip.cores);
    info_add(&used, "embedded flash: %s\n", chip.features & CHIP_FEATURE_EMB_FLASH ? "yes" : "no");

    uint32_t id = 0, size = 0;
    if (esp_flash_read_id(NULL, &id) == ESP_OK) {
        info_add(&used, "flash id: %06lx\n", (unsigned long)id);
    } else {
        info_add(&used, "flash id: not readable\n");
    }
    if (esp_flash_get_size(NULL, &size) == ESP_OK) {
        info_add(&used, "flash size: %lu\n", (unsigned long)size);   /* as GET /flash reads it */
    }
    if (esp_flash_get_physical_size(NULL, &size) == ESP_OK) {
        info_add(&used, "flash chip size: %lu\n", (unsigned long)size);
    } else {
        info_add(&used, "flash chip size: not known from its id\n");
    }

#if SOC_SPIRAM_SUPPORTED
    info_add(&used, "psram in the package: %s\npsram on its own chip: not looked for\n",
             chip.features & CHIP_FEATURE_EMB_PSRAM ? "yes" : "no");
#else
    info_add(&used, "psram: none, this chip cannot have it\n");
#endif

    info_add(&used, "bootloader: 0x%x\n", BOOTLOADER_AT);
    info_add(&used, "partition table: 0x%lx\n", (unsigned long)table_in_use());
    char table[65];
    if (flash_digest(table_in_use(), SECTOR, table) == ESP_OK) {
        info_add(&used, "partition table sha256: %s\n", table);
    }
    info_add(&used, "own image: 0x%lx to 0x%lx\n", (unsigned long)s_own_start, (unsigned long)s_own_end);
    info_add(&used, "running slot: %s at 0x%lx, 0x%lx bytes\n", s_running->label,
             (unsigned long)s_running->address, (unsigned long)s_running->size);
    const esp_partition_t *next = fallback_slot();
    if (next != NULL) {
        info_add(&used, "fallback slot: %s at 0x%lx, 0x%lx bytes\n", next->label,
                 (unsigned long)next->address, (unsigned long)next->size);
    } else {
        info_add(&used, "fallback slot: none\n");
    }
    info_gpio(&used);

    httpd_resp_set_type(req, "text/plain");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_send(req, s_upload_buffer, used < sizeof(s_upload_buffer) ? used : sizeof(s_upload_buffer));
}

/* Plain-text state for the host: which networks the bridge is on, and what
 * the last Wi-Fi details given came to.  No Wi-Fi name or password. */
static esp_err_t status_handler(httpd_req_t *req)
{
    char body[256];
    uint32_t ip = s_sta_ip;
    int used;
    if (ip != 0) {
        used = snprintf(body, sizeof(body), BRIDGE_NAME "\nhome network: joined " IPSTR "\n",
                        IP2STR((esp_ip4_addr_t *)&ip));
    } else {
        used = snprintf(body, sizeof(body), BRIDGE_NAME "\nhome network: %s\n",
                        s_sta_trying ? "joining" : "not joined");
    }
    const char *given = given_text();
    if (given != NULL) {
        used += snprintf(body + used, sizeof(body) - used, "wifi given: %s\n", given);
    }
    if (fallback_slot() == NULL) {
        snprintf(body + used, sizeof(body) - used, "fallback: none - nothing but this helper would start\n");
    }
    httpd_resp_set_type(req, "text/plain");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    return httpd_resp_sendstr(req, body);
}

/* A number in the query, decimal or with 0x hex. */
static bool query_number(const char *query, const char *key, size_t *value)
{
    char text[12];
    if (httpd_query_key_value(query, key, text, sizeof(text)) != ESP_OK) {
        return false;
    }
    char *end = NULL;
    unsigned long number = strtoul(text, &end, 0);
    if (end == text || *end != 0) {
        return false;
    }
    *value = number;
    return true;
}

/* ---- writing: the computer plans each byte; this checks and carries it out ---- */

static esp_err_t refuse(httpd_req_t *req, const char *status, const char *format, ...)
    __attribute__((format(printf, 3, 4)));

static esp_err_t refuse(httpd_req_t *req, const char *status, const char *format, ...)
{
    char message[300];
    va_list args;
    va_start(args, format);
    vsnprintf(message, sizeof(message), format, args);
    va_end(args);
    ESP_LOGW(TAG, "%s", message);
    httpd_resp_set_status(req, status);
    httpd_resp_set_type(req, "text/plain");
    return httpd_resp_sendstr(req, message);
}

/* A 64-character hex SHA-256 in the query, lower-cased. */
static bool query_digest(const char *query, const char *key, char text[65])
{
    if (httpd_query_key_value(query, key, text, 65) != ESP_OK || strlen(text) != 64) {
        return false;
    }
    for (int i = 0; i < 64; i++) {
        char c = text[i] >= 'A' && text[i] <= 'F' ? (char)(text[i] - 'A' + 'a') : text[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
            return false;
        }
        text[i] = c;
    }
    return true;
}

/* Whether a write of [at, at + length) is one this helper may do, given the
 * table the request names; the reason in `why` where not. */
static bool writable(uint32_t at, uint32_t length, bool whole, const char *table, char *why, size_t room)
{
    uint32_t size = 0;
    if (esp_flash_get_size(NULL, &size) != ESP_OK) {
        snprintf(why, room, "Could not read the flash size. Nothing was written.\n");
        return false;
    }
    if (at % SECTOR != 0 || length == 0 || at > size || length > size - at) {
        snprintf(why, room, "0x%lx+0x%lx is not whole sectors inside the flash. Nothing was written.\n",
                 (unsigned long)at, (unsigned long)length);
        return false;
    }
    if (at < s_own_end && s_own_start < at + length) {
        snprintf(why, room, "0x%lx+0x%lx reaches this helper's own image, 0x%lx to 0x%lx. Nothing was written.\n",
                 (unsigned long)at, (unsigned long)length, (unsigned long)s_own_start, (unsigned long)s_own_end);
        return false;
    }
    if (at < TABLE_END && !whole) {
        snprintf(why, room, "Below 0x%x, the bootloader and the partition table, a write must be whole. "
                 "Nothing was written.\n", TABLE_END);
        return false;
    }
    if (at < TABLE_END && !(at == TABLE_AT || (at == BOOTLOADER_AT && at + length <= TABLE_AT))) {
        snprintf(why, room, "Below 0x%x a write is the bootloader, from 0x%x to no further than 0x%x, or the "
                 "partition table, from 0x%x. Nothing was written.\n", TABLE_END, BOOTLOADER_AT, TABLE_AT, TABLE_AT);
        return false;
    }
    char found[65];
    if (flash_digest(table_in_use(), SECTOR, found) != ESP_OK || strcmp(found, table) != 0) {
        snprintf(why, room, "The partition table is %.64s, not the %.64s this was planned for. Nothing was written.\n",
                 found, table);
        return false;
    }
    return true;
}

/* Before a byte is written, this helper is made the next start, as an upload
 * pins it: a power cut part way then starts it again, never what the write is
 * part way over.  (As it starts, app_main makes the peer slot the next start
 * instead, where that holds an image that verifies.)  Only where something
 * else would start: not where the slot the boot selection names - or, with
 * no selection left, the first app slot, as ESP-IDF and the bootloader take
 * it - holds no app that verifies, or this helper again, as the bootloader
 * then goes on to the next that does, this helper.  Tasmota's route writes Safeboot over Sonoff's boot
 * selection, the other slot's start first; a selection written again after
 * that would land in Safeboot's bytes, already written and checked, and
 * spoil them. */
static bool pin_self(void)
{
    const esp_partition_t *next = esp_ota_get_boot_partition();
    if (next == NULL || next->address == s_running->address || !other_app_in(next)) {
        return true;
    }
    s_fallback_known = false;
    return esp_ota_set_boot_partition(s_running) == ESP_OK;
}

/* Whether [at, at + length) lies in this helper's own slot, past its image:
 * no other app is there, so a write there needs no pin_self, and nothing of
 * Sonoff's changes for it - the run's record of itself goes there
 * (tools/autoflash/run_record.py) before the backup is read. */
static bool in_own_tail(uint32_t at, uint32_t length)
{
    const uint32_t end = s_running->address + s_running->size;
    return at >= s_own_end && at <= end && length <= end - at;
}

/* Whether the sector at `at` holds `want`, or is clear where `want` is NULL. */
static bool sector_is(uint32_t at, const uint8_t *want)
{
    if (esp_flash_read(NULL, s_read, at, SECTOR) != ESP_OK) {
        return false;
    }
    if (want != NULL) {
        return memcmp(s_read, want, SECTOR) == 0;
    }
    for (size_t i = 0; i < SECTOR; i++) {
        if (s_read[i] != 0xFF) {
            return false;
        }
    }
    return true;
}

/* One sector erased and written.  The partition table's first entry is written
 * last: until it is, TABLE_AT holds no table, so a power cut part way leaves
 * none there rather than part of one - on a device whose own is at 0xC000,
 * this helper started again takes that one, as before.  Writing there needs
 * CONFIG_SPI_FLASH_DANGEROUS_WRITE_ALLOWED (sdkconfig.defaults). */
static esp_err_t put_sector(uint32_t at, const uint8_t *data)
{
    const uint32_t first = at == TABLE_AT ? sizeof(esp_partition_info_t) : 0;
    s_fallback_known = false;  /* what starts next may be another now */
    esp_err_t err = esp_flash_erase_region(NULL, at, SECTOR);
    if (err == ESP_OK && at < TABLE_END) {
        /* The bootloader or table is broken until this write is done: said,
         * so a power cut can be told to have landed inside it. */
        ESP_LOGI(TAG, "erased 0x%lx", (unsigned long)at);
    }
    if (err == ESP_OK) {
        err = esp_flash_write(NULL, data + first, at + first, SECTOR - first);
    }
    if (err == ESP_OK && first != 0) {
        err = esp_flash_write(NULL, data, at, first);
    }
    return err;
}

/* Each sector of `data` not already there erased and written: so a write done
 * again, or one carried on, rewrites only what is not right yet.  The number
 * of sectors written, or -1. */
static int put_sectors(uint32_t at, const uint8_t *data, uint32_t length)
{
    int written = 0;
    for (uint32_t offset = 0; offset < length; offset += SECTOR) {
        breathe();
        if (sector_is(at + offset, data + offset)) {
            continue;
        }
        if (put_sector(at + offset, data + offset) != ESP_OK) {
            return -1;
        }
        written++;
    }
    return written;
}

static bool reads_back(uint32_t at, const uint8_t *data, uint32_t length)
{
    for (uint32_t offset = 0; offset < length; offset += SECTOR) {
        breathe();
        if (!sector_is(at + offset, data + offset)) {
            return false;
        }
    }
    return true;
}

/* POST /write?at=&sha256=&table=[&whole=1]: the body, at most WRITE_LIMIT
 * bytes, to `at`, the rest of its last sector erased.  Received whole and
 * checked against `sha256` before anything is written; then each sector not
 * already right is written, and all of it read back.  `whole`, for the
 * bootloader, a table, the boot selection or the identity: the old bytes are
 * kept first, and put back if it does not read back right.  Only a write from
 * TABLE_END on makes this helper the next start (pin_self): below it, the
 * bootloader or a table, whatever starts next starts on what is written; and
 * not one in its own slot past its image (in_own_tail). */
static esp_err_t write_handler(httpd_req_t *req)
{
    char query[200], sha[65], table[65];
    size_t at = 0, whole = 0;
    if (httpd_req_get_url_query_str(req, query, sizeof(query)) != ESP_OK || !query_number(query, "at", &at) ||
        !query_digest(query, "sha256", sha) || !query_digest(query, "table", table)) {
        return refuse(req, STATUS_MALFORMED, "A write is at=, sha256= and table=. Nothing was written.\n");
    }
    query_number(query, "whole", &whole);
    if (req->content_len <= 0 || req->content_len > WRITE_LIMIT) {
        return refuse(req, STATUS_MALFORMED, "A write is 1 to %d bytes. Nothing was written.\n", WRITE_LIMIT);
    }
    const uint32_t length = req->content_len;
    const uint32_t span = (length + SECTOR - 1) / SECTOR * SECTOR;
    char why[256];
    if (!writable(at, span, whole != 0, table, why, sizeof(why))) {
        /* Its body unread: httpd reads and drops it once this returns
         * (httpd_req_delete), so the refusal reaches the computer whole. */
        return refuse(req, STATUS_UNSAFE, "%s", why);
    }

    size_t received = 0;
    int quiet = 0;
    while (received < length) {
        int got = httpd_req_recv(req, (char *)s_block + received, length - received);
        if (got == HTTPD_SOCK_ERR_TIMEOUT && ++quiet < UPLOAD_QUIET_TIMEOUTS) {
            continue;
        }
        if (got <= 0) {
            return refuse(req, STATUS_CUT_OFF, "The write was cut off. Nothing was written.\n");
        }
        quiet = 0;
        received += (size_t)got;
    }
    memset(s_block + length, 0xFF, span - length);
    unsigned char digest[32];
    char got[65];
    mbedtls_sha256(s_block, length, digest, 0);
    hex(digest, sizeof(digest), got);
    if (strcmp(got, sha) != 0) {
        return refuse(req, STATUS_SPOILT, "The bytes arrived as %.64s, not %.64s. Nothing was written.\n", got, sha);
    }
    ESP_LOGI(TAG, "writing 0x%lx+0x%lx", (unsigned long)at, (unsigned long)length);
    if (at >= TABLE_END && !in_own_tail(at, span) && !pin_self()) {
        return refuse(req, STATUS_FAILED, "Could not make this helper the next start. Nothing was written.\n");
    }

    uint8_t *old = NULL;
    if (whole) {
        old = malloc(span);
        if (old == NULL || esp_flash_read(NULL, old, at, span) != ESP_OK) {
            free(old);
            return refuse(req, STATUS_FAILED, "Could not keep the old bytes. Nothing was written.\n");
        }
    }
    int written = put_sectors(at, s_block, span);
    if (written < 0 || !reads_back(at, s_block, span)) {
        bool back = old != NULL && put_sectors(at, old, span) >= 0 && reads_back(at, old, span);
        free(old);
        return refuse(req, STATUS_FAILED, "0x%lx did not read back as written%s.\n", (unsigned long)at,
                      old == NULL ? "; write it again" : back ? "; the old bytes are back" : "; the old bytes could not be put back");
    }
    free(old);
    ESP_LOGI(TAG, "wrote 0x%lx+0x%lx: %d of %lu sectors", (unsigned long)at, (unsigned long)length, written,
             (unsigned long)(span / SECTOR));
    char body[160];
    snprintf(body, sizeof(body), "written: %d of %lu sectors\nsha256: %s\n", written,
             (unsigned long)(span / SECTOR), sha);
    httpd_resp_set_type(req, "text/plain");
    return httpd_resp_sendstr(req, body);
}

/* POST /erase?at=&len=&table=: the range cleared, sectors already clear left
 * alone, then checked clear.  Never below TABLE_END: nothing there is erased,
 * only written whole. */
static esp_err_t erase_handler(httpd_req_t *req)
{
    char query[200], table[65];
    size_t at = 0, length = 0;
    if (httpd_req_get_url_query_str(req, query, sizeof(query)) != ESP_OK || !query_number(query, "at", &at) ||
        !query_number(query, "len", &length) || !query_digest(query, "table", table)) {
        return refuse(req, STATUS_MALFORMED, "An erase is at=, len= and table=. Nothing was erased.\n");
    }
    char why[256];
    if (length % SECTOR != 0 || at < TABLE_END) {
        return refuse(req, STATUS_UNSAFE, "An erase is whole sectors from 0x%x on. Nothing was erased.\n", TABLE_END);
    }
    if (!writable(at, length, false, table, why, sizeof(why))) {
        return refuse(req, STATUS_UNSAFE, "%s", why);
    }
    if (!in_own_tail(at, length) && !pin_self()) {
        return refuse(req, STATUS_FAILED, "Could not make this helper the next start. Nothing was erased.\n");
    }
    int erased = 0;
    for (uint32_t offset = 0; offset < length; offset += SECTOR) {
        breathe();
        if (sector_is(at + offset, NULL)) {
            continue;
        }
        s_fallback_known = false;
        if (esp_flash_erase_region(NULL, at + offset, SECTOR) != ESP_OK || !sector_is(at + offset, NULL)) {
            return refuse(req, STATUS_FAILED, "0x%lx did not erase; erase it again.\n",
                          (unsigned long)(at + offset));
        }
        erased++;
    }
    char body[96];
    snprintf(body, sizeof(body), "erased: %d of %lu sectors\n", erased, (unsigned long)(length / SECTOR));
    httpd_resp_set_type(req, "text/plain");
    return httpd_resp_sendstr(req, body);
}

static esp_err_t upload(httpd_req_t *req);
static bool clear_wifi_sector(void);

/* Before an upload on such a device, its table's whole sector copied to
 * TABLE_AT, where everything the tool installs looks for it - Tasmota, ESPHome
 * and their bootloader - so that the firmware uploaded starts.  Sonoff's
 * bootloader and firmware read only 0xC000, left as it is, so the device
 * starts as before whatever happens here.  Written as any table is
 * (put_sector): its first entry last, and read back.  The ESPHome route,
 * which sends no upload, has the computer write the same copy (POST /write
 * of the table at TABLE_AT, as plans.bootloader plans it). */
static esp_err_t copy_later_table(void)
{
    static uint8_t table[SECTOR];
    esp_err_t err = esp_flash_read(NULL, table, LATER_TABLE_OFFSET, sizeof(table));
    if (err == ESP_OK &&
        (put_sectors(TABLE_AT, table, sizeof(table)) < 0 || !reads_back(TABLE_AT, table, sizeof(table)))) {
        err = ESP_ERR_INVALID_CRC;
    }
    if (err == ESP_OK) {
        ESP_LOGI(TAG, "partition table at 0x%x also at 0x%x", LATER_TABLE_OFFSET, TABLE_AT);
    }
    return err;
}

static esp_err_t update_handler(httpd_req_t *req)
{
    if (s_later_table) {
        esp_err_t err = copy_later_table();
        if (err != ESP_OK) {
            ESP_LOGE(TAG, "partition table not copied to 0x%x: %s", TABLE_AT, esp_err_to_name(err));
            return refuse(req, STATUS_FAILED, "Could not copy the partition table to 0x8000. Nothing was erased.\n");
        }
    }
    if (s_peer == NULL) {
        return refuse(req, STATUS_UNSAFE, "This table has no other app slot to upload into. Nothing was erased.\n");
    }
    return upload(req);
}

static esp_err_t restart_handler(httpd_req_t *req)
{
    httpd_resp_set_type(req, "text/plain");
    httpd_resp_set_hdr(req, "Cache-Control", "no-store");
    /* No upload or write can be under way: httpd runs every handler on its one
     * task, one request at a time.  The partitions this helper knows are the
     * table's it started on; on another table (Tasmota's, written whole) the
     * next start is that table's to choose, and this helper never in it. */
    const esp_partition_t *next = fallback_slot();
    if (next == NULL && s_peer == NULL) {
        /* No slot beside it: with the boot selection cleared the bootloader
         * starts the factory app (Tasmota's safeboot, plans.tasmota_under_helper
         * writing it again under this helper), where one verifies. */
        const esp_partition_t *boot = esp_ota_get_boot_partition();
        next = boot != NULL && boot->address != s_running->address && other_app_in(boot) ? boot : NULL;
    }
    char table[65];
    const bool new_table = s_start_table[0] != 0 && flash_digest(table_in_use(), SECTOR, table) == ESP_OK &&
                           strcmp(table, s_start_table) != 0;
    if (next == NULL && !new_table) {
        httpd_resp_set_status(req, STATUS_UNSAFE);
        return httpd_resp_sendstr(req, "The next start would be this bridge again: not restarting.\n");
    }
    if (!clear_wifi_sector()) {
        httpd_resp_set_status(req, STATUS_FAILED);
        return httpd_resp_sendstr(req, "The Wi-Fi details did not clear: not restarting.\n");
    }
    if (xTaskCreate(delayed_restart, "restart", 2048, NULL, 5, NULL) != pdPASS) {
        httpd_resp_set_status(req, STATUS_UNAVAILABLE);
        return httpd_resp_sendstr(req, "Could not begin the restart: not restarting.\n");
    }
    char body[96];
    if (new_table) {
        snprintf(body, sizeof(body), "Restarting on the new partition table.\n");
    } else {
        snprintf(body, sizeof(body), "Restarting into %s at 0x%08lx.\n", next->label, (unsigned long)next->address);
    }
    ESP_LOGI(TAG, "%s", body);
    return httpd_resp_sendstr(req, body);
}

static esp_err_t upload(httpd_req_t *req)
{
    if (req->content_len <= 0 || req->content_len > BRIDGE_MAX_IMAGE_SIZE ||
        req->content_len > s_peer->size) {
        return refuse(req, STATUS_MALFORMED, "Invalid or oversized image. Nothing was erased.\n");
    }

    /* If power is lost after peer erasure begins, reboot this bridge. */
    s_fallback_known = false;
    esp_err_t err = esp_ota_set_boot_partition(s_running);
    if (err != ESP_OK) {
        return refuse(req, STATUS_FAILED, "Could not pin the bridge as recovery image. Nothing was erased.\n");
    }

    esp_ota_handle_t handle = 0;
    err = esp_ota_begin(s_peer, req->content_len, &handle);
    if (err != ESP_OK) {
        return refuse(req, STATUS_FAILED, "Could not begin OTA. The bridge remains selected.\n");
    }
    ESP_LOGI(TAG, "uploading 0x%x into %s", (unsigned)req->content_len, s_peer->label);

    int remaining = req->content_len;
    int quiet = 0;
    while (remaining > 0) {
        int wanted = remaining < (int)sizeof(s_upload_buffer)
                         ? remaining
                         : (int)sizeof(s_upload_buffer);
        int received = httpd_req_recv(req, s_upload_buffer, wanted);
        if (received == HTTPD_SOCK_ERR_TIMEOUT && ++quiet < UPLOAD_QUIET_TIMEOUTS) {
            continue;
        }
        if (received > 0) {
            quiet = 0;
        }
        if (received <= 0) {
            esp_ota_abort(handle);
            return refuse(req, STATUS_CUT_OFF, "Upload interrupted. Reconnect to the bridge and retry.\n");
        }
        err = esp_ota_write(handle, s_upload_buffer, received);
        if (err != ESP_OK) {
            esp_ota_abort(handle);
            return refuse(req, STATUS_FAILED, "Flash write failed. Reconnect to the bridge and retry.\n");
        }
        remaining -= received;
    }

    err = esp_ota_end(handle);
    if (err != ESP_OK) {
        return refuse(req, STATUS_SPOILT, "ESP image validation failed. The bridge remains selected.\n");
    }
    /* What starts next has its own, sent trailing it, or reads Sonoff's. */
    if (!clear_wifi_sector()) {
        return refuse(req, STATUS_FAILED, "The Wi-Fi details did not clear. The bridge remains selected.\n");
    }
    err = esp_ota_set_boot_partition(s_peer);
    if (err != ESP_OK) {
        return refuse(req, STATUS_FAILED, "Image is valid, but selecting it failed. The bridge remains selected.\n");
    }
    ESP_LOGI(TAG, "uploaded into %s", s_peer->label);

    httpd_resp_set_type(req, "text/plain");
    httpd_resp_sendstr(req, "Upload verified. Rebooting into the new application...\n");
    xTaskCreate(delayed_restart, "restart", 2048, NULL, 5, NULL);
    return ESP_OK;
}

/* Where this helper's Wi-Fi sector is - the first past its own image - and
 * whether its slot has one there. */
static bool wifi_sector_at(uint32_t *at)
{
    *at = s_own_end;
    const uint32_t end = s_running->address + s_running->size;
    return s_own_end < end && end - s_own_end >= SECTOR;
}

/* The station details in this helper's Wi-Fi sector, where they check: never
 * logged, and the copy read cleared. */
static bool read_wifi_sector(wifi_config_t *sta)
{
    uint32_t at;
    if (!wifi_sector_at(&at) || esp_flash_read(NULL, s_read, at, SECTOR) != ESP_OK) {
        return false;
    }
    unsigned char digest[32];
    mbedtls_sha256(s_read, WIFI_DIGEST_AT, digest, 0);
    const uint8_t ssid_length = s_read[8], password_length = s_read[9];
    const bool found = memcmp(s_read, WIFI_MAGIC, strlen(WIFI_MAGIC)) == 0 && ssid_length >= 1 &&
                       ssid_length <= sizeof(sta->sta.ssid) && password_length <= sizeof(sta->sta.password) &&
                       memcmp(digest, s_read + WIFI_DIGEST_AT, sizeof(digest)) == 0;
    if (found) {
        memcpy(sta->sta.ssid, s_read + WIFI_SSID_AT, ssid_length);   /* 32 bytes may fill it, with no NUL */
        memcpy(sta->sta.password, s_read + WIFI_PASSWORD_AT, password_length);
    }
    memset(s_read, 0, sizeof(s_read));
    return found;
}

/* This helper's Wi-Fi sector erased - on SPI NOR flash an erase leaves
 * nothing of what was there - and read back clear: true once it is, or where
 * there is none.  The last thing before a restart of its own. */
static bool clear_wifi_sector(void)
{
    uint32_t at;
    if (!wifi_sector_at(&at) || sector_is(at, NULL)) {
        return true;
    }
    if (esp_flash_erase_region(NULL, at, SECTOR) != ESP_OK || !sector_is(at, NULL)) {
        ESP_LOGW(TAG, "Wi-Fi details at 0x%lx did not clear", (unsigned long)at);
        return false;
    }
    ESP_LOGI(TAG, "Wi-Fi details cleared at 0x%lx", (unsigned long)at);
    return true;
}

/* The stock firmware's saved station details, if it saved any.  Read-only,
 * before the backup: nvs_flash_init would tidy the stock NVS as it loads it -
 * a half-written entry erased, a page being freed finished, orphaned blob
 * data dropped (ESP-IDF 5.3's Storage::init) - so it is loaded from a copy of
 * its partition marked read-only, which makes every such write fail
 * (esp_partition_write, esp_partition_erase_range).  An NVS as its firmware
 * leaves it loads as ever; one that needs tidying is not read, and the helper
 * raises its own network. */
static bool read_stock_wifi(wifi_config_t *sta)
{
    static esp_partition_t stock;
    const esp_partition_t *found_nvs = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                                                ESP_PARTITION_SUBTYPE_DATA_NVS, NVS_DEFAULT_PART_NAME);
    if (found_nvs == NULL) {
        ESP_LOGW(TAG, "no stock NVS");
        return false;
    }
    stock = *found_nvs;
    stock.readonly = true;
    esp_err_t err = nvs_flash_init_partition_ptr(&stock);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "stock NVS not readable (%s)", esp_err_to_name(err));
        return false;
    }
    bool found = false;
    nvs_handle_t handle;
    if (nvs_open("nvs.net80211", NVS_READONLY, &handle) == ESP_OK) {
        struct {
            uint32_t len;
            uint8_t ssid[32];
        } ssid;
        char password[65];
        size_t ssid_size = sizeof(ssid), password_size = sizeof(password);
        if (nvs_get_blob(handle, "sta.ssid", &ssid, &ssid_size) == ESP_OK &&
            ssid_size == sizeof(ssid) && ssid.len > 0 && ssid.len <= 32 &&
            nvs_get_blob(handle, "sta.pswd", password, &password_size) == ESP_OK &&
            password_size <= sizeof(password)) {
            memcpy(sta->sta.ssid, ssid.ssid, ssid.len);
            password[sizeof(password) - 1] = 0;
            strlcpy((char *)sta->sta.password, password, sizeof(sta->sta.password));
            found = true;
        }
        memset(password, 0, sizeof(password));
        nvs_close(handle);
    }
    nvs_flash_deinit_partition(NVS_DEFAULT_PART_NAME);
    return found;
}

static void on_wifi_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    (void)arg;
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START && s_sta_trying) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        /* A leave of the helper's own (WIFI_REASON_ASSOC_LEAVE), Wi-Fi stopped
         * to change networks: its event may come once the next network is
         * being tried (home_network), and says nothing of that try. */
        const uint8_t reason = ((wifi_event_sta_disconnected_t *)data)->reason;
        s_sta_ip = 0;
        if (reason != WIFI_REASON_ASSOC_LEAVE) {
            s_sta_reason = reason;
        }
        if (s_sta_trying) {
            esp_wifi_connect();
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        s_sta_ip = ((ip_event_got_ip_t *)data)->ip_info.ip.addr;
        ESP_LOGI(TAG, "joined the home network: " IPSTR,
                 IP2STR(&((ip_event_got_ip_t *)data)->ip_info.ip));
    }
}

/* Wi-Fi started with the station on, its radio kept awake.  ESP-IDF's default
 * modem sleep has the station sleep between beacons, its frames held by the
 * router meanwhile; some routers do that badly, and long transfers - the
 * backup, Tasmota's upload - stall and are cut off.  The bridge runs on mains
 * for one conversion, so sleeping saves nothing. */
static esp_err_t start_station(void)
{
    esp_err_t err = esp_wifi_start();
    if (err == ESP_OK && esp_wifi_set_ps(WIFI_PS_NONE) != ESP_OK) {
        ESP_LOGW(TAG, "modem sleep stays on");  /* the bridge still works, as 4.4.6 did */
    }
    return err;
}

/* Raise the bridge's own network once the home network has given the bridge
 * no address for STA_WINDOW_MS - at start-up, or after losing it - so there
 * is always a way in.  On its own network, it tries the home network again
 * every HOME_RETRY_EVERY_MS while nobody is joined to it - a router back
 * after a restart is found again, and the run goes on there - and goes back
 * to its own if that fails.  Never both at once: on one radio, the joined
 * network dropped out while the bridge's own was up (v5). */
/* Each change of network is a restart of Wi-Fi, as at start-up: stopped, set,
 * started again, rather than the mode changed while it runs. */
static void own_network(void)
{
    s_sta_trying = false;
    esp_wifi_disconnect();
    esp_wifi_stop();
    esp_wifi_set_mode(WIFI_MODE_AP);
    esp_wifi_set_config(WIFI_IF_AP, &s_ap_config);
    esp_wifi_start();
    ESP_LOGI(TAG, "AP ready: %s", s_ap_config.ap.ssid);
}

static void home_network(wifi_config_t *details)
{
    esp_wifi_stop();
    s_sta_ip = 0;
    s_sta_reason = 0;
    s_sta_trying = true;  /* STA_START, as Wi-Fi starts, connects (on_wifi_event) */
    esp_wifi_set_mode(WIFI_MODE_STA);
    esp_wifi_set_config(WIFI_IF_STA, details);
    start_station();
}

/* Whether the home network gives an address within `ms`. */
static bool joined_within(uint32_t ms)
{
    for (uint32_t waited = 0; s_sta_ip == 0 && waited < ms; waited += 500) {
        vTaskDelay(pdMS_TO_TICKS(500));
    }
    return s_sta_ip != 0;
}

/* Wait `ms` on the bridge's own network, or less if Wi-Fi details are given. */
static void own_network_for(uint32_t ms)
{
    for (uint32_t waited = 0; !s_try_given && waited < ms; waited += 500) {
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

/* The Wi-Fi details given (POST /wifi) tried, once its answer has gone: kept
 * for the home network if they join, the details before kept otherwise, and
 * what came of it said by s_given.  True when joined. */
static bool try_given(void)
{
    vTaskDelay(pdMS_TO_TICKS(GIVEN_AFTER_MS));
    static wifi_config_t details;
    taskENTER_CRITICAL(&s_given_lock);
    details = s_given_config;
    memset(&s_given_config, 0, sizeof(s_given_config));
    s_try_given = false;
    taskEXIT_CRITICAL(&s_given_lock);
    ESP_LOGI(TAG, "trying the Wi-Fi details given");
    home_network(&details);
    if (joined_within(GIVEN_TRY_MS)) {
        s_before_config = s_sta_config;
        s_had_home = s_have_home;
        s_heard = false;
        s_given_unheard = true;
        s_sta_config = details;
        s_have_home = true;
        s_given = GIVEN_JOINED;
        memset(&details, 0, sizeof(details));
        ESP_LOGI(TAG, "joined with the Wi-Fi details given");
        return true;
    }
    memset(&details, 0, sizeof(details));
    const uint8_t reason = s_sta_reason;
    s_given = reason == WIFI_REASON_NO_AP_FOUND || reason == WIFI_REASON_NO_AP_FOUND_W_COMPATIBLE_SECURITY ||
              reason == WIFI_REASON_NO_AP_FOUND_IN_AUTHMODE_THRESHOLD || reason == WIFI_REASON_NO_AP_FOUND_IN_RSSI_THRESHOLD
                  ? GIVEN_NOT_FOUND
              : reason == WIFI_REASON_AUTH_FAIL || reason == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT ||
                reason == WIFI_REASON_HANDSHAKE_TIMEOUT || reason == WIFI_REASON_AUTH_EXPIRE ||
                reason == WIFI_REASON_MIC_FAILURE
                  ? GIVEN_REFUSED
              : reason == 0 ? GIVEN_NO_ADDRESS : GIVEN_FAILED;
    ESP_LOGW(TAG, "the Wi-Fi details given did not join (reason %u); the bridge's own again", reason);
    own_network();
    return false;
}

static void station_watch(void *unused)
{
    (void)unused;
    for (;;) {
        if (s_have_home) {
            TickType_t without = 0, unheard = 0;
            while (!s_try_given && without < pdMS_TO_TICKS(STA_WINDOW_MS) &&
                   !(s_given_unheard && unheard >= pdMS_TO_TICKS(GIVEN_UNHEARD_MS))) {
                vTaskDelay(pdMS_TO_TICKS(1000));
                without = s_sta_ip != 0 ? 0 : without + pdMS_TO_TICKS(1000);
                s_given_unheard = s_given_unheard && !s_heard;
                unheard += pdMS_TO_TICKS(1000);
            }
            if (s_try_given) {
                if (!try_given() && s_have_home) {
                    home_network(&s_sta_config);  /* the details before: as at start-up */
                }
                continue;
            }
            if (s_given_unheard) {
                s_given_unheard = false;
                s_sta_config = s_before_config;
                s_have_home = s_had_home;
                memset(&s_before_config, 0, sizeof(s_before_config));
                s_given = GIVEN_UNHEARD;
                ESP_LOGW(TAG, "nothing reached the bridge with the Wi-Fi details given; the bridge's own again");
            } else {
                ESP_LOGW(TAG, "no address on the home network; raising the bridge's own");
            }
            own_network();
        }
        for (;;) {
            own_network_for(HOME_RETRY_EVERY_MS);
            if (s_try_given) {
                if (try_given()) {
                    break;
                }
                continue;
            }
            wifi_sta_list_t joined = {0};
            if (!s_have_home || (esp_wifi_ap_get_sta_list(&joined) == ESP_OK && joined.num > 0)) {
                continue;  /* nothing to try, or someone is using the bridge's own network */
            }
            ESP_LOGI(TAG, "nobody on the bridge's own network; trying the home network again");
            home_network(&s_sta_config);
            if (joined_within(HOME_RETRY_FOR_MS)) {
                ESP_LOGI(TAG, "back on the home network; the bridge's own is down");
                break;  /* watch it again, as at start-up */
            }
            ESP_LOGW(TAG, "still no home network; the bridge's own again");
            own_network();
        }
    }
}

/* One form-encoded value (a page's form sends them so) decoded in place:
 * "+" a space, "%XX" a byte.  False for a "%" not followed by two hex digits. */
static bool form_decode(char *text)
{
    char *out = text;
    for (const char *in = text; *in; in++) {
        if (*in == '+') {
            *out++ = ' ';
        } else if (*in == '%') {
            if (!isxdigit((unsigned char)in[1]) || !isxdigit((unsigned char)in[2])) {
                return false;
            }
            const char digits[3] = {in[1], in[2], 0};
            const long byte = strtol(digits, NULL, 16);
            if (byte == 0) {
                return false;
            }
            *out++ = (char)byte;
            in += 2;
        } else {
            *out++ = *in;
        }
    }
    *out = 0;
    return true;
}

/* POST /wifi, form-encoded ssid= and password=, from the helper's page or the
 * computer: Wi-Fi details to join, tried at once (station_watch) once this
 * answer has gone, the bridge's own network down while they are.  Kept in
 * memory alone, and only once they join: a restart forgets them, and the
 * computer sends them again.  What came of it is on /status ("wifi given").
 * Neither the name nor the password is logged or sent back. */
static esp_err_t wifi_handler(httpd_req_t *req)
{
    static char body[GIVEN_BODY_MOST + 1];
    static char ssid[3 * 32 + 1], password[3 * 64 + 1];
    if (req->content_len <= 0 || req->content_len > GIVEN_BODY_MOST) {
        return refuse(req, STATUS_MALFORMED, "Wi-Fi details are ssid= and password=, form-encoded.\n");
    }
    size_t received = 0;
    while (received < req->content_len) {
        int got = httpd_req_recv(req, body + received, req->content_len - received);
        if (got <= 0) {
            return refuse(req, STATUS_CUT_OFF, "The details were cut off. Nothing was tried.\n");
        }
        received += (size_t)got;
    }
    body[received] = 0;
    password[0] = 0;
    const bool well_formed = httpd_query_key_value(body, "ssid", ssid, sizeof(ssid)) == ESP_OK &&
                             httpd_query_key_value(body, "password", password, sizeof(password)) != ESP_ERR_HTTPD_RESULT_TRUNC &&
                             form_decode(ssid) && form_decode(password);
    const size_t ssid_len = strlen(ssid), password_len = strlen(password);
    memset(body, 0, sizeof(body));
    if (!well_formed || ssid_len == 0 || ssid_len > 32 || (password_len > 0 && password_len < 8) || password_len > 64) {
        memset(password, 0, sizeof(password));
        return refuse(req, STATUS_MALFORMED, "A Wi-Fi name is 1 to 32 bytes, a password none or 8 to 64. "
                      "Nothing was tried.\n");
    }
    bool taken = false;
    taskENTER_CRITICAL(&s_given_lock);
    if (!s_try_given && s_given != GIVEN_TRYING) {
        memset(&s_given_config, 0, sizeof(s_given_config));
        memcpy(s_given_config.sta.ssid, ssid, ssid_len);
        memcpy(s_given_config.sta.password, password, password_len);
        s_given_config.sta.pmf_cfg.capable = true;
        s_given_config.sta.pmf_cfg.required = false;
        s_given = GIVEN_TRYING;
        s_try_given = taken = true;
    }
    taskEXIT_CRITICAL(&s_given_lock);
    memset(password, 0, sizeof(password));
    if (!taken) {
        return refuse(req, STATUS_UNAVAILABLE, "Details given earlier are being tried. Nothing was tried.\n");
    }
    char reply[200];
    snprintf(reply, sizeof(reply), "Trying them for %d s; the bridge's own network goes meanwhile. Joined, it "
             "stays on that network; if not, it comes back here, and /status says why.\n", GIVEN_TRY_MS / 1000);
    httpd_resp_set_status(req, STATUS_TRYING);
    httpd_resp_set_type(req, "text/plain");
    return httpd_resp_sendstr(req, reply);
}

static esp_err_t start_access_point(void)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    if (esp_netif_create_default_wifi_ap() == NULL) {
        return ESP_FAIL;
    }

    /* Named after the plug's own Wi-Fi MAC, on the home network and as its
     * own, as each firmware of the conversion is - and its own is open. */
    uint8_t mac[6];
    ESP_ERROR_CHECK(esp_read_mac(mac, ESP_MAC_WIFI_STA));
    char name[24];
    snprintf(name, sizeof(name), BRIDGE_NAME_FORMAT, mac[4], mac[5]);

    /* The station too, without the stock Wi-Fi: details may be given later. */
    esp_netif_t *sta_netif = esp_netif_create_default_wifi_sta();
    if (sta_netif == NULL) {
        return ESP_FAIL;
    }
    esp_netif_set_hostname(sta_netif, name);
    wifi_config_t station = {0};
    s_have_home = read_wifi_sector(&station) || read_stock_wifi(&station);

    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_wifi_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_wifi_event, NULL));

    wifi_config_t *config = &s_ap_config;
    snprintf((char *)config->ap.ssid, sizeof(config->ap.ssid), "%s", name);
    config->ap.ssid_len = strlen((char *)config->ap.ssid);
    config->ap.channel = 1;
    config->ap.max_connection = 2;
    config->ap.authmode = WIFI_AUTH_OPEN;

    if (s_have_home) {
        station.sta.pmf_cfg.capable = true;
        station.sta.pmf_cfg.required = false;
        s_sta_trying = true;
        s_sta_config = station;
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &station));
    } else {
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, config));
    }
    memset(&station, 0, sizeof(station));
    ESP_ERROR_CHECK(s_have_home ? start_station() : esp_wifi_start());
    if (s_have_home) {
        ESP_LOGI(TAG, "joining the home network; own network only if that fails");
    } else {
        ESP_LOGI(TAG, "AP ready: %s", config->ap.ssid);
    }
    xTaskCreate(station_watch, "sta_watch", 3072, NULL, 5, NULL);
    return ESP_OK;
}

/* Each connection made to the helper: one while it is on a home network
 * (never both at once) reached it there, which keeps the details given. */
static esp_err_t on_connection(httpd_handle_t server, int socket)
{
    (void)server;
    (void)socket;
    if (s_sta_ip != 0) {
        s_heard = true;
    }
    return ESP_OK;
}

static esp_err_t start_web_server(void)
{
    httpd_config_t config = HTTPD_DEFAULT_CONFIG();
    config.open_fn = on_connection;
    config.stack_size = 8192;
    config.recv_wait_timeout = 20;
    config.send_wait_timeout = 20;
    config.max_uri_handlers = 14;

    httpd_handle_t server = NULL;
    ESP_ERROR_CHECK(httpd_start(&server, &config));
    const httpd_uri_t root = {
        .uri = "/", .method = HTTP_GET, .handler = root_handler, .user_ctx = NULL,
    };
    const httpd_uri_t update = {
        .uri = "/update", .method = HTTP_POST, .handler = update_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &root));
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &update));
    const httpd_uri_t status = {
        .uri = "/status", .method = HTTP_GET, .handler = status_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &status));
    const httpd_uri_t wifi = {
        .uri = "/wifi", .method = HTTP_POST, .handler = wifi_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &wifi));
#ifdef BRIDGE_NVS_READOUT
    const httpd_uri_t nvs = {
        .uri = "/nvs", .method = HTTP_GET, .handler = nvs_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &nvs));
#endif
    const httpd_uri_t flash = {
        .uri = "/flash", .method = HTTP_GET, .handler = flash_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &flash));
    const httpd_uri_t efuse = {
        .uri = "/efuse", .method = HTTP_GET, .handler = efuse_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &efuse));
    const httpd_uri_t flash_sha256 = {
        .uri = "/flash-sha256", .method = HTTP_GET, .handler = flash_sha256_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &flash_sha256));
    const httpd_uri_t info = {
        .uri = "/info", .method = HTTP_GET, .handler = info_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &info));
    const httpd_uri_t write = {
        .uri = "/write", .method = HTTP_POST, .handler = write_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &write));
    const httpd_uri_t erase = {
        .uri = "/erase", .method = HTTP_POST, .handler = erase_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &erase));
    const httpd_uri_t restart = {
        .uri = "/restart", .method = HTTP_POST, .handler = restart_handler, .user_ctx = NULL,
    };
    ESP_ERROR_CHECK(httpd_register_uri_handler(server, &restart));
    return ESP_OK;
}

/* Where this helper's own image is (s_own_start, s_own_end), which no write
 * may reach: its slot's start, as long as its image, or the whole slot. */
static void own_image(void)
{
    s_own_start = s_running->address;
    s_own_end = s_running->address + s_running->size;
    const esp_partition_pos_t position = {.offset = s_running->address, .size = s_running->size};
    esp_image_metadata_t image;
    if (esp_image_verify(ESP_IMAGE_VERIFY_SILENT, &position, &image) == ESP_OK && image.image_len > 0) {
        s_own_end = s_own_start + (image.image_len + SECTOR - 1) / SECTOR * SECTOR;
    }
    ESP_LOGI(TAG, "own image: 0x%lx to 0x%lx", (unsigned long)s_own_start, (unsigned long)s_own_end);
}

void app_main(void)
{
    esp_log_level_set(TAG, ESP_LOG_INFO);
    register_later_table();

    /* Vendor OTA may leave a newly booted bridge pending verification.  Confirm
     * it before selecting another slot, otherwise the bootloader can later
     * classify this recovery image as aborted.  A non-pending image can return
     * an error here; that is harmless and must not prevent recovery startup. */
    esp_err_t err = esp_ota_mark_app_valid_cancel_rollback();
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "bridge confirmation returned %s", esp_err_to_name(err));
    }

    s_running = esp_ota_get_running_partition();
    if (s_running == NULL) {
        ESP_LOGE(TAG, "No running application partition; refusing to start");
        return;
    }
    own_image();
    if (flash_digest(table_in_use(), SECTOR, s_start_table) != ESP_OK) {
        s_start_table[0] = 0;  /* unreadable: no table read later counts as another */
    }
    s_peer = esp_ota_get_next_update_partition(NULL);
    if (s_peer == NULL || s_peer == s_running || s_peer->type != ESP_PARTITION_TYPE_APP) {
        /* Tasmota's table, say, with one app: nothing to fall back to, and
         * nothing to upload into, but still a helper to write through. */
        s_peer = NULL;
        ESP_LOGW(TAG, "no other app slot: no fallback, and no /update");
    }

    /* Make the peer the automatic fallback for the next power cycle.  When it
     * is no longer bootable - an upload into it was cut off part way, by a
     * power cut or the computer stopping - there is no fallback left to keep:
     * this bridge stays the one that starts, and carries on, so the upload
     * can be done again.  Refusing to start then would leave a plug only a
     * serial cable could recover. */
    err = s_peer != NULL ? esp_ota_set_boot_partition(s_peer) : ESP_OK;
    if (err == ESP_OK && s_peer != NULL) {
        ESP_LOGI(TAG, "power-cycle fallback selected: %s at 0x%08lx",
                 s_peer->label, (unsigned long)s_peer->address);
    } else if (err != ESP_OK) {
        ESP_LOGW(TAG, "peer %s is not bootable (%s) - an upload into it was cut off; "
                 "no fallback, carrying on so it can be uploaded again",
                 s_peer->label, esp_err_to_name(err));
    }

    ESP_ERROR_CHECK(start_access_point());
    ESP_ERROR_CHECK(start_web_server());
    ESP_LOGI(TAG, "open http://192.168.4.1/ on %s", s_ap_config.ap.ssid);
}
