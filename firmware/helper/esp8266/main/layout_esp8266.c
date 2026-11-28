/*
 * What an ESP8266 Sonoff's layout asks of the helper's core
 * (helper_platform.h), on its stock boot.bin and a 1 MB flash
 * (layout_esp8266.h).  Nothing of the RTOS SDK's, so the host tests try it as
 * built (tests/repo/helper_core/esp8266_tests.c).
 *
 * Where it differs from the other families', and why:
 * - **Three links, one source.**  user1 and user2, where Sonoff's own
 *   updater writes, and a high link above full Tasmota's end; each build
 *   knows the link it runs from (layout_running) and the high link's place.
 * - **boot.bin's boot parameter chooses what starts**, kept twice with a
 *   flag sector choosing the live copy.  A plan writes the other copy and
 *   then the flag, its first word last, so a cut leaves the old choice or the
 *   new one, never a torn one; the live copy is never written.  Before a
 *   write over what is not this helper's own, the parameter is set to start
 *   this link, falling back to it too (the pin), so a power cut part way
 *   starts this helper again.
 * - **The table is sector 0**, boot.bin or, once the conversion writes it,
 *   eboot: what the chip's ROM starts, which decides how everything else
 *   starts.  It is written only whole.
 * - **Under eboot** (Tasmota's or ESPHome's loader, the way back) the
 *   helper runs at 0x1000, which is all eboot starts: nothing to pin.
 */

#include <stdio.h>
#include <string.h>

#include "helper_log.h"
#include "helper_platform.h"
#include "layout_esp8266.h"

uint32_t layout_running = LINK_USER1;

static uint32_t le24(const uint8_t *at)
{
    return (uint32_t)at[0] | (uint32_t)at[1] << 8 | (uint32_t)at[2] << 16;
}

static uint32_t le32(const uint8_t *at)
{
    return le24(at) | (uint32_t)at[3] << 24;
}

/* ---- the boot parameter ---- */

/* The parameter's form, by the version boot.bin keeps in it (byte 1's low
 * five bits, as the SDK reads it): boot_v1.2's (2, or 0x1f as
 * the SDK also writes), the slot in byte 0's low nibble and nothing else; or
 * that of the versions the probe was run on (3 to 7, esp8266_boot.py's
 * PROBE_TESTED), with enhanced mode.  Any other is one whose reading is not
 * known, and nothing is read from it or written to it. */
typedef enum { FORM_UNKNOWN, FORM_V12, FORM_BASE } boot_form_t;

static boot_form_t boot_form(const uint8_t p[BOOT_HEADER])
{
    const uint8_t version = p[1] & 0x1F;
    if (version == 2 || version == 0x1F) {
        return FORM_V12;
    }
    return version >= 3 && version <= 7 ? FORM_BASE : FORM_UNKNOWN;
}

uint32_t layout_boot_start(const uint8_t p[BOOT_HEADER])
{
    const boot_form_t form = boot_form(p);
    if (form == FORM_V12) {
        const uint8_t slot = p[0] & 0x0F;
        return slot == 0 ? LINK_USER1 : slot == 1 ? LINK_USER2 : 0;
    }
    if (form != FORM_BASE) {
        return 0;
    }
    const bool status = (p[0] & 0x04) != 0;
    if ((p[1] & 0x80) == 0) {
        return le24(p + (status ? 5 : 2));
    }
    /* Normal mode, as the SDK's esp_get_updated_partition_table_addr reads
     * it: usr_bin 1 starts user1 unless boot_status is set; any other starts
     * user1 if it is, and, with neither, only version 4 starts user1. */
    const bool user1 = (p[0] & 0x03) == 1 ? !status : status || (p[1] & 0x1F) == 4;
    return user1 ? LINK_USER1 : LINK_USER2;
}

bool layout_boot_enhanced(uint8_t p[BOOT_HEADER], uint32_t start, uint32_t back)
{
    if (boot_form(p) != FORM_BASE) {
        return false; /* boot_v1.2 has no enhanced mode: it refuses the parameter */
    }
    p[0] |= 0x04;
    p[1] &= 0x7F;
    for (int i = 0; i < 3; i++) {
        p[2 + i] = (uint8_t)(back >> (8 * i));
        p[5 + i] = (uint8_t)(start >> (8 * i));
    }
    return true;
}

