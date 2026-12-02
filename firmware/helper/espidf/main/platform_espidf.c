/*
 * One-shot OTA bridge.
 *
 * The bridge is an ESP32-C3 application image intended for an OTA slot of a
 * device on its stock firmware. It does not contain or replace a bootloader or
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
 * there for STA_WINDOW_MS, at start-up or later.  v5 ran both at once, and on a device the joined network
 * dropped out for seconds at a time while the bridge's own was up.  Without
 * stock details it raises its own network at once, as before.
 *
 * 4.4.2: GET /flash streams the whole flash chip from address 0, GET
 * /flash-sha256 the SHA-256 of it worked out here, and GET /efuse the eFuse
 * read registers, all read-only, so the run keeps a backup of the stock device -
 * checked byte for byte against the chip - before Tasmota is written over its
 * Sonoff firmware.
 *
 * 4.4.3: starts even when the peer slot holds no bootable Sonoff firmware (an
 * upload into it cut off part way), so it can be uploaded again; on its own
 * network with nobody joined, tries the home one again every three minutes;
 * and its own network is open, where it was S60-OTA-Bridge-XXXX with a fixed
 * password.
 *
 * 4.4.4: named as the tool's every firmware a device runs part way through a
 * conversion is, on the home network and as its own: autoflash-recovery-XXXX,
 * the last two bytes of the device's Wi-Fi MAC (4.4.3's own network was
 * Sonoff-Setup-XXXX, and it joined the home one as s60-ota-bridge).  On its
 * own network, POST /tasmota-settings saves the template with no Wi-Fi in it
 * where 4.4.3 refused it: Tasmota then starts with the name the run gave it,
 * and makes its own network under that name, not Tasmota's default.
 *
 * 4.4.6: POST /restart starts the device again into the firmware chosen for the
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
 *
 * Split, still 5.0.0: the protocol, the same for every chip, is the core's
 * (../../core/helper_core.c), and this file what ESP-IDF gives it
 * (../../core/helper_platform.h): the flash, the partitions and OTA, Wi-Fi,
 * restarts and logging.  Its HTTP server is the core's own too
 * (../../core/helper_http_sockets.c), answering as esp_http_server did, which
 * the helper no longer links: /update and /efuse are this layer's routes in
 * its table.
 *
 * Still 5.0.0: where nvs.net80211 holds no Wi-Fi, the stock Wi-Fi is read
 * from the pair record of Sonoff's ais firmware (the MINIR4's, the
 * BASICR4's), read-only too: a real MINIR4 keeps it there alone, and 4.4.7
 * raised its own network on one.  And the station joins the strongest of the
 * home network's access points, every channel scanned: station_for.
 */

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "esp_chip_info.h"
#include "esp_err.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_mac.h"
#include "esp_netif.h"
#include "esp_ota_ops.h"
#include "esp_partition.h"
#include "esp_random.h"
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
#include "soc/efuse_reg.h"
#include "soc/gpio_periph.h"
#include "soc/gpio_reg.h"
#include "soc/io_mux_reg.h"
#include "soc/soc.h"
#include "soc/soc_caps.h"

#include "helper_http_sockets.h"
#include "helper_log.h"
#include "helper_platform.h"
#include "layout_espidf.h"

#define BRIDGE_MAX_IMAGE_SIZE 0x1f0000
_Static_assert(sizeof(esp_partition_info_t) == TABLE_ENTRY_SIZE, "a partition table's entry");

static const esp_partition_t *s_running;
static const esp_partition_t *s_peer;
static volatile bool s_sta_trying;
static volatile uint32_t s_sta_ip; /* network byte order; 0 until joined */
static volatile uint8_t s_sta_reason; /* the station's last disconnect reason */
/* The bridge's own network, raised only when the home network fails. */
static wifi_config_t s_ap_config;
static portMUX_TYPE s_lock = portMUX_INITIALIZER_UNLOCKED;
/* This helper's own image, which nothing may be written over: from the start
 * of the slot it runs from, as long as its image (the whole slot if that
 * cannot be read). */
static uint32_t s_own_start, s_own_end;

static const char INDEX_FALLBACK[] =
    "<p>The untouched stock slot is selected for the next power cycle.</p>";
static const char INDEX_NO_FALLBACK[] =
    "<p>The stock slot no longer holds firmware that can start: an upload into it "
    "was cut off. This bridge starts again after a power cycle; upload an image to carry on.</p>";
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

