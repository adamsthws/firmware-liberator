/*
 * The rules of an Espressif chip's layout the helper's core asks of its
 * platform (helper_platform.h): what may be written below the end of the
 * partition table, and how.  Apart from the rest of the platform, with
 * nothing of ESP-IDF's but sdkconfig, so the host tests try them as built.
 */

#include <stdio.h>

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