bool layout_boot_normal(uint8_t p[BOOT_HEADER], bool user2)
{
    const boot_form_t form = boot_form(p);
    if (form == FORM_V12) {
        p[0] = (uint8_t)((p[0] & 0xF0) | (user2 ? 1 : 0));
        return true;
    }
    if (form != FORM_BASE) {
        return false;
    }
    p[0] = (uint8_t)((p[0] & ~0x07) | (user2 ? 5 : 4));
    p[1] |= 0x80;
    return true;
}

/* The live copy's place and its first bytes. */
static bool live_params(uint32_t *at, uint8_t header[BOOT_HEADER])
{
    uint8_t flag[4];
    if (!plat_flash_read(PARAMS_FLAG, flag, sizeof(flag))) {
        return false;
    }
    *at = flag[0] == 0 ? PARAMS_A : PARAMS_B;
    return plat_flash_read(*at, header, BOOT_HEADER);
}

/* The parameter changed by `change`, as a plan changes it: the live copy
 * read whole, its first bytes changed, written to the other copy and read
 * back, then the flag sector naming that copy, its first word last
 * (plat_write_last); `done` logged once it is.  Nothing written where it
 * already says so, nor where `change` does not know the parameter's version.
 * The sector is the core's buffer, which nothing else holds while a write is
 * prepared. */
static bool set_params(bool (*change)(uint8_t *, uint32_t, uint32_t), uint32_t a, uint32_t b, const char *done)
{
    _Static_assert(sizeof(core_buffer) >= SECTOR, "a parameter sector fits the core's buffer");
    uint8_t *const sector = (uint8_t *)core_buffer;
    uint32_t live;
    uint8_t header[BOOT_HEADER];
    if (!live_params(&live, header) || !plat_flash_read(live, sector, SECTOR)) {
        return false;
    }
    if (!change(sector, a, b)) {
        log_warn("the boot parameter is of version %u, whose reading this helper does not know: left as it is",
                 (unsigned)(header[1] & 0x1F));
        return false;
    }
    if (memcmp(sector, header, BOOT_HEADER) == 0) {
        return true;
    }
    const uint32_t other = live == PARAMS_A ? PARAMS_B : PARAMS_A;
    if (core_put_sectors(other, sector, SECTOR) < 0 || !core_reads_back(other, sector, SECTOR)) {
        return false;
    }
    memset(sector, 0xFF, SECTOR);
    memset(sector, 0, 4);
    sector[0] = other == PARAMS_A ? 0 : 1;
    const bool written = core_put_sectors(PARAMS_FLAG, sector, SECTOR) >= 0 &&
                         core_reads_back(PARAMS_FLAG, sector, SECTOR);
    plat_wrote();
    if (written) {
        log_info("%s", done);
    }
    return written;
}

static bool change_enhanced(uint8_t *p, uint32_t start, uint32_t back)
{
    return layout_boot_enhanced(p, start, back);
}

static bool change_normal(uint8_t *p, uint32_t user2, uint32_t unused)
{
    (void)unused;
    return layout_boot_normal(p, user2 != 0);
}

/* ---- sector 0, and the images the links hold ---- */

loader_t layout_loader(void)
{
    uint8_t head[8];
    if (!plat_flash_read(0, head, sizeof(head)) || head[0] != IMAGE_E9) {
        return LOADER_NONE;
    }
    return le32(head + 4) >= EBOOT_ENTRY_FROM ? LOADER_EBOOT : LOADER_BOOT_BIN;
}

static uint32_t s_crc_table[256];

static uint32_t crc32_update(uint32_t crc, const uint8_t *data, size_t length)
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
    crc = ~crc;
    for (size_t i = 0; i < length; i++) {
        crc = s_crc_table[(crc ^ data[i]) & 0xFF] ^ (crc >> 8);
    }
    return ~crc;
}