/* ---- the flash ---- */

bool plat_flash_size(uint32_t *size)
{
    return esp_flash_get_size(NULL, size) == ESP_OK;
}

bool plat_flash_read(uint32_t at, void *data, uint32_t length)
{
    return esp_flash_read(NULL, data, at, length) == ESP_OK;
}

bool plat_flash_erase(uint32_t at, uint32_t length)
{
    return esp_flash_erase_region(NULL, at, length) == ESP_OK;
}

bool plat_flash_write(uint32_t at, const void *data, uint32_t length)
{
    return esp_flash_write(NULL, data, at, length) == ESP_OK;
}

/* ---- the slots, and what starts next ---- */

/* The slot the device starts next, when it is not this bridge: read from otadata,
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

bool plat_has_fallback(void)
{
    return fallback_slot() != NULL;
}

void plat_wrote(void)
{
    s_fallback_known = false;
}

/* What POST /restart starts: the fallback; or, with no slot beside it and the
 * boot selection cleared, the factory app the bootloader then starts
 * (Tasmota's safeboot, plans.tasmota_under_helper writing it again under this
 * helper), where one verifies.  The partitions this helper knows are the
 * table's it started on. */
bool plat_next_start(const char **label, uint32_t *at)
{
    const esp_partition_t *next = fallback_slot();
    if (next == NULL && s_peer == NULL) {
        const esp_partition_t *boot = esp_ota_get_boot_partition();
        next = boot != NULL && boot->address != s_running->address && other_app_in(boot) ? boot : NULL;
    }
    if (next == NULL) {
        return false;
    }
    *label = next->label;
    *at = next->address;
    return true;
}

/* One link, the slot it runs from, as the core's (core_one_link_start_into);
 * and, there being two app slots here, not where the boot selection names the
 * other, holding a copy of this helper (POST /update of itself), which a
 * restart would start instead (layout_start_into). */
bool plat_start_into(uint32_t at, bool new_table, char *why, size_t room)
{
    const esp_partition_t *boot = esp_ota_get_boot_partition();
    const bool other = boot != NULL && boot->address != s_running->address && app_verifies(boot);
    return layout_start_into(at, new_table, other ? boot->label : NULL, other ? boot->address : 0, why, room);
}

const char *plat_page_fallback(void)
{
    return fallback_slot() != NULL ? INDEX_FALLBACK : INDEX_NO_FALLBACK;
}

const char *plat_page_form(void)
{
    return INDEX_FORM;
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
        log_error("no partition table at 0x8000, and 0x%x could not be read", LATER_TABLE_OFFSET);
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
        log_error("no partition table at 0x8000, nor a whole one at 0x%x", LATER_TABLE_OFFSET);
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
            log_error("partition %s from 0x%x not taken: %s", label, LATER_TABLE_OFFSET, esp_err_to_name(err));
            return;
        }
    }
    s_later_table = true;
    log_info("partition table read from 0x%x: %u entries", LATER_TABLE_OFFSET, (unsigned)count);
}

/* Where the device's partition table is now: TABLE_AT once a table is there,
 * else, on a device started with its table at 0xC000, there.  A write names
 * the table it was planned for, checked against this one; the table's copy to
 * TABLE_AT, its bytes the same, changes nothing a write names. */
uint32_t plat_table_at(void)
{
    uint16_t magic = 0xFFFF;
    if (s_later_table && (esp_flash_read(NULL, &magic, TABLE_AT, sizeof(magic)) != ESP_OK ||
                          magic != ESP_PARTITION_MAGIC)) {
        return LATER_TABLE_OFFSET;
    }
    return TABLE_AT;
}

/* ---- what may be written where ---- */

void plat_own_image(uint32_t *start, uint32_t *end)
{
    *start = s_own_start;
    *end = s_own_end;
}

/* The rest of the slot it runs from, past its image: its Wi-Fi sector and the
 * run's record (tools/autoflash/run_record.py) go there. */
bool plat_tail(uint32_t *start, uint32_t *end)
{
    *start = s_own_end;
    *end = s_running->address + s_running->size;
    return true;
}

/* The first sector past its own image, where its slot has one there. */
bool plat_wifi_sector(uint32_t *at)
{
    *at = s_own_end;
    const uint32_t end = s_running->address + s_running->size;
    return s_own_end < end && end - s_own_end >= SECTOR;
}

