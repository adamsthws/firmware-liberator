/* The made-up device's layout as an Espressif chip's (fake_platform.h): what
 * platform_espidf.c gives the core of its slots and what starts next, set by
 * the tests; its rules below the table are layout_espidf.c's, built in.  A
 * Beken build takes layout_libretiny.c in its place. */

#include "fake_platform.h"
#include "sdkconfig.h"

uint32_t plat_table_at(void)
{
    return fake.table_at;
}

void plat_own_image(uint32_t *start, uint32_t *end)
{
    *start = fake.own_start;
    *end = fake.own_end;
}

bool plat_tail(uint32_t *start, uint32_t *end)
{
    *start = fake.own_end;
    *end = fake.slot_end;
    return fake.tail;
}

bool plat_wifi_sector(uint32_t *at)
{
    *at = fake.own_end;
    return fake.own_end < fake.slot_end && fake.slot_end - fake.own_end >= SECTOR;
}

/* Two sectors past the image, as on ESP-IDF. */
bool plat_record_at(uint32_t *at)
{
    *at = fake.own_end + 2 * SECTOR;
    return *at + RUN_RECORD_SIZE <= fake.slot_end;
}

/* As ESP-IDF's: the helper pinned only for a write above the table. */
bool plat_before_write(uint32_t at)
{
    if (at < CONFIG_PARTITION_TABLE_OFFSET + SECTOR) {
        return true;
    }
    fake.before_writes++;
    return !fake.pin_fails;
}

void plat_wrote(void)
{
    fake.wrote++;
}

bool plat_has_fallback(void)
{
    return fake.fallback;
}

bool plat_next_start(const char **label, uint32_t *at)
{
    if (!fake.next) {
        return false;
    }
    *label = fake.next_label;
    *at = fake.next_at;
    return true;
}

const char *plat_page_fallback(void)
{
    return fake.fallback ? "<p>fallback</p>" : "<p>no fallback</p>";
}

void plat_info_slots(info_t *info)
{
    core_info_add(info, "running slot: ota_1 at 0x%lx, 0x%lx bytes\n", (unsigned long)fake.own_start,
                  (unsigned long)(fake.slot_end - fake.own_start));
}