/* An ESP-IDF app description's magic, and where its project name is in it
 * (the SDK's esp_app_desc_t, esp_app_format.h). */
#define APP_DESC_MAGIC 0xABCD5432
#define APP_DESC_PROJECT_AT 48
#define HELPER_PROJECT "helper"

/* Whether `at` holds a whole ea image: ea 04, its e9 part's segments walked
 * to its end, and the last word the CRC-32 the SDK's tools seal it with
 * (esp8266_image.sealed); and whether it is this helper, by its app
 * description's project name. */
bool layout_whole_ea(uint32_t at, bool *helper)
{
    *helper = false;
    uint8_t head[16];
    if (at < SECTOR || at >= RECORD_AT || !plat_flash_read(at, head, sizeof(head)) || head[0] != IMAGE_EA ||
        head[1] != 0x04) {
        return false;
    }
    const uint32_t irom = le32(head + 12), limit = RECORD_AT - at;
    if (irom > limit) {
        return false;
    }
    uint8_t e9[8];
    uint32_t cursor = 16 + irom;
    if (!plat_flash_read(at + cursor, e9, sizeof(e9)) || e9[0] != IMAGE_E9) {
        return false;
    }
    cursor += 8;
    for (int segment = 0; segment < e9[1]; segment++) {
        uint8_t header[8];
        if (cursor + 8 > limit || !plat_flash_read(at + cursor, header, sizeof(header))) {
            return false;
        }
        const uint32_t length = le32(header + 4);
        if (length > limit - cursor - 8) {
            return false;
        }
        cursor += 8 + length;
    }
    cursor = (cursor + 16) & ~15u; /* the checksum byte ends a 16-byte line */
    if (cursor + 4 > limit) {
        return false;
    }
    /* Read through for the seal, the app description looked for on the way:
     * its magic on a word, its project name 48 bytes on.  The RTOS SDK puts
     * it at the start of the image's read-only data (esp8266.project.ld.in),
     * which the IROM block holds after the code. */
    static uint8_t chunk[512 + APP_DESC_PROJECT_AT + sizeof(HELPER_PROJECT)];
    const uint32_t step = 512;
    uint32_t crc = 0;
    for (uint32_t offset = 0; offset < cursor; offset += step) {
        const uint32_t length = cursor - offset < step ? cursor - offset : step;
        /* What is left of the IROM block from here, at most the chunk. */
        uint32_t ahead = 16 + irom > offset ? 16 + irom - offset : 0;
        if (ahead > sizeof(chunk)) {
            ahead = sizeof(chunk);
        }
        if (!plat_flash_read(at + offset, chunk, length > ahead ? length : ahead)) {
            return false;
        }
        crc = crc32_update(crc, chunk, length);
        for (uint32_t word = 0; !*helper && offset + word + 4 <= 16 + irom && word < length; word += 4) {
            *helper = le32(chunk + word) == APP_DESC_MAGIC && word + APP_DESC_PROJECT_AT + sizeof(HELPER_PROJECT) <= ahead &&
                      memcmp(chunk + word + APP_DESC_PROJECT_AT, HELPER_PROJECT, sizeof(HELPER_PROJECT)) == 0;
        }
        if (offset % 0x10000 == 0) {
            plat_yield();
        }
    }
    uint8_t trailer[4];
    if (!plat_flash_read(at + cursor, trailer, sizeof(trailer)) ||
        le32(trailer) != (crc & 0x80000000 ? crc ^ 0xFFFFFFFF : crc + 1)) {
        *helper = false;
        return false;
    }
    return true;
}

/* ---- the core's layout calls ---- */

uint32_t plat_table_at(void)
{
    return 0;
}

/* Where this helper reads the network it joins first, and clears it as it
 * leaves: in the tail (WIFI_SECTOR_AT), where a move between links writes it;
 * started by eboot, the first sector past its own image, where a move sends
 * it trailing the image as Tasmota or ESPHome takes it as an update
 * (helper_protocol.with_wifi), as on every other family - that upload lands
 * from 0x1000 alone, the tail out of its reach (layout_startup). */