/* The run's record (tools/autoflash/run_record.py), past its image, its Wi-Fi
 * sector and one more: POST /update of this helper into its other slot
 * erases up to a sector more than it is sent, its image and Wi-Fi sector
 * (esp_ota_begin), so the computer writes the record there first, two
 * sectors past where the image will end (routes/espressif/helper.py's
 * RECORD_PAST_IMAGE, a test keeping both alike).  Sonoff's own update erases
 * the slot whole as it installs the helper, and a move's upload of it from
 * ESPHome erases up to the next 64 KiB past its image, an earlier run's
 * record with it (docs/espressif-research.md); from Tasmota there is none
 * there.  A record found there is one the computer wrote complete as that
 * run's helper left: its history, carried on by no run.  Not at the slot's
 * end: on ota_1 that is the Sonoff identity's sector and, once Tasmota's
 * table is in, Tasmota's filesystem. */
#define RECORD_PAST_IMAGE (2 * SECTOR)

bool plat_record_at(uint32_t *at)
{
    *at = s_own_end + RECORD_PAST_IMAGE;
    const uint32_t end = s_running->address + s_running->size;
    return *at <= end && end - *at >= RUN_RECORD_SIZE;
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

/* Only a write from TABLE_END on makes this helper the next start: below it,
 * the bootloader or a table, whatever starts next starts on what is
 * written. */
bool plat_before_write(uint32_t at)
{
    return at < TABLE_END || pin_self();
}

/* ---- what it says of itself ---- */

/* The eFuse read registers, little-endian words in register order: on an
 * ESP32-C3 EFUSE_RD_WR_DIS_REG to EFUSE_RD_SYS_PART2_DATA7_REG, on a classic
 * ESP32 its four blocks' (flashmap.py reads either).  Reading them does not
 * program anything. */
static int efuse_handler(hp_req *req)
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
            memcpy(core_buffer + length, &word, sizeof(word));
            length += sizeof(word);
        }
    }
#else
    for (uint32_t reg = EFUSE_RD_WR_DIS_REG; reg <= EFUSE_RD_SYS_PART2_DATA7_REG; reg += 4) {
        uint32_t word = REG_READ(reg);
        memcpy(core_buffer + length, &word, sizeof(word));
        length += sizeof(word);
    }
#endif
    hp_type(req, "application/octet-stream");
    hp_header(req, "Cache-Control", "no-store");
    return hp_send(req, core_buffer, length);
}

#ifdef BRIDGE_NVS_READOUT
/* Research build only: stream the stock NVS partition exactly as it is, so the
 * host can see where the stock firmware keeps its Wi-Fi details.  Read-only:
 * nothing here writes flash, and NVS is never initialised. */
static int nvs_handler(hp_req *req)
{
    const esp_partition_t *nvs = esp_partition_find_first(
        ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_DATA_NVS, NULL);
    if (nvs == NULL) {
        hp_status(req, "404 Not Found");
        return hp_send(req, "No NVS partition.\n", strlen("No NVS partition.\n"));
    }
    hp_type(req, "application/octet-stream");
    hp_header(req, "Cache-Control", "no-store");
    for (size_t offset = 0; offset < nvs->size; offset += sizeof(core_buffer)) {
        size_t length = nvs->size - offset < sizeof(core_buffer)
                            ? nvs->size - offset
                            : sizeof(core_buffer);
        if (esp_partition_read(nvs, offset, core_buffer, length) != ESP_OK ||
            hp_chunk(req, core_buffer, length) != 0) {
            return -1;
        }
    }
    return hp_chunk(req, NULL, 0);
}
#endif

/* The pins the chip reaches its flash through, always busy: their levels say
 * nothing about the board. */
#if CONFIG_IDF_TARGET_ESP32
#define FLASH_PINS (0x3FULL << 6)
#else
#define FLASH_PINS (0x3FULL << 12)
#endif

/* Each pin's level as the chip's input register has it.  Nothing is set: a pin
 * whose input is off reads 0 whatever is on it, so it is named, not read -
 * turning its input on would be changing how the device's board is set up. */
