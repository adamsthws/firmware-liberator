/*
 * What a BK7238 device's layout asks of the helper's core
 * (helper_platform.h), on the Beken SDK's 4 MB table (layout_libretiny.h).
 * Nothing of LibreTiny's or the SDK's, so the host tests try it as built.
 *
 * Where it differs from ESP-IDF's (espidf/main/), and why:
 * - **Only the download slot is written.**  The stock bootloader installs
 *   whatever whole RBL it finds there, on any start, and nothing else ever
 *   needs writing: the bootloader and the app (this helper, run in place) are
 *   never touched, nor the device's stores above the slot.  Nothing below the
 *   helper keeps a write off them - LibreTiny lifts the flash's protection
 *   for every write - so these rules are all that does.
 * - **The table is the bootloader's FAL table**, the sector holding it named
 *   by every write: it says where the bootloader installs from, as an
 *   Espressif partition table says where its bootloader starts from.  A
 *   device whose bootloader installs from anywhere but the slot this helper
 *   writes, or keeps its app anywhere but where this helper runs from, is
 *   written nothing.
 * - **No boot selection**, so nothing is pinned before a write: a plan
 *   writes the slot's first sector, the RBL's header, last, and until it is
 *   whole the bootloader installs nothing and this helper starts again.  The
 *   header's 96 bytes go in after the rest of its sector, so a power cut in
 *   that sector leaves no header rather than part of one.
 * - **No Wi-Fi sector.**  Every firmware that sends this helper (Sonoff's)
 *   leaves its Wi-Fi in its own store, which the helper reads; no move sends
 *   it trailing details.
 * - **The run's record is the slot's last sectors**, past every image it
 *   takes, and stays as the helper leaves, written complete by the computer
 *   first: Sonoff's updater keeps whatever lies past the file it writes
 *   into the slot, so a later helper finds it there, as the run's history.
 */

#include <stdio.h>
#include <string.h>

#include "helper_platform.h"
#include "layout_libretiny.h"

static uint32_t s_crc_table[256];

uint32_t layout_crc32(uint32_t crc, const void *data, size_t length)
{
    if (s_crc_table[1] == 0) {
        for (uint32_t n = 0; n < 256; n++) {
            uint32_t c = n;
            for (int bit = 0; bit < 8; bit++) {
                c = c & 1 ? 0xEDB88320 ^ (c >> 1) : c >> 1;
            }
            s_crc_table[n] = c;
        }
    }
    const uint8_t *byte = data;
    crc = ~crc;
    for (size_t i = 0; i < length; i++) {
        crc = s_crc_table[(crc ^ byte[i]) & 0xFF] ^ (crc >> 8);
    }
    return ~crc;
}

static uint32_t le32(const uint8_t *at)
{
    return (uint32_t)at[0] | (uint32_t)at[1] << 8 | (uint32_t)at[2] << 16 | (uint32_t)at[3] << 24;
}

/* ---- the bootloader's FAL table ---- */

static bool s_table_read;
/* The sector its entries are in, and whether its download entry is the slot
 * this helper writes and its app entry the partition this helper runs from,
 * every entry in that one sector. */
static uint32_t s_table_at;
static bool s_table_ours;
static uint32_t s_download_at, s_download_length;
/* The app entry, as the table has it: on the striped device, in its bytes. */
static bool s_app_found, s_app_striped;
static uint32_t s_app_at, s_app_length;

/* Where a byte of the bootloader's own (striped) space is in the flash. */
static uint32_t physical(uint32_t logical)
{
    return logical / STRIPE * STRIPED + logical % STRIPE;
}

static bool download_ours(void)
{
    return s_download_at == DOWNLOAD_AT && s_download_length == DOWNLOAD_END - DOWNLOAD_AT;
}

/* Whether the app entry is the partition this helper runs from, as the
 * known table has it: from APP_AT, ending at or before the download slot, so
 * the bootloader never installs over the slot it installs from.  Its length
 * held first, so the end's sum cannot wrap. */
