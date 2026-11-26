/*
 * The flash of a BK7238 device on the Beken SDK's 4 MB table (the S61's, the
 * BASIC-1GS's: tools/beken/layouts.py's BEKEN_4M), as its stock bootloader
 * lays it out.  Physical addresses: the bootloader and the app are stored
 * CRC-striped (32 bytes, then a CRC-16), the download slot plain.
 * platformio.ini's board_flash says the same to LibreTiny, and the platform
 * checks the two alike as it builds (platform_libretiny.cpp).
 */
#ifndef LAYOUT_LIBRETINY_H
#define LAYOUT_LIBRETINY_H

#include "helper_core.h"

/* The bootloader (RT-Thread, FAL and rt_ota): 0x10000 bytes, striped. */
#define BOOTLOADER_END 0x11000
/* The app partition, which this helper runs from, in place. */
#define APP_AT 0x11000
#define APP_END 0x286000
/* The download slot, where the bootloader installs an RBL from on any start:
 * the one place this helper writes, its last RUN_RECORD_SIZE the run's
 * record. */
#define DOWNLOAD_AT 0x286000
#define DOWNLOAD_END 0x3E0000
#define RECORD_AT (DOWNLOAD_END - RUN_RECORD_SIZE)

/* An rt_ota RBL's header (tools/beken/rbl.py): its magic, name, the body's
 * CRC-32 and size, and its own CRC-32 over all before it. */
#define RBL_HEADER 96
#define RBL_NAME_AT 12
#define RBL_BODY_CRC_AT 76
#define RBL_BODY_SIZE_AT 88
#define RBL_HEADER_CRC_AT 92

/* One entry of the bootloader's FAL table: "01PE", a name and a flash
 * device of 24 bytes each, the offset and length, and a CRC-32 of the 60
 * bytes before it (tools/beken/rebuild_dump.py's FAL_ENTRY). */
#define FAL_ENTRY 64
#define FAL_NAME_AT 4
#define FAL_DEVICE_AT 28
#define FAL_OFFSET_AT 52
#define FAL_LENGTH_AT 56
#define FAL_CRC_AT 60
/* The flash device of the partitions stored striped, the app's among them
 * (tools/beken/fal.py's STRIPED_DEVICE). */
#define FAL_STRIPED_DEVICE "beken_onchip_crc"
/* A striped block: 32 bytes, then their CRC-16. */
#define STRIPE 32
#define STRIPED (STRIPE + 2)

/* zlib's CRC-32 of `length` bytes, carried on from `crc` (0 to begin). */
uint32_t layout_crc32(uint32_t crc, const void *data, size_t length);

#endif
