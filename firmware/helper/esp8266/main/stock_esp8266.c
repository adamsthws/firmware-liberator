/*
 * Sonoff's Wi-Fi, read-only, from its settings store (from 3.4.0 on) as
 * tools/espressif/esp8266_stores.py reads it: a record (1, its body's
 * CRC-16/KERMIT, its length, then the body), the body JSON encrypted
 * AES-256-CBC with a zero IV under a key the app carries in its RAM data.
 * The key is found as the stores module finds it: the 32 bytes of the app's
 * data under which the whole record decrypts to a JSON object.  Or, up to
 * 3.0.1, from the clear record it kept there before
 * (tools/espressif/esp8266_record.py).  Nothing of the SDK's, so the host tests try it as built.
 */

#include <string.h>

#include "helper_platform.h"
#include "layout_esp8266.h"

#define KEY_SIZE 32
#define BLOCK 16
#define RECORD_BODY_AT 7
/* The settings' two copies, one sector apart (esp8266_stores.SETTINGS). */
#define COPIES 2

static uint8_t s_sbox[256], s_inverse[256];

static uint8_t times2(uint8_t x)
{
    return (uint8_t)((x << 1) ^ ((x & 0x80) ? 0x1B : 0));
}

static uint8_t multiply(uint8_t a, uint8_t b)
{
    uint8_t r = 0;
    while (b) {
        if (b & 1) {
            r ^= a;
        }
        a = times2(a);
        b >>= 1;
    }
    return r;
}

static void tables(void)
{
    if (s_sbox[0] == 0x63) {
        return;
    }
    uint8_t p = 1, q = 1;
    do {
        p = (uint8_t)(p ^ (uint8_t)(p << 1) ^ ((p & 0x80) ? 0x1B : 0));
        q ^= (uint8_t)(q << 1);
        q ^= (uint8_t)(q << 2);
        q ^= (uint8_t)(q << 4);
        if (q & 0x80) {
            q ^= 0x09;
        }
        const uint8_t x = (uint8_t)(q ^ (uint8_t)(q << 1 | q >> 7) ^ (uint8_t)(q << 2 | q >> 6) ^
                                    (uint8_t)(q << 3 | q >> 5) ^ (uint8_t)(q << 4 | q >> 4));
        s_sbox[p] = x ^ 0x63;
    } while (p != 1);
    s_sbox[0] = 0x63;
    for (int i = 0; i < 256; i++) {
        s_inverse[s_sbox[i]] = (uint8_t)i;
    }
}

static void expand(const uint8_t key[KEY_SIZE], uint8_t w[240])
{
    memcpy(w, key, KEY_SIZE);
    uint8_t rcon = 1;
    for (int i = 8; i < 60; i++) {
        uint8_t t[4];
        memcpy(t, w + 4 * (i - 1), 4);
        if (i % 8 == 0) {
            const uint8_t u = t[0];
            t[0] = s_sbox[t[1]] ^ rcon;
            t[1] = s_sbox[t[2]];
            t[2] = s_sbox[t[3]];
            t[3] = s_sbox[u];
            rcon = times2(rcon);
        } else if (i % 8 == 4) {
            for (int j = 0; j < 4; j++) {
                t[j] = s_sbox[t[j]];
            }
        }
        for (int j = 0; j < 4; j++) {
            w[4 * i + j] = w[4 * (i - 8) + j] ^ t[j];
        }
    }
}

static void decrypt_block(const uint8_t w[240], uint8_t s[BLOCK])
{
    for (int i = 0; i < BLOCK; i++) {
        s[i] ^= w[224 + i];
    }
    for (int round = 13; round >= 0; round--) {
        uint8_t t[BLOCK];
        for (int c = 0; c < 4; c++) {
            for (int r = 0; r < 4; r++) {
                t[4 * ((c + r) % 4) + r] = s_inverse[s[4 * c + r]];
            }
        }
        for (int i = 0; i < BLOCK; i++) {
            s[i] = t[i] ^ w[16 * round + i];
        }
        if (round == 0) {
            break;
        }
        for (int c = 0; c < 4; c++) {
            uint8_t *a = s + 4 * c, b[4];
            for (int r = 0; r < 4; r++) {
                b[r] = multiply(a[r], 14) ^ multiply(a[(r + 1) % 4], 11) ^ multiply(a[(r + 2) % 4], 13) ^
                       multiply(a[(r + 3) % 4], 9);
            }
            memcpy(a, b, 4);
        }
    }
}

