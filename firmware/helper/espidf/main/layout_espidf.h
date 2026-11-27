/*
 * Where an Espressif chip's ROM and bootloader look, which no write may break
 * but whole: the bootloader, then the partition table.  Set by sdkconfig
 * (ESP-IDF's defaults: the table at 0x8000, the bootloader where the chip's
 * ROM looks for it), and by the host tests' own sdkconfig.h.
 */
#ifndef LAYOUT_ESPIDF_H
#define LAYOUT_ESPIDF_H

#include "helper_core.h"
#include "sdkconfig.h"

/* Where the ROM looks for the bootloader (0x1000 on a classic ESP32, 0x0 on
 * the ESP32-C3: chips.Chip.bootloader_at), and the partition table after it.
 * Below TABLE_END a write is one of the two, whole. */
#define BOOTLOADER_AT CONFIG_BOOTLOADER_OFFSET_IN_FLASH
#define TABLE_AT CONFIG_PARTITION_TABLE_OFFSET
#define TABLE_END (TABLE_AT + SECTOR)
/* One entry of the partition table: sizeof(esp_partition_info_t). */
#define TABLE_ENTRY_SIZE 32

/* Whether a POST /restart?into=`at` may go ahead (plat_start_into): the
 * core's one link (core_one_link_start_into), and not where the boot
 * selection names the other app slot, `other` at `other_at` (NULL for none),
 * holding a copy of this helper, which a restart would start instead.  Why
 * not in `why`. */
bool layout_start_into(uint32_t at, bool new_table, const char *other, uint32_t other_at, char *why, size_t room);

#endif