static bool app_ours(void)
{
    return s_app_found && s_app_striped && physical(s_app_at) == APP_AT && s_app_length <= DOWNLOAD_AT &&
           physical(s_app_at + s_app_length) <= DOWNLOAD_AT;
}

/* Its entries found, each starting in one striped block, read with the two
 * after it: 96 bytes of the bootloader's own, enough for any entry
 * starting in the first 32. */
static void read_table(void)
{
    if (s_table_read) {
        return;
    }
    s_table_read = true;
    uint8_t blocks[3 * STRIPED], logical[3 * STRIPE];
    bool found = false, one_sector = true;
    for (uint32_t block = 0; (block + 3) * STRIPED <= BOOTLOADER_END; block++) {
        if (!plat_flash_read(block * STRIPED, blocks, sizeof(blocks))) {
            return;
        }
        for (int i = 0; i < 3; i++) {
            memcpy(logical + i * STRIPE, blocks + i * STRIPED, STRIPE);
        }
        for (uint32_t offset = 0; offset < STRIPE; offset++) {
            const uint8_t *entry = logical + offset;
            if (memcmp(entry, "01PE", 4) != 0 || layout_crc32(0, entry, FAL_CRC_AT) != le32(entry + FAL_CRC_AT)) {
                continue;
            }
            const uint32_t at = block * STRIPE + offset;
            const uint32_t first = physical(at) / SECTOR * SECTOR, last = physical(at + FAL_ENTRY - 1) / SECTOR * SECTOR;
            if (!found) {
                s_table_at = first;
            }
            one_sector = one_sector && first == s_table_at && last == s_table_at;
            found = true;
            if (strncmp((const char *)entry + FAL_NAME_AT, "download", FAL_DEVICE_AT - FAL_NAME_AT) == 0) {
                s_download_at = le32(entry + FAL_OFFSET_AT);
                s_download_length = le32(entry + FAL_LENGTH_AT);
            }
            if (strncmp((const char *)entry + FAL_NAME_AT, "app", FAL_DEVICE_AT - FAL_NAME_AT) == 0) {
                s_app_found = true;
                s_app_striped = strncmp((const char *)entry + FAL_DEVICE_AT, FAL_STRIPED_DEVICE,
                                        FAL_OFFSET_AT - FAL_DEVICE_AT) == 0;
                s_app_at = le32(entry + FAL_OFFSET_AT);
                s_app_length = le32(entry + FAL_LENGTH_AT);
            }
        }
    }
    s_table_ours = found && one_sector && download_ours() && app_ours();
}

uint32_t plat_table_at(void)
{
    read_table();
    return s_table_at;
}

/* ---- what may be written where ---- */

void plat_own_image(uint32_t *start, uint32_t *end)
{
    *start = APP_AT;
    *end = APP_END;
}

bool plat_tail(uint32_t *start, uint32_t *end)
{
    *start = RECORD_AT;
    *end = DOWNLOAD_END;
    return true;
}

bool plat_wifi_sector(uint32_t *at)
{
    *at = 0;
    return false;
}

bool plat_record_at(uint32_t *at)
{
    *at = RECORD_AT;
    return true;
}

bool plat_may_write(uint32_t at, uint32_t length, bool whole, char *why, size_t room)
{
    (void)whole;
    read_table();
    if (!s_table_ours && download_ours() && !app_ours()) {
        snprintf(why, room, "This device's bootloader puts its app elsewhere than 0x%x to 0x%x, in front of the "
                 "download slot, where this helper runs from. Nothing was written.\n", APP_AT, DOWNLOAD_AT);
        return false;
    }
    if (!s_table_ours) {
        snprintf(why, room, "This device's bootloader installs from 0x%lx+0x%lx, not the download slot at 0x%x+0x%x "
                 "this helper writes. Nothing was written.\n", (unsigned long)s_download_at,
                 (unsigned long)s_download_length, DOWNLOAD_AT, DOWNLOAD_END - DOWNLOAD_AT);
        return false;
    }
    if (at < DOWNLOAD_AT || at >= DOWNLOAD_END || length > DOWNLOAD_END - at) {
        snprintf(why, room, "A write is inside the download slot, 0x%x to 0x%x, which the bootloader installs from: "
                 "nothing else is ever written. Nothing was written.\n", DOWNLOAD_AT, DOWNLOAD_END);
        return false;
    }
    return true;
}

