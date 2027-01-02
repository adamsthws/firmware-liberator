/* OpenBeken's CFG_Save_IfThereArePendingChanges (src/new_cfg.c), run by the OTA thread, with the
 * same function run whole by the timer task (Main_OnEverySecond, user_main.c) at one point of it. */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
enum { SIZE = 3584, COUNTER = 0x10 };
static uint8_t cfg[SIZE], flash[SIZE]; static int pending, at, point, in_timer;
static void save(void);
static void maybe(void) { if (!in_timer && at++ == point) { in_timer = 1; save(); in_timer = 0; } }
static uint8_t crc8(void) { signed char crc = 0; /* as Tiny_CRC8, a byte at a time */
  for (int i = 4; i < SIZE; i++) { maybe(); uint8_t e = cfg[i]; for (int b = 8; b; b--) { int s = (crc ^ e) & 1; crc >>= 1; if (s) crc ^= 0x8C; e >>= 1; } }
  return (uint8_t)crc; }
static void save(void) {
  maybe(); if (pending <= 0) return;
  maybe(); uint16_t n; memcpy(&n, cfg + COUNTER, 2); n++; memcpy(cfg + COUNTER, &n, 2);
  maybe(); uint8_t c = crc8(); maybe(); cfg[3] = c;
  maybe(); memcpy(flash, cfg, SIZE); maybe(); pending = 0; }
int main(void) { int bad = 0, first = -1, last = -1, total = 0;
  for (point = 0; ; point++) { memset(cfg, 0x5a, SIZE); at = 0; pending = 1; save(); if (at <= point) break; total++;
    memcpy(cfg, flash, SIZE); in_timer = 1; int ok = crc8() == flash[3]; in_timer = 0; if (!ok) { bad++; if (first < 0) first = point; last = point; } }
  printf("timer's save at each of %d points: %d leave settings that fail their checksum (points %d to %d)\n", total, bad, first, last); }
