/*
 * What the build leaves out of the RTOS SDK, each sent here by the linker
 * (--wrap, in the Makefile), so the SDK's own code is unchanged
 * (firmware/helper/esp8266/README.md):
 * - the console a write-only VFS on the ROM's UART output: the SDK's UART
 *   VFS pulls the UART driver and its ring buffer, and nothing reads the
 *   console;
 * - ESP-NOW, never started: net80211 calls esp_now_deinit on Wi-Fi deinit,
 *   which alone links libespnow;
 * - the supplicant's SHA-256 the core's own, one implementation, not two.
 */

#include <stdint.h>
#include <sys/stat.h>

#include "esp_vfs.h"
#include "helper_own_sha256.h"

int ets_putc(int c);

static int console_open(const char *path, int flags, int mode)
{
    (void)path;
    (void)flags;
    (void)mode;
    return 0;
}

static ssize_t console_write(int fd, const void *data, size_t size)
{
    (void)fd;
    const char *text = data;
    for (size_t i = 0; i < size; i++) {
        ets_putc(text[i]); /* \n as \r\n, as the SDK's */
    }
    return size;
}

static ssize_t console_read(int fd, void *data, size_t size)
{
    (void)fd;
    (void)data;
    (void)size;
    return 0;
}

static int console_close(int fd)
{
    (void)fd;
    return 0;
}

static int console_fstat(int fd, struct stat *st)
{
    (void)fd;
    st->st_mode = S_IFCHR;
    return 0;
}

void __wrap_esp_vfs_dev_uart_register(void)
{
    static const esp_vfs_t vfs = {
        .flags = ESP_VFS_FLAG_DEFAULT,
        .write = &console_write,
        .open = &console_open,
        .fstat = &console_fstat,
        .close = &console_close,
        .read = &console_read,
    };
    esp_vfs_register("/dev/uart", &vfs, NULL);
}

int __wrap_esp_now_deinit(void)
{
    return 0;
}

int __wrap_sha256_vector(size_t count, const uint8_t *data[], const size_t *length, uint8_t *digest)
{
    own_sha256_ctx context;
    own_sha256_start(&context);
    for (size_t i = 0; i < count; i++) {
        own_sha256_update(&context, data[i], length[i]);
    }
    own_sha256_finish(&context, digest);
    return 0;
}