static void info_gpio(info_t *info)
{
    uint64_t levels = REG_READ(GPIO_IN_REG);
#if SOC_GPIO_PIN_COUNT > 32
    levels |= (uint64_t)REG_READ(GPIO_IN1_REG) << 32;
#endif
    uint64_t input_off = 0;
    core_info_add(info, "gpio levels:");
    for (int pin = 0; pin < SOC_GPIO_PIN_COUNT; pin++) {
        const uint64_t bit = 1ULL << pin;
        if (!(bit & (uint64_t)SOC_GPIO_VALID_GPIO_MASK) || (bit & FLASH_PINS)) {
            continue;
        }
        if (REG_READ(GPIO_PIN_MUX_REG[pin]) & FUN_IE) {
            core_info_add(info, " %d=%d", pin, (int)((levels >> pin) & 1));
        } else {
            input_off |= bit;
        }
    }
    core_info_add(info, "\ngpio input off:");
    for (int pin = 0; pin < SOC_GPIO_PIN_COUNT; pin++) {
        if (input_off & (1ULL << pin)) {
            core_info_add(info, " %d", pin);
        }
    }
    core_info_add(info, "\n");
}

/* The chip and its flash, for /info.  Read-only: nothing here writes flash or
 * sets a pin, and no Wi-Fi details, MAC or other identity are in it.  PSRAM
 * on a chip of its own could only be found by talking to it, which drives
 * pins a board without one may use for something else, so this build does
 * not set PSRAM up and only the package's is reported. */
void plat_info_chip(info_t *info)
{
    esp_chip_info_t chip;
    esp_chip_info(&chip);
    core_info_add(info, "chip: " CONFIG_IDF_TARGET "\nchip revision: %d.%d\ncores: %d\n",
                  chip.revision / 100, chip.revision % 100, chip.cores);
    core_info_add(info, "embedded flash: %s\n", chip.features & CHIP_FEATURE_EMB_FLASH ? "yes" : "no");

    uint32_t id = 0, size = 0;
    if (esp_flash_read_id(NULL, &id) == ESP_OK) {
        core_info_add(info, "flash id: %06lx\n", (unsigned long)id);
    } else {
        core_info_add(info, "flash id: not readable\n");
    }
    if (esp_flash_get_size(NULL, &size) == ESP_OK) {
        core_info_add(info, "flash size: %lu\n", (unsigned long)size); /* as GET /flash reads it */
    }
    if (esp_flash_get_physical_size(NULL, &size) == ESP_OK) {
        core_info_add(info, "flash chip size: %lu\n", (unsigned long)size);
    } else {
        core_info_add(info, "flash chip size: not known from its id\n");
    }

#if SOC_SPIRAM_SUPPORTED
    core_info_add(info, "psram in the package: %s\npsram on its own chip: not looked for\n",
                  chip.features & CHIP_FEATURE_EMB_PSRAM ? "yes" : "no");
#else
    core_info_add(info, "psram: none, this chip cannot have it\n");
#endif

    core_info_add(info, "bootloader: 0x%x\n", BOOTLOADER_AT);
}

/* The slots, and the pins' levels, for /info. */
void plat_info_slots(info_t *info)
{
    core_info_add(info, "running slot: %s at 0x%lx, 0x%lx bytes\n", s_running->label,
                  (unsigned long)s_running->address, (unsigned long)s_running->size);
    const esp_partition_t *next = fallback_slot();
    if (next != NULL) {
        core_info_add(info, "fallback slot: %s at 0x%lx, 0x%lx bytes\n", next->label,
                      (unsigned long)next->address, (unsigned long)next->size);
    } else {
        core_info_add(info, "fallback slot: none\n");
    }
    info_gpio(info);
}

/* ---- POST /update: an app image into the other slot ---- */

static int upload(hp_req *req);

/* Before an upload on such a device, its table's whole sector copied to
 * TABLE_AT, where everything the tool installs looks for it - Tasmota, ESPHome
 * and their bootloader - so that the firmware uploaded starts.  Sonoff's
 * bootloader and firmware read only 0xC000, left as it is, so the device
 * starts as before whatever happens here.  Written as any table is
 * (core_put_sectors): its first entry last, and read back.  The ESPHome
 * route, which sends no upload, has the computer write the same copy (POST
 * /write of the table at TABLE_AT, as plans.bootloader plans it). */
static esp_err_t copy_later_table(void)
{
    static uint8_t table[SECTOR];
    esp_err_t err = esp_flash_read(NULL, table, LATER_TABLE_OFFSET, sizeof(table));
    if (err == ESP_OK &&
        (core_put_sectors(TABLE_AT, table, sizeof(table)) < 0 || !core_reads_back(TABLE_AT, table, sizeof(table)))) {
        err = ESP_ERR_INVALID_CRC;
    }
    if (err == ESP_OK) {
        log_info("partition table at 0x%x also at 0x%x", LATER_TABLE_OFFSET, TABLE_AT);
    }
    return err;
}

