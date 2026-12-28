/*
 * The stock store's reader (devices/shared-esphome/ef40.h) run on made-up
 * stores, for tests/repo/test_stock_store_reader.py to hold to ef40.py's:
 *
 *     read_stores ROOM KEY... < STORES
 *
 * STORES are whole stores one after another.  For each store and key a line:
 * the value's length as ef40_find says it, then the bytes it copied, in hex.
 * First of all a line of where the reader takes the store to be.  A read
 * outside the store, or one past `out`'s room, ends the program at once.
 */
#include <stdio.h>
#include <stdlib.h>

#include "ef40.h"

static uint8_t store[EF40_END - EF40_START];

static int flash(uint32_t at, void *data, uint32_t length)
{
    if (at < EF40_START || at > EF40_END || length > EF40_END - at) {
        fprintf(stderr, "read of %u bytes at 0x%x, outside the store\n", (unsigned)length, (unsigned)at);
        exit(3);
    }
    memcpy(data, store + (at - EF40_START), length);
    return 1;
}

int main(int argc, char **argv)
{
    const uint32_t room = (uint32_t)atoi(argv[1]);
    printf("0x%x 0x%x\n", EF40_START, EF40_END);
    while (fread(store, sizeof(store), 1, stdin) == 1) {
        for (int key = 2; key < argc; key++) {
            uint8_t *out = malloc(room + 1);   /* no more than its room, so the sanitizer sees a byte past it */
            out[room] = 0xA5;
            const int length = ef40_find(flash, argv[key], out, room);
            printf("%d ", length);
            for (uint32_t i = 0; length > 0 && i < (uint32_t)length && i < room; i++) {
                printf("%02x", out[i]);
            }
            printf("%s\n", out[room] == 0xA5 ? "" : " past its room");
            free(out);
        }
    }
    return 0;
}