static uint32_t s_wifi_at = WIFI_SECTOR_AT;

/* A link's own image: the high one's up to the run's record, a user link's
 * LINK_MOST long - but started by eboot, only up to its Wi-Fi sector, the
 * sector past its e9 image (layout_startup).  The way back to Sonoff's
 * firmware writes the backup from there on (tools/autoflash/routes/esp8266/
 * sonoff.py, restore_ranges), that sector among it, so no password is left
 * there should a power cut end the run before its restart clears it. */
static uint32_t own_end(uint32_t link)
{
    if (link == LINK_HIGH) {
        return RECORD_AT;
    }
    return s_wifi_at != WIFI_SECTOR_AT ? s_wifi_at : link + LINK_MOST;
}

void plat_own_image(uint32_t *start, uint32_t *end)
{
    *start = layout_running;
    *end = own_end(layout_running);
}

bool plat_tail(uint32_t *start, uint32_t *end)
{
    *start = RECORD_AT;
    *end = TAIL_END;
    return true;
}

bool plat_wifi_sector(uint32_t *at)
{
    *at = s_wifi_at;
    return true;
}

bool plat_record_at(uint32_t *at)
{
    *at = RECORD_AT;
    return true;
}

bool plat_may_write(uint32_t at, uint32_t length, bool whole, char *why, size_t room)
{
    if (at < SECTOR && !(at == 0 && whole && length == SECTOR)) {
        snprintf(why, room, "Sector 0, the bootloader, is written whole, one sector at 0. Nothing was written.\n");
        return false;
    }
    if (at + length > PARAMS_A) {
        uint32_t live;
        uint8_t header[BOOT_HEADER];
        if (!whole || length != SECTOR || at % SECTOR != 0 || !live_params(&live, header) || at == live) {
            snprintf(why, room, "The SDK's parameters are written a sector at a time, whole, never the copy the "
                     "flag names live. Nothing was written.\n");
            return false;
        }
    }
    return true;
}

uint32_t plat_erase_from(void)
{
    return SECTOR;
}

uint32_t plat_write_last(uint32_t at)
{
    return at == 0 ? BOOT_HEADER : at == PARAMS_FLAG ? 4 : 0;
}

bool plat_vital(uint32_t at)
{
    return at < SECTOR || at >= PARAMS_A;
}

/* Sector 0 and the parameters are what starts next, as a plan writes them;
 * anything else, this link pinned first where something else would start
 * (under eboot nothing else does: it starts 0x1000 alone).  A user link is
 * pinned in normal mode, as Sonoff's updater leaves it, which every boot.bin
 * reads; the high link in enhanced mode, falling back to itself: it is
 * reached only by the probe, on a boot.bin the probe found reads that mode.
 * Never on a parameter whose version is not known (set_params). */
bool plat_before_write(uint32_t at)
{
    if (at < SECTOR || at >= PARAMS_A || layout_loader() != LOADER_BOOT_BIN) {
        return true;
    }
    static char done[48];
    snprintf(done, sizeof(done), "pinned 0x%lx as the next start", (unsigned long)layout_running);
    if (layout_running == LINK_USER1 || layout_running == LINK_USER2) {
        return set_params(change_normal, layout_running == LINK_USER2, 0, done);
    }
    return set_params(change_enhanced, layout_running, layout_running, done);
}

/* What starts next, worked out again only after a write. */
static bool s_known, s_fallback;
static uint32_t s_fallback_at;

static void work_out(void)
{
    if (s_known) {
        return;
    }
    s_known = true;
    s_fallback = false;
    uint32_t live;
    uint8_t header[BOOT_HEADER];
    bool helper = false;
    if (layout_loader() != LOADER_BOOT_BIN || !live_params(&live, header)) {
        return;
    }
    const uint32_t start = layout_boot_start(header);
    s_fallback = start != layout_running && layout_whole_ea(start, &helper) && !helper;
    s_fallback_at = s_fallback ? start : 0;
}

void plat_wrote(void)
{
    s_known = false;
}