static int update_handler(hp_req *req)
{
    if (s_later_table) {
        esp_err_t err = copy_later_table();
        if (err != ESP_OK) {
            log_error("partition table not copied to 0x%x: %s", TABLE_AT, esp_err_to_name(err));
            return core_refuse(req, STATUS_FAILED,
                               "Could not copy the partition table to 0x8000. Nothing was erased.\n");
        }
    }
    if (s_peer == NULL) {
        return core_refuse(req, STATUS_UNSAFE,
                           "This table has no other app slot to upload into. Nothing was erased.\n");
    }
    return upload(req);
}

static int upload(hp_req *req)
{
    hp_req *answer = req;
    const size_t content_len = hp_body_length(req);
    if (content_len == 0 || content_len > BRIDGE_MAX_IMAGE_SIZE || content_len > s_peer->size) {
        return core_refuse(answer, STATUS_MALFORMED, "Invalid or oversized image. Nothing was erased.\n");
    }

    /* If power is lost after peer erasure begins, reboot this bridge. */
    s_fallback_known = false;
    esp_err_t err = esp_ota_set_boot_partition(s_running);
    if (err != ESP_OK) {
        return core_refuse(answer, STATUS_FAILED, "Could not pin the bridge as recovery image. Nothing was erased.\n");
    }

    esp_ota_handle_t handle = 0;
    err = esp_ota_begin(s_peer, content_len, &handle);
    if (err != ESP_OK) {
        return core_refuse(answer, STATUS_FAILED, "Could not begin OTA. The bridge remains selected.\n");
    }
    log_info("uploading 0x%x into %s", (unsigned)content_len, s_peer->label);

    int remaining = (int)content_len;
    int quiet = 0;
    while (remaining > 0) {
        int wanted = remaining < (int)sizeof(core_buffer)
                         ? remaining
                         : (int)sizeof(core_buffer);
        int received = hp_recv(req, core_buffer, wanted);
        if (received == HP_TIMEOUT && ++quiet < UPLOAD_QUIET_TIMEOUTS) {
            continue;
        }
        if (received > 0) {
            quiet = 0;
        }
        if (received <= 0) {
            esp_ota_abort(handle);
            return core_refuse(answer, STATUS_CUT_OFF, "Upload interrupted. Reconnect to the bridge and retry.\n");
        }
        err = esp_ota_write(handle, core_buffer, received);
        if (err != ESP_OK) {
            esp_ota_abort(handle);
            return core_refuse(answer, STATUS_FAILED, "Flash write failed. Reconnect to the bridge and retry.\n");
        }
        remaining -= received;
    }

    err = esp_ota_end(handle);
    if (err != ESP_OK) {
        return core_refuse(answer, STATUS_SPOILT, "ESP image validation failed. The bridge remains selected.\n");
    }
    /* What starts next has its own, sent trailing it, or reads Sonoff's. */
    if (!core_clear_wifi_sector()) {
        return core_refuse(answer, STATUS_FAILED, "The Wi-Fi details did not clear. The bridge remains selected.\n");
    }
    err = esp_ota_set_boot_partition(s_peer);
    if (err != ESP_OK) {
        return core_refuse(answer, STATUS_FAILED,
                           "Image is valid, but selecting it failed. The bridge remains selected.\n");
    }
    log_info("uploaded into %s", s_peer->label);

    static const char verified[] = "Upload verified. Rebooting into the new application...\n";
    hp_type(req, "text/plain");
    hp_send(req, verified, strlen(verified));
    core_restart_soon();
    return 0;
}

/* ---- Wi-Fi ---- */

/* The stock firmware's saved station details, if it saved any.  Read-only,
 * before the backup: nvs_flash_init would tidy the stock NVS as it loads it -
 * a half-written entry erased, a page being freed finished, orphaned blob
 * data dropped (ESP-IDF 5.3's Storage::init) - so it is loaded from a copy of
 * its partition marked read-only, which makes every such write fail
 * (esp_partition_write, esp_partition_erase_range).  An NVS as its firmware
 * leaves it loads as ever; one that needs tidying is not read, and the helper
 * raises its own network. */
