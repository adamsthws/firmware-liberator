// The stock firmware's EasyFlash V4 store on a Beken device, read raw and never
// written, so the device can always go back to stock: its Wi-Fi and a meter's
// factory calibration. The one reader of it in C: this project's ESPHome
// (wifi-bk72xx.yaml), the conversion tool's helper (firmware/helper/libretiny)
// and OpenBeken's driver (tools/beken/openbeken) are each built with it, so it
// is C that compiles as C++ too, with nothing of any of them but at the end.
// tools/beken/ef40.py finds the same values in Python (`live`), and
// tests/repo/test_stock_store_reader.py holds the two to each other.
#pragma once

#include <stddef.h>
#include <stdint.h>
#include <string.h>

// All of the 4 MB table's NVS partition (tools/beken/layouts.py), the same on
// each Beken device converted: EasyFlash writes in each of its sectors in turn.
#define EF40_START 0x3E2000u
#define EF40_END 0x3ED000u

// A node: "KV40", len u32, crc32 u32, name_len u8 + 0xff*3, value_len u32,
// name, value; the crc covers the name_len field through the end of the value.
// The 8 bytes before it are its marks, one more of them made 0 at each step of
// its life: begun, written, being replaced, deleted.
#define EF40_MARKS 8
#define EF40_HEADER 20
#define EF40_LONGEST_VALUE 0x2000u
#define EF40_WRITTEN 2
#define EF40_BEING_REPLACED 3

// Reads `length` bytes of the flash at `at` into `data`: 1 when it did, else 0.
typedef int (*ef40_flash_t)(uint32_t at, void *data, uint32_t length);

// zlib's CRC-32, carried from one piece to the next: 0xffffffff to begin with,
// inverted at the end.
static inline uint32_t ef40_crc32(uint32_t crc, const uint8_t *p, uint32_t length) {
  while (length--) {
    crc ^= *p++;
    for (int bit = 0; bit < 8; bit++) crc = (crc & 1) ? (crc >> 1) ^ 0xEDB88320u : crc >> 1;
  }
  return crc;
}

// The marks of the node at `at` where it is one of `key`'s that may count, with
// its value's place and length; 0 for any other, or one whose checksum is wrong.
static inline int ef40_node(ef40_flash_t flash, uint32_t at, const char *key, uint32_t *value_at, uint32_t *length) {
  uint8_t part[64];
  uint32_t value_len, stored, name_len = (uint32_t) strlen(key);
  if (at < EF40_START + EF40_MARKS || at + EF40_HEADER > EF40_END || name_len > sizeof(part)) return 0;
  if (!flash(at - EF40_MARKS, part, EF40_MARKS + EF40_HEADER)) return 0;
  int marks = 0;
  for (int i = 0; i < EF40_MARKS; i++)
    if (part[i] == 0) marks = i + 1;
  const uint8_t *header = part + EF40_MARKS;
  memcpy(&stored, header + 8, 4);
  memcpy(&value_len, header + 16, 4);
  if ((marks != EF40_WRITTEN && marks != EF40_BEING_REPLACED) || header[12] != name_len ||
      value_len > EF40_LONGEST_VALUE || at + EF40_HEADER + name_len + value_len > EF40_END)
    return 0;
  uint32_t crc = ef40_crc32(0xffffffffu, header + 12, EF40_HEADER - 12);
  uint32_t from = at + EF40_HEADER, end = from + name_len + value_len;
  if (!flash(from, part, name_len) || memcmp(part, key, name_len) != 0) return 0;
  crc = ef40_crc32(crc, part, name_len);
  *value_at = from + name_len;
  *length = value_len;
  for (from = *value_at; from < end;) {
    uint32_t size = end - from < sizeof(part) ? end - from : (uint32_t) sizeof(part);
    if (!flash(from, part, size)) return 0;
    crc = ef40_crc32(crc, part, size);
    from += size;
  }
  return ~crc == stored ? marks : 0;
}

// The value of `key` as the stock firmware finds it: of its copies the one
// marked written, else the one being replaced, where the power went before the
// next was written. Copies as much of it as `room` holds into `out` and returns
// its whole length, which may be 0; -1 when there is none. Each node is read
// from where it starts, so none is missed for its place or its length.
static inline int ef40_find(ef40_flash_t flash, const char *key, void *out, uint32_t room) {
  uint8_t window[256];
  uint32_t value_at = 0, length = 0;
  int best = 0;
  for (uint32_t at = EF40_START; at + 4 <= EF40_END; at += sizeof(window) - 3) {   // the next begins in this one's end
    uint32_t size = EF40_END - at < sizeof(window) ? EF40_END - at : (uint32_t) sizeof(window);
    if (!flash(at, window, size)) return -1;
    for (uint32_t i = 0; i + 4 <= size; i++) {
      uint32_t node_value, node_length;
      if (memcmp(window + i, "KV40", 4) != 0) continue;
      int marks = ef40_node(flash, at + i, key, &node_value, &node_length);
      if (marks == 0 || (best != 0 && marks > best)) continue;
      best = marks;
      value_at = node_value;
      length = node_length;
    }
  }
  if (best == 0) return -1;
  uint32_t copied = length < room ? length : room;
  return copied == 0 || flash(value_at, out, copied) ? (int) length : -1;
}

#ifdef __cplusplus   // on LibreTiny: ESPHome and the helper
#include <libretiny.h>
#include <string>

namespace autoflash {

inline int ef40_flash(uint32_t at, void *data, uint32_t length) {
  return lt_flash_read(at, (uint8_t *) data, length) == length;
}

// The value of `key` (ef40_find) into `out`, which may be empty: whether there
// is one, a value longer than any read here being none.
inline bool ef40_read(const char *key, std::string &out) {
  char value[128];
  int length = ef40_find(ef40_flash, key, value, sizeof(value));
  if (length < 0 || length > (int) sizeof(value)) return false;
  out.assign(value, length);
  return true;
}

}  // namespace autoflash
#endif
