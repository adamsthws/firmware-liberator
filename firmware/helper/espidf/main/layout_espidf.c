/*
 * The rules of an Espressif chip's layout the helper's core asks of its
 * platform (helper_platform.h): what may be written below the end of the
 * partition table, and how; and where Sonoff's "ais" firmware keeps its
 * Wi-Fi.  Apart from the rest of the platform, with nothing of ESP-IDF's but
 * sdkconfig, so the host tests try them as built.
 */

#include <stdio.h>
#include <string.h>

#include "helper_platform.h"
#include "layout_espidf.h"

/* Below TABLE_END, a write is the bootloader or the partition table, whole. */
bool plat_may_write(uint32_t at, uint32_t length, bool whole, char *why, size_t room)
{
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
    return true;
}

/* Nothing below the partition table's end is erased, only written whole. */
uint32_t plat_erase_from(void)
{
    return TABLE_END;
}

/* The partition table's first entry is written last: until it is, TABLE_AT
 * holds no table, so a power cut part way leaves none there rather than part
 * of one - on a device whose own is at 0xC000, this helper started again takes
 * that one, as before.  Writing there needs
 * CONFIG_SPI_FLASH_DANGEROUS_WRITE_ALLOWED (sdkconfig.defaults). */
uint32_t plat_write_last(uint32_t at)
{
    return at == TABLE_AT ? TABLE_ENTRY_SIZE : 0;
}

/* The bootloader and the partition table. */
bool plat_vital(uint32_t at)
{
    return at < TABLE_END;
}

bool layout_start_into(uint32_t at, bool new_table, const char *other, uint32_t other_at, char *why, size_t room)
{
    if (!core_one_link_start_into(at, new_table, why, room)) {
        return false;
    }
    if (other != NULL) {
        snprintf(why, room, "The next start is %s at 0x%08lx, a copy of this helper: not restarting.\n", other,
                 (unsigned long)other_at);
        return false;
    }
    return true;
}

/* Sonoff's "ais" firmware keeps the network it was paired with in its pair
 * record (namespace "pair", blob "info"): three real MINIR4s' NVS had no
 * nvs.net80211 at all.  The record is the magic 0x55AA and a version, then
 * NUL-padded text at that layout's places: each layout's version and size,
 * and where its SSID (33 bytes) and password are and the password's room,
 * as tools/espressif/ais_records.py's PAIR_LAYOUTS has them
 * (tests/repo/test_helper_core.py holds the two alike): the BASICR4 1.1.0's
 * version 1, the MINIR4 1.0.1's shorter one, the MINIR4 1.2.0's version 2. */
#define AIS_MAGIC 0x55AA
#define AIS_SSID_ROOM 33
static const struct {
    uint16_t version;
    size_t size, ssid_at, password_at, password_room;
} AIS_PAIR_LAYOUTS[] = {
    {1, 142, 38, 71, 65},
    {1, 110, 38, 71, 33},
    {2, 176, 71, 104, 65},
};

bool layout_wifi_details(wifi_details_t *details, const void *ssid, size_t ssid_length, const void *password,
                         size_t password_length)
{
    if (ssid_length == 0 || ssid_length > sizeof(details->ssid) || password_length > sizeof(details->password)) {
        return false;
    }
    memset(details, 0, sizeof(*details));
    memcpy(details->ssid, ssid, ssid_length);
    memcpy(details->password, password, password_length);
    return true;
}

bool layout_ais_pair_wifi(const uint8_t *record, size_t size, wifi_details_t *details)
{
    if (size < 4 || (record[0] | record[1] << 8) != AIS_MAGIC) {
        return false;
    }
    const uint16_t version = (uint16_t)(record[2] | record[3] << 8);
    for (size_t i = 0; i < sizeof(AIS_PAIR_LAYOUTS) / sizeof(AIS_PAIR_LAYOUTS[0]); i++) {
        if (AIS_PAIR_LAYOUTS[i].version != version || AIS_PAIR_LAYOUTS[i].size != size) {
            continue;
        }
        const char *ssid = (const char *)record + AIS_PAIR_LAYOUTS[i].ssid_at;
        const char *password = (const char *)record + AIS_PAIR_LAYOUTS[i].password_at;
        const size_t password_length = strnlen(password, AIS_PAIR_LAYOUTS[i].password_room);
        /* A password filling its room has no end: not the record's text. */
        return password_length < AIS_PAIR_LAYOUTS[i].password_room &&
               layout_wifi_details(details, ssid, strnlen(ssid, AIS_SSID_ROOM), password, password_length);
    }
    return false;
}