bool plat_stock_wifi(wifi_details_t *details)
{
    static esp_partition_t stock;
    const esp_partition_t *found_nvs = esp_partition_find_first(ESP_PARTITION_TYPE_DATA,
                                                                ESP_PARTITION_SUBTYPE_DATA_NVS, NVS_DEFAULT_PART_NAME);
    if (found_nvs == NULL) {
        log_warn("no stock NVS");
        return false;
    }
    stock = *found_nvs;
    stock.readonly = true;
    esp_err_t err = nvs_flash_init_partition_ptr(&stock);
    if (err != ESP_OK) {
        log_warn("stock NVS not readable (%s)", esp_err_to_name(err));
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
        /* A 64-character password, which may fill its field, kept whole
         * (core_wifi_details), as the pair record's is. */
        found = nvs_get_blob(handle, "sta.ssid", &ssid, &ssid_size) == ESP_OK && ssid_size == sizeof(ssid) &&
                ssid.len <= sizeof(ssid.ssid) &&
                nvs_get_blob(handle, "sta.pswd", password, &password_size) == ESP_OK &&
                password_size <= sizeof(password) &&
                core_wifi_details(details, ssid.ssid, ssid.len, password, strnlen(password, password_size));
        memset(password, 0, sizeof(password));
        nvs_close(handle);
    }
    /* Sonoff's ais firmware keeps its Wi-Fi in its pair record instead
     * (layout_ais_pair_wifi). */
    if (!found && nvs_open("pair", NVS_READONLY, &handle) == ESP_OK) {
        uint8_t record[AIS_PAIR_MOST];
        size_t size = sizeof(record);
        found = nvs_get_blob(handle, "info", record, &size) == ESP_OK && layout_ais_pair_wifi(record, size, details);
        memset(record, 0, sizeof(record));
        nvs_close(handle);
        if (found) {
            log_info("stock Wi-Fi read from the ais pair record");
        }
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
         * being tried (plat_wifi_home), and says nothing of that try. */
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
        core_joined(((ip_event_got_ip_t *)data)->ip_info.ip.addr);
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
        log_warn("modem sleep stays on"); /* the bridge still works, as 4.4.6 did */
    }
    return err;
}

/* The station's configuration for `home`, protected management frames taken
 * where the network offers them.  Every channel scanned and the strongest of
 * the network's access points joined: ESP-IDF's default fast scan joins the
 * first it hears, which in a home with several can be a far one, too weak to
 * carry a conversion.  Kept static, out of the calling task's stack, and
 * cleared once Wi-Fi has its own copy. */
static wifi_config_t s_station;

static wifi_config_t *station_for(const wifi_details_t *home)
{
    memset(&s_station, 0, sizeof(s_station));
    memcpy(s_station.sta.ssid, home->ssid, sizeof(s_station.sta.ssid));
    memcpy(s_station.sta.password, home->password, sizeof(s_station.sta.password));
    s_station.sta.pmf_cfg.capable = true;
    s_station.sta.pmf_cfg.required = false;
    s_station.sta.scan_method = WIFI_ALL_CHANNEL_SCAN;
    s_station.sta.sort_method = WIFI_CONNECT_AP_BY_SIGNAL;
    return &s_station;
}

void plat_mac(uint8_t mac[6])
{
    ESP_ERROR_CHECK(esp_read_mac(mac, ESP_MAC_WIFI_STA));
}

void plat_wifi_init(const char *name)
{
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    if (esp_netif_create_default_wifi_ap() == NULL) {
        ESP_ERROR_CHECK(ESP_FAIL);
    }
    /* The station too, without the stock Wi-Fi: details may be given later. */
    esp_netif_t *sta_netif = esp_netif_create_default_wifi_sta();
    if (sta_netif == NULL) {
        ESP_ERROR_CHECK(ESP_FAIL);
    }
    esp_netif_set_hostname(sta_netif, name);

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
}

void plat_wifi_start(const wifi_details_t *home)
{
    if (home != NULL) {
        s_sta_trying = true;
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, station_for(home)));
        memset(&s_station, 0, sizeof(s_station));
        ESP_ERROR_CHECK(start_station());
    } else {
        ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_AP));
        ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_AP, &s_ap_config));
        ESP_ERROR_CHECK(esp_wifi_start());
    }
}

void plat_wifi_own(void)
{
    s_sta_trying = false;
    esp_wifi_disconnect();
    esp_wifi_stop();
    esp_wifi_set_mode(WIFI_MODE_AP);
    esp_wifi_set_config(WIFI_IF_AP, &s_ap_config);
    esp_wifi_start();
}