uint32_t plat_erase_from(void)
{
    return DOWNLOAD_AT;
}

uint32_t plat_write_last(uint32_t at)
{
    return at == DOWNLOAD_AT ? RBL_HEADER : 0;
}

/* Nothing the device starts on is written: the slot's header, erased, only
 * makes this helper start again. */
bool plat_vital(uint32_t at)
{
    (void)at;
    return false;
}

bool plat_before_write(uint32_t at)
{
    (void)at;
    return true;
}

/* ---- what starts next ---- */

/* Whether the slot holds a whole RBL - its header's CRC-32 and its body's
 * good, named "app", ending before the record - and how long it is: what
 * the bootloader installs at the next start, its CRCs being the checks it
 * makes before writing anything.  Worked out again only after a write. */
static bool s_slot_known, s_slot_whole;
static uint32_t s_slot_length;

static bool whole_rbl(void)
{
    if (s_slot_known) {
        return s_slot_whole;
    }
    s_slot_known = true;
    s_slot_whole = false;
    uint8_t header[RBL_HEADER];
    if (!plat_flash_read(DOWNLOAD_AT, header, sizeof(header))) {
        return false;
    }
    const uint32_t body = le32(header + RBL_BODY_SIZE_AT);
    if (memcmp(header, "RBL\0", 4) != 0 || layout_crc32(0, header, RBL_HEADER_CRC_AT) != le32(header + RBL_HEADER_CRC_AT) ||
        strncmp((const char *)header + RBL_NAME_AT, "app", 16) != 0 || body == 0 ||
        body > RECORD_AT - DOWNLOAD_AT - RBL_HEADER) {
        return false;
    }
    static uint8_t chunk[512];
    uint32_t crc = 0;
    for (uint32_t offset = 0; offset < body; offset += sizeof(chunk)) {
        const uint32_t length = body - offset < sizeof(chunk) ? body - offset : sizeof(chunk);
        if (!plat_flash_read(DOWNLOAD_AT + RBL_HEADER + offset, chunk, length)) {
            return false;
        }
        crc = layout_crc32(crc, chunk, length);
        if (offset % 0x10000 == 0) {
            plat_yield();
        }
    }
    s_slot_whole = crc == le32(header + RBL_BODY_CRC_AT);
    s_slot_length = RBL_HEADER + body;
    return s_slot_whole;
}

void plat_wrote(void)
{
    s_slot_known = false;
}

bool plat_has_fallback(void)
{
    return whole_rbl();
}

bool plat_next_start(const char **label, uint32_t *at)
{
    if (!whole_rbl()) {
        return false;
    }
    *label = "download";
    *at = DOWNLOAD_AT;
    return true;
}

/* ---- what it says ---- */

const char *plat_page_fallback(void)
{
    return whole_rbl() ? "<p>The download slot holds a whole update: the bootloader installs it at the next start.</p>"
                       : "<p>Nothing whole waits in the download slot: this helper starts again after a power "
                         "cycle.</p>";
}

/* The app partition it runs from, the slot it writes, and what that holds:
 * a whole RBL is the start that would follow. */
void plat_info_slots(info_t *info)
{
    core_info_add(info, "running slot: app at 0x%x, 0x%x bytes\n", APP_AT, APP_END - APP_AT);
    core_info_add(info, "download slot: download at 0x%x, 0x%x bytes\n", DOWNLOAD_AT, DOWNLOAD_END - DOWNLOAD_AT);
    if (whole_rbl()) {
        core_info_add(info, "fallback slot: download at 0x%x, 0x%lx bytes\n", DOWNLOAD_AT, (unsigned long)s_slot_length);
    } else {
        core_info_add(info, "fallback slot: none\n");
    }
}