static uint16_t crc16_kermit(const uint8_t *data, uint32_t length)
{
    uint16_t crc = 0;
    for (uint32_t i = 0; i < length; i++) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; bit++) {
            crc = crc & 1 ? (uint16_t)((crc >> 1) ^ 0x8408) : (uint16_t)(crc >> 1);
        }
    }
    return crc;
}

static uint32_t stock_le32(const uint8_t *at)
{
    return (uint32_t)at[0] | (uint32_t)at[1] << 8 | (uint32_t)at[2] << 16 | (uint32_t)at[3] << 24;
}

static uint8_t s_record[SECTOR];

/* A sound record in the sector at `at`: its body's length, 0 for none. */
static uint32_t read_record(uint32_t at)
{
    if (!plat_flash_read(at, s_record, SECTOR) || s_record[0] != 1) {
        return 0;
    }
    const uint32_t length = stock_le32(s_record + 3);
    if (length == 0 || length % BLOCK || length > SECTOR - RECORD_BODY_AT - 1 ||
        crc16_kermit(s_record + RECORD_BODY_AT, length) != (uint16_t)(s_record[1] | s_record[2] << 8)) {
        return 0;
    }
    return length;
}

/* The block at `at` of the record's body, decrypted: CBC with a zero IV, so
 * the block before it, still as it was read, is all it needs. */
static void plain_block(const uint8_t w[240], uint32_t at, uint8_t block[BLOCK])
{
    const uint8_t *cipher = s_record + RECORD_BODY_AT + at;
    memcpy(block, cipher, BLOCK);
    decrypt_block(w, block);
    for (int i = 0; at != 0 && i < BLOCK; i++) {
        block[i] ^= cipher[i - BLOCK];
    }
}

/* Whether the record's body, `length` bytes, which begins as a JSON object, is
 * one whole, by its strings and brackets, and its PKCS#7 fill after it, a block
 * at a time.  The bytes of its strings are let be, as esp8266_stores._is_json
 * does. */
static bool is_json(const uint8_t w[240], uint32_t length)
{
    uint8_t block[BLOCK];
    uint32_t depth = 0;
    bool text = false, escaped = false;
    for (uint32_t at = 0; at < length; at++) {
        if (at % BLOCK == 0) {
            plain_block(w, at, block);
        }
        const uint8_t c = block[at % BLOCK];
        if (text) {
            text = escaped || c != '"';
            escaped = !escaped && c == '\\';
        } else if (c == '"') {
            text = true;
        } else if (c == '{' || c == '[') {
            depth++;
        } else if ((c == '}' || c == ']') && --depth == 0) {
            const uint32_t fill = length - at - 1;
            if (fill == 0 || fill > BLOCK) {
                return false;
            }
            plain_block(w, length - BLOCK, block);
            for (uint32_t i = BLOCK - fill; i < BLOCK; i++) {
                if (block[i] != fill) {
                    return false;
                }
            }
            return true;
        }
    }
    return false;
}

/* The key: in each RAM-data segment of the ea app at `app_at` (its e9 part's
 * segments in DRAM), every word-aligned 32 bytes tried against the first block
 * of the record's body, `body` bytes, then, where that begins right, against
 * the whole of it (esp8266_stores.find_key): on about one network name in a
 * hundred some other 32 bytes begin it right, and come first. */
static bool find_key(uint32_t app_at, uint32_t app_length, uint32_t body, uint8_t w[240])
{
    uint8_t head[16], e9[8];
    if (!plat_flash_read(app_at, head, sizeof(head)) || head[0] != IMAGE_EA) {
        return false;
    }
    uint32_t cursor = 16 + stock_le32(head + 12);
    if (cursor + 8 > app_length || !plat_flash_read(app_at + cursor, e9, sizeof(e9)) || e9[0] != IMAGE_E9) {
        return false;
    }
    cursor += 8;
    static uint8_t window[KEY_SIZE + 512];
    for (int segment = 0; segment < e9[1]; segment++) {
        uint8_t header[8];
        if (cursor + 8 > app_length || !plat_flash_read(app_at + cursor, header, sizeof(header))) {
            return false;
        }
        const uint32_t address = stock_le32(header), length = stock_le32(header + 4);
        cursor += 8;
        if (length > app_length - cursor) {
            return false;
        }
        if (address >= 0x3FFE8000 && address < 0x40000000) {
            for (uint32_t offset = 0; offset + KEY_SIZE <= length; offset += sizeof(window) - KEY_SIZE) {
                const uint32_t span = length - offset < sizeof(window) ? length - offset : sizeof(window);
                if (!plat_flash_read(app_at + cursor + offset, window, span)) {
                    return false;
                }
                for (uint32_t at = 0; at + KEY_SIZE <= span && at < sizeof(window) - KEY_SIZE; at += 4) {
                    expand(window + at, w);
                    uint8_t block[BLOCK];
                    plain_block(w, 0, block);
                    if (block[0] == '{' && block[1] == '"' && is_json(w, body)) {
                        return true;
                    }
                }
                plat_yield();
            }
        }
        cursor += length;
    }
    return false;
}