void plat_wifi_home(const wifi_details_t *home)
{
    esp_wifi_stop();
    s_sta_ip = 0;
    s_sta_reason = 0;
    s_sta_trying = true; /* STA_START, as Wi-Fi starts, connects (on_wifi_event) */
    esp_wifi_set_mode(WIFI_MODE_STA);
    esp_wifi_set_config(WIFI_IF_STA, station_for(home));
    memset(&s_station, 0, sizeof(s_station));
    start_station();
}

uint32_t plat_wifi_ip(void)
{
    return s_sta_ip;
}

bool plat_wifi_trying(void)
{
    return s_sta_trying;
}

uint8_t plat_wifi_reason(void)
{
    return s_sta_reason;
}

join_failure_t plat_wifi_failure(uint8_t reason)
{
    if (reason == WIFI_REASON_NO_AP_FOUND || reason == WIFI_REASON_NO_AP_FOUND_W_COMPATIBLE_SECURITY ||
        reason == WIFI_REASON_NO_AP_FOUND_IN_AUTHMODE_THRESHOLD || reason == WIFI_REASON_NO_AP_FOUND_IN_RSSI_THRESHOLD) {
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
    wifi_sta_list_t joined = {0};
    return esp_wifi_ap_get_sta_list(&joined) == ESP_OK && joined.num > 0;
}

/* ESP-IDF's auth modes as the core says them; the enterprise ones, WAPI's and
 * OWE's unknown, as no firmware the computer installs is given those.  WPA3's
 * EXT_PSK modes (SAE with the longer hash, or both) are WPA3 alone too: no
 * WPA2 beside them. */
static wifi_security_t security_of(wifi_auth_mode_t mode)
{
    switch (mode) {
    case WIFI_AUTH_OPEN: return SECURITY_OPEN;
    case WIFI_AUTH_WEP: return SECURITY_WEP;
    case WIFI_AUTH_WPA_PSK: return SECURITY_WPA;
    case WIFI_AUTH_WPA2_PSK:
    case WIFI_AUTH_WPA_WPA2_PSK: return SECURITY_WPA2;
    case WIFI_AUTH_WPA2_WPA3_PSK: return SECURITY_WPA2_WPA3;
    case WIFI_AUTH_WPA3_PSK:
    case WIFI_AUTH_WPA3_EXT_PSK:
    case WIFI_AUTH_WPA3_EXT_PSK_MIXED_MODE: return SECURITY_WPA3;
    default: return SECURITY_UNKNOWN;
    }
}

/* What a scan finds, kept static, out of the calling task's small stack. */
static wifi_ap_record_t s_scanned[8];

/* A blocking scan for the name.  Not joined, the station's try is stopped
 * first: a scan is refused while it connects.  Joined, it scans beside the
 * link, which stays up.  ESP-IDF's scan records have no MFPR, and no public
 * call gives a scanned access point's RSN element, so a network requiring
 * protected management frames reads as its auth mode says, WPA2 or
 * WPA2/WPA3 (helper_platform.h allows it: this helper and every final on an
 * ESP32 or ESP32-C3 join one). */
int plat_wifi_scan(const wifi_details_t *network, wifi_security_t *found, int most)
{
    if (s_sta_ip == 0) {
        s_sta_trying = false;
        esp_wifi_disconnect();
    }
    uint8_t ssid[sizeof(network->ssid) + 1] = {0};
    memcpy(ssid, network->ssid, sizeof(network->ssid));
    const wifi_scan_config_t config = {.ssid = ssid};
    uint16_t count = sizeof(s_scanned) / sizeof(s_scanned[0]);
    if (esp_wifi_scan_start(&config, true) != ESP_OK || esp_wifi_scan_get_ap_records(&count, s_scanned) != ESP_OK) {
        return 0;
    }
    int kept = 0;
    for (uint16_t i = 0; i < count && kept < most; i++) {
        found[kept++] = security_of(s_scanned[i].authmode);
    }
    return kept;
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

void plat_lock(void)
{
    taskENTER_CRITICAL(&s_lock);
}

void plat_unlock(void)
{
    taskEXIT_CRITICAL(&s_lock);
}

bool plat_task(const char *name, uint32_t stack, void (*run)(void *unused))
{
    return xTaskCreate(run, name, stack, NULL, 5, NULL) == pdPASS;
}

void plat_restart(void)
{
    esp_restart();
}

/* ---- the HTTP server: the core's own ---- */

/* The core's routes, then this platform's own: /update and /efuse (and
 * the research build's /nvs). */
static hp_route s_routes[16];

static esp_err_t start_web_server(void)
{
    if (core_route_count + 3 > sizeof(s_routes) / sizeof(s_routes[0])) {
        log_error("%u routes: more than the server's table holds", (unsigned)core_route_count + 3);
        return ESP_FAIL;
    }
    size_t count = 0;
    for (size_t i = 0; i < core_route_count; i++) {
        s_routes[count++] = core_routes[i];
    }
    s_routes[count++] = (hp_route){"/update", true, update_handler};
    s_routes[count++] = (hp_route){"/efuse", false, efuse_handler};
#ifdef BRIDGE_NVS_READOUT
    s_routes[count++] = (hp_route){"/nvs", false, nvs_handler};
#endif
    return hs_start(s_routes, count, 80) ? ESP_OK : ESP_FAIL;
}

/* ---- start ---- */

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
    log_info("own image: 0x%lx to 0x%lx", (unsigned long)s_own_start, (unsigned long)s_own_end);
}

/* What started the chip, as esp_reset_reason says it, for the log: so a
 * restart nobody asked for says what it was. */
static const char *reset_reason(esp_reset_reason_t reason)
{
    switch (reason) {
    case ESP_RST_POWERON: return "power on";
    case ESP_RST_EXT: return "external reset";
    case ESP_RST_SW: return "a restart of its own";
    case ESP_RST_PANIC: return "a panic";
    case ESP_RST_INT_WDT: return "the interrupt watchdog";
    case ESP_RST_TASK_WDT: return "the task watchdog";
    case ESP_RST_WDT: return "another watchdog";
    case ESP_RST_DEEPSLEEP: return "deep sleep";
    case ESP_RST_BROWNOUT: return "a brownout";
    case ESP_RST_SDIO: return "SDIO";
    default: return "unknown";
    }
}

void app_main(void)
{
    esp_log_level_set(LOG_TAG, ESP_LOG_INFO);
    const esp_reset_reason_t reason = esp_reset_reason();
    log_info("started by %s (reset reason %d)", reset_reason(reason), (int)reason);
    register_later_table();

    /* Vendor OTA may leave a newly booted bridge pending verification.  Confirm
     * it before selecting another slot, otherwise the bootloader can later
     * classify this recovery image as aborted.  A non-pending image can return
     * an error here; that is harmless and must not prevent recovery startup. */
    esp_err_t err = esp_ota_mark_app_valid_cancel_rollback();
    if (err != ESP_OK) {
        log_warn("bridge confirmation returned %s", esp_err_to_name(err));
    }

    s_running = esp_ota_get_running_partition();
    if (s_running == NULL) {
        log_error("No running application partition; refusing to start");
        return;
    }
    own_image();
    s_peer = esp_ota_get_next_update_partition(NULL);
    if (s_peer == NULL || s_peer == s_running || s_peer->type != ESP_PARTITION_TYPE_APP) {
        /* Tasmota's table, say, with one app: nothing to fall back to, and
         * nothing to upload into, but still a helper to write through. */
        s_peer = NULL;
        log_warn("no other app slot: no fallback, and no /update");
    }

    /* Make the peer the automatic fallback for the next power cycle.  When it
     * is no longer bootable - an upload into it was cut off part way, by a
     * power cut or the computer stopping - there is no fallback left to keep:
     * this bridge stays the one that starts, and carries on, so the upload
     * can be done again.  Refusing to start then would leave a device only a
     * serial cable could recover. */
    err = s_peer != NULL ? esp_ota_set_boot_partition(s_peer) : ESP_OK;
    if (err == ESP_OK && s_peer != NULL) {
        log_info("power-cycle fallback selected: %s at 0x%08lx",
                 s_peer->label, (unsigned long)s_peer->address);
    } else if (err != ESP_OK) {
        log_warn("peer %s is not bootable (%s) - an upload into it was cut off; "
                 "no fallback, carrying on so it can be uploaded again",
                 s_peer->label, esp_err_to_name(err));
    }

    core_start();
    ESP_ERROR_CHECK(start_web_server());
    log_info("open http://192.168.4.1/ on %s", s_ap_config.ap.ssid);
}