bool plat_has_fallback(void)
{
    work_out();
    return s_fallback;
}

static const char *link_name(uint32_t at)
{
    return at == LINK_USER1 ? "user1" : at == LINK_USER2 ? "user2" : at == LINK_HIGH ? "high" : "an image";
}

bool plat_next_start(const char **label, uint32_t *at)
{
    if (!plat_has_fallback()) {
        return false;
    }
    *label = link_name(s_fallback_at);
    *at = s_fallback_at;
    return true;
}

/* restart?into=`at`: one of this helper's links, sector 0 boot.bin (on any
 * table: the way back writes it under eboot), the parameters starting `at`,
 * and `at` holding this helper whole. */
bool layout_start_into(uint32_t at, bool new_table, char *why, size_t room)
{
    (void)new_table;
    if (at != LINK_USER1 && at != LINK_USER2 && at != LINK_HIGH) {
        snprintf(why, room, "0x%08lx is none of this helper's links (user1 0x%x, user2 0x%x, high 0x%x): not "
                 "restarting.\n", (unsigned long)at, LINK_USER1, LINK_USER2, LINK_HIGH);
        return false;
    }
    if (layout_loader() != LOADER_BOOT_BIN) {
        snprintf(why, room, "Sector 0 is not boot.bin, which alone starts a link by address: not restarting.\n");
        return false;
    }
    uint32_t live;
    uint8_t header[BOOT_HEADER];
    if (!live_params(&live, header) || layout_boot_start(header) != at) {
        snprintf(why, room, "The boot parameter does not start 0x%08lx: not restarting.\n", (unsigned long)at);
        return false;
    }
    bool helper = false;
    if (!layout_whole_ea(at, &helper) || !helper) {
        snprintf(why, room, "0x%08lx does not hold this helper whole: not restarting.\n", (unsigned long)at);
        return false;
    }
    return true;
}

/* The end of the e9 image at `at`, as esptool ends one: its header, its
 * segments, then the checksum byte ending a 16-byte line; 0 where it is no
 * whole e9 image before `limit`. */
uint32_t layout_e9_end(uint32_t at, uint32_t limit)
{
    uint8_t head[8];
    if (!plat_flash_read(at, head, sizeof(head)) || head[0] != IMAGE_E9) {
        return 0;
    }
    uint32_t cursor = 8;
    for (int segment = 0; segment < head[1]; segment++) {
        uint8_t header[8];
        if (at + cursor + 8 > limit || !plat_flash_read(at + cursor, header, sizeof(header))) {
            return 0;
        }
        const uint32_t length = le32(header + 4);
        if (length > limit - at - cursor - 8) {
            return 0;
        }
        cursor += 8 + length;
    }
    cursor = (cursor + 16) & ~15u;
    return at + cursor <= limit ? at + cursor : 0;
}

void layout_startup(void)
{
    if (layout_loader() == LOADER_EBOOT && layout_running == LINK_USER1) {
        const uint32_t end = layout_e9_end(LINK_USER1, LINK_USER1 + LINK_MOST - SECTOR);
        if (end != 0) {
            s_wifi_at = (end + SECTOR - 1) & ~(uint32_t)(SECTOR - 1);
        }
        return;
    }
    if (layout_loader() != LOADER_BOOT_BIN || (layout_running != LINK_USER1 && layout_running != LINK_USER2)) {
        return;
    }
    uint32_t live;
    uint8_t header[BOOT_HEADER];
    if (!live_params(&live, header) || layout_boot_start(header) != layout_running) {
        return;
    }
    const uint32_t stock = layout_running == LINK_USER1 ? LINK_USER2 : LINK_USER1;
    bool helper = false;
    if (!layout_whole_ea(stock, &helper) || helper) {
        return;
    }
    static char done[64];
    snprintf(done, sizeof(done), "Sonoff's firmware in %s starts after a power cycle", link_name(stock));
    set_params(change_normal, stock == LINK_USER2, 0, done);
}

