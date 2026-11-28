/*
 * The image's entry, where boot.bin (an ea image of a link) or eboot (the e9
 * copy at 0x1000) jumps: the SDK's call_start_cpu is given where the image's
 * e9 part is, which neither loader passes.  boot.bin leaves the flash cache
 * off (docs/espressif-research.md), so it is turned on first, the first
 * megabyte mapped, before the image's own header is read through it.  The
 * cache's size is the build's (SOC_CACHE_SIZE, from CONFIG_SOC_FULL_ICACHE),
 * as the SDK's own boot loader sets it: a 32 KB cache takes
 * 0x40108000..0x4010BFFF, which a 16 KB build gives the heap (README.md).
 * The link (APP_OFFSET) is the build's.  Set as the entry by the Makefile
 * (-Wl,-e,helper_entry); the SDK's script names call_start_cpu.
 */

#include <stddef.h>
#include <stdint.h>

#include "esp8266/rom_functions.h"
#include "layout_esp8266.h"

void call_start_cpu(size_t start);

void __attribute__((section(".iram1.text"), noreturn)) helper_entry(void)
{
    Cache_Read_Enable(0, 0, SOC_CACHE_SIZE);
    const volatile uint32_t *head = (const volatile uint32_t *)(0x40200000 + APP_OFFSET);
    size_t start = APP_OFFSET;
    if ((head[0] & 0xff) == IMAGE_EA) {
        start = APP_OFFSET + 16 + head[3]; /* past the IROM block: the e9 part */
    }
    call_start_cpu(start);
    for (;;) {
    }
}