/* A JSON string's value, after `"key":"`, its \" and \\ unescaped, into
 * `out`, and its length: what the firmware writes (json.dumps, no other
 * escapes in a name or a password it takes); false where it does not fit
 * `room`. */
static bool json_text(const char *json, const char *key, uint8_t *out, size_t room, size_t *length)
{
    const char *at = strstr(json, key);
    if (at == NULL) {
        return false;
    }
    at += strlen(key);
    size_t n = 0;
    while (*at && *at != '"') {
        if (*at == '\\' && at[1]) {
            at++;
        }
        if (n == room) {
            return false;
        }
        out[n++] = (uint8_t)*at++;
    }
    *length = n;
    return *at == '"';
}

/* The settings as 3.8.2 reads them: its second copy where that is sound,
 * else its first (seen in the emulator, both copies sound but holding
 * different networks, and the second spoilt; esp8266_stores.current). */
bool stock_wifi_from(uint32_t settings_at, uint32_t app_at, uint32_t app_length, wifi_details_t *details)
{
    tables();
    static uint8_t w[240];
    bool found = false;
    uint32_t length = 0;
    for (int copy = COPIES - 1; copy >= 0 && length == 0; copy--) {
        length = read_record(settings_at + (uint32_t)copy * SECTOR);
    }
    if (length != 0 && find_key(app_at, app_length, length, w)) {
        for (uint32_t at = length; at != 0; at -= BLOCK) { /* the last first: each needs the one before as read */
            uint8_t block[BLOCK];
            plain_block(w, at - BLOCK, block);
            memcpy(s_record + RECORD_BODY_AT + at - BLOCK, block, BLOCK);
        }
        s_record[RECORD_BODY_AT + length] = 0;
        const char *json = (const char *)s_record + RECORD_BODY_AT;
        /* Filled as every family's helper fills them (core_wifi_details). */
        uint8_t ssid[sizeof(details->ssid)], password[sizeof(details->password)];
        size_t ssid_length = 0, password_length = 0;
        found = json_text(json, "\"staSsid\":\"", ssid, sizeof(ssid), &ssid_length) &&
                json_text(json, "\"staPwd\":\"", password, sizeof(password), &password_length) &&
                core_wifi_details(details, ssid, ssid_length, password, password_length);
        memset(ssid, 0, sizeof(ssid));
        memset(password, 0, sizeof(password));
    }
    memset(s_record, 0, sizeof(s_record));
    memset(w, 0, sizeof(w));
    return found;
}

/* The earlier record's places (esp8266_record.py, a test keeps them alike):
 * the network's name and password, each ended by a NUL where it does not fill
 * its field, and the word that says a record is there. */
#define EARLIER_SSID_AT 0
#define EARLIER_PASSWORD_AT 32
#define EARLIER_WORD_AT 0x130
#define EARLIER_WORD 0x17EAD000

/* The Wi-Fi of the earlier record at `settings_at`: of its two copies, the one
 * the first byte of the sector after them names live (0 the first). */
bool stock_record_wifi_from(uint32_t settings_at, wifi_details_t *details)
{
    uint8_t flag[4];
    bool found = false;
    if (plat_flash_read(settings_at + COPIES * SECTOR, flag, sizeof(flag)) &&
        plat_flash_read(settings_at + (flag[0] == 0 ? 0 : SECTOR), s_record, EARLIER_WORD_AT + 4) &&
        stock_le32(s_record + EARLIER_WORD_AT) == EARLIER_WORD) {
        const char *const ssid = (const char *)s_record + EARLIER_SSID_AT;
        const char *const password = (const char *)s_record + EARLIER_PASSWORD_AT;
        found = core_wifi_details(details, ssid, strnlen(ssid, sizeof(details->ssid)), password,
                                  strnlen(password, sizeof(details->password)));
    }
    memset(s_record, 0, sizeof(s_record));
    return found;
}