bool layout_stock_wifi(wifi_details_t *details)
{
#if HELPER_STOCK
    /* Stock's slot is the other user link, whole, Sonoff's. */
    if (layout_running != LINK_USER1 && layout_running != LINK_USER2) {
        return false;
    }
    const uint32_t stock = layout_running == LINK_USER1 ? LINK_USER2 : LINK_USER1;
    bool helper = false;
    return layout_whole_ea(stock, &helper) && !helper &&
           stock_wifi_from(STOCK_SETTINGS_AT, stock, STOCK_SLOT_LIMIT, details);
#else
    (void)details;
    return false; /* the high link: its Wi-Fi sector carries the network */
#endif
}

/* ---- what it says ---- */

const char *plat_page_fallback(void)
{
    return plat_has_fallback() ? "<p>Sonoff's firmware starts after a power cycle.</p>"
                               : "<p>This helper starts again after a power cycle.</p>";
}

void plat_info_slots(info_t *info)
{
    core_info_add(info, "running slot: %s at 0x%lx\n", link_name(layout_running), (unsigned long)layout_running);
    core_info_add(info, "links: user1 0x%x, user2 0x%x, high 0x%x\n", LINK_USER1, LINK_USER2, LINK_HIGH);
    if (plat_has_fallback()) {
        core_info_add(info, "fallback slot: %s at 0x%lx\n", link_name(s_fallback_at), (unsigned long)s_fallback_at);
    } else {
        core_info_add(info, "fallback slot: none\n");
    }
    uint32_t live;
    uint8_t header[BOOT_HEADER];
    if (layout_loader() == LOADER_BOOT_BIN && live_params(&live, header)) {
        if (boot_form(header) == FORM_UNKNOWN) {
            core_info_add(info, "boot: version %u, not read\n", (unsigned)(header[1] & 0x1F));
        } else if (boot_form(header) == FORM_BASE && (header[1] & 0x80) == 0) {
            core_info_add(info, "boot: enhanced 0x%lx, back 0x%lx\n", (unsigned long)layout_boot_start(header),
                          (unsigned long)le24(header + 2));
        } else {
            core_info_add(info, "boot: normal 0x%lx\n", (unsigned long)layout_boot_start(header));
        }
    }
}

/* ---- a network's security, from its beacon ---- */

#define ELEMENT_RSN 48
#define ELEMENT_VENDOR 221
#define CAPABILITY_PRIVACY 0x0010
#define RSN_MFP_REQUIRED 0x0040

/* Whether the element at `at`, cut off by the end of what was heard, is one
 * that says a network is protected: an RSN element, or a vendor element
 * whose heard bytes may be WPA's (00:50:F2, type 1). */
static bool cut_protection(const uint8_t *at, size_t heard)
{
    if (at[0] == ELEMENT_RSN) {
        return true;
    }
    if (at[0] != ELEMENT_VENDOR) {
        return false;
    }
    const size_t body = heard > 2 ? heard - 2 : 0;
    return body == 0 || memcmp(at + 2, "\x00\x50\xf2\x01", body < 4 ? body : 4) == 0;
}

