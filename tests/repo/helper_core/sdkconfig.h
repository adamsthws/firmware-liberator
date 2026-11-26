/* The two sdkconfig values the ESP-IDF layout rules read (layout_espidf.h):
 * ESP-IDF's defaults, the bootloader where an ESP32-C3 has it unless the
 * test is built for a classic ESP32 (-DCONFIG_BOOTLOADER_OFFSET_IN_FLASH=0x1000). */
#ifndef CONFIG_BOOTLOADER_OFFSET_IN_FLASH
#define CONFIG_BOOTLOADER_OFFSET_IN_FLASH 0x0
#endif
#define CONFIG_PARTITION_TABLE_OFFSET 0x8000