wifi_security_t layout_security(const uint8_t *elements, size_t length, uint16_t capabilities, bool cut)
{
    bool wpa = false;
    size_t at = 0;
    for (; at + 2 <= length && at + 2 + elements[at + 1] <= length; at += 2 + elements[at + 1]) {
        const uint8_t id = elements[at], size = elements[at + 1];
        const uint8_t *body = elements + at + 2;
        if (id == ELEMENT_VENDOR && size >= 4 && memcmp(body, "\x00\x50\xf2\x01", 4) == 0) {
            wpa = true;
        }
        if (id != ELEMENT_RSN || size < 2) {
            continue;
        }
        /* version, group cipher, pairwise ciphers, key managements, then the
         * capabilities */
        size_t cursor = 2 + 4;
        if (cursor + 2 > size) {
            return SECURITY_UNKNOWN;
        }
        cursor += 2 + 4 * (size_t)(body[cursor] | body[cursor + 1] << 8);
        if (cursor + 2 > size) {
            return SECURITY_UNKNOWN;
        }
        const size_t managements = (size_t)(body[cursor] | body[cursor + 1] << 8);
        cursor += 2;
        bool psk = false, sae = false;
        for (size_t i = 0; i < managements && cursor + 4 <= size; i++, cursor += 4) {
            if (memcmp(body + cursor, "\x00\x0f\xac", 3) != 0) {
                continue;
            }
            const uint8_t type = body[cursor + 3];
            psk = psk || type == 2 || type == 4 || type == 6; /* PSK, FT-PSK, PSK-SHA256 */
            sae = sae || type == 8 || type == 9;              /* SAE, FT-SAE */
        }
        const uint16_t rsn_caps = cursor + 2 <= size ? (uint16_t)(body[cursor] | body[cursor + 1] << 8) : 0;
        const bool required = (rsn_caps & RSN_MFP_REQUIRED) != 0;
        /* Offering SAE and requiring protected management frames, it takes
         * no station without them, as it takes none without SAE: WPA3 to
         * one that has neither.  PSK alone, requiring them, is a kind of its
         * own: no ESP8266 firmware joins it. */
        if (sae && (!psk || required)) {
            return SECURITY_WPA3;
        }
        if (sae) {
            return SECURITY_WPA2_WPA3;
        }
        if (psk && required) {
            return LAYOUT_SECURITY_WPA2_PMF;
        }
        return psk ? SECURITY_WPA2 : SECURITY_UNKNOWN;
    }
    /* No RSN element whole in what was heard.  The privacy bit, in the fixed
     * fields and so always heard, is set for WEP, any WPA, RSN or OWE, and
     * OSEN (802.11-2020 9.4.1.4; hostapd's hostapd_own_capab_info), so clear
     * it means open - unless an RSN or WPA element starts and is cut off,
     * which says otherwise: unknown.  Set, an RSN element may have followed
     * where the elements were cut short: unknown, never WEP.  A whole WPA
     * element is read as WPA whatever the bit, as a whole RSN element is
     * read above. */
    const bool short_of_end = cut || at < length;
    if (at < length && cut_protection(elements + at, length - at)) {
        return SECURITY_UNKNOWN;
    }
    if (wpa) {
        return short_of_end && (capabilities & CAPABILITY_PRIVACY) ? SECURITY_UNKNOWN : SECURITY_WPA;
    }
    if (!(capabilities & CAPABILITY_PRIVACY)) {
        return SECURITY_OPEN;
    }
    return short_of_end ? SECURITY_UNKNOWN : SECURITY_WEP;
}

const char *layout_security_name(wifi_security_t security)
{
    switch (security) {
    case SECURITY_OPEN:
        return "open";
    case SECURITY_WEP:
        return "wep";
    case SECURITY_WPA:
        return "wpa";
    case SECURITY_WPA2:
        return "wpa2";
    case SECURITY_WPA2_WPA3:
        return "wpa2/wpa3";
    case SECURITY_WPA3:
        return "wpa3";
    default:
        return "unknown";
    }
}

/* The frame check sequence the rx_ctrl length counts after the frame: the
 * SDK passes it when the frame is short, and read as an element it would
 * end the elements part way (a whole open network's beacon read as
 * unknown). */
#define FRAME_FCS 4

size_t layout_heard_length(size_t reported, bool *cut)
{
    const size_t frame = reported > FRAME_FCS ? reported - FRAME_FCS : 0;
    *cut = frame > PROMISCUOUS_MOST;
    return *cut ? PROMISCUOUS_MOST : frame;
}

wifi_security_t layout_heard_security(const uint8_t *frame, size_t reported)
{
    bool cut;
    const size_t length = layout_heard_length(reported, &cut);
    if (length < MGMT_HEADER + BEACON_FIXED) {
        return SECURITY_UNKNOWN;
    }
    const uint16_t capabilities = (uint16_t)(frame[MGMT_HEADER + 10] | frame[MGMT_HEADER + 11] << 8);
    return layout_security(frame + MGMT_HEADER + BEACON_FIXED, length - MGMT_HEADER - BEACON_FIXED, capabilities, cut);
}
