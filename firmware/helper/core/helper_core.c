/*
 * The helper's protocol, the same on every chip it is built for: the computer
 * plans every byte a conversion writes, and the helper writes it, checks it
 * and refuses what is unsafe.  GET /flash and /flash-sha256 take a range (at,
 * len); POST /write writes up to WRITE_LIMIT bytes held in memory, POST /erase
 * clears a range.  Every write names the table it expects (table, its
 * sector's SHA-256) and the SHA-256 of its bytes, and is refused (409) where
 * the table differs, where it would reach this helper's own image or past the
 * flash, or where the chip's layout allows it only otherwise (plat_may_write)
 * - read back in full and the old bytes put back if it does not read back
 * right.  Each answer's status says what the computer can do about it
 * (STATUS_*), never its words.  The protocol is addresses, lengths and hashes
 * alone, so another chip's helper can serve it.
 *
 * POST /wifi takes Wi-Fi details typed on its page or sent by the computer,
 * kept in memory and tried at once on its own network's radio, which /status
 * then reports on.  Sent as another firmware's update, the helper joins the
 * network in the sector the computer sends trailing its image in the same
 * upload (read_wifi_sector), where none of the stock firmware's is to be
 * read: so the image is byte for byte the published one on every device.
 * Before any restart of its own away from it it erases that sector and reads
 * it back clear (clear_wifi_sector): the firmware it starts never finds the
 * password left behind, and a helper the bootloader falls back to raises its
 * own network.  A restart into itself again (again=1) keeps it, as a power
 * cut does.
 *
 * What each chip makes of the flash - its bootloader, its table, what starts
 * next - is its platform's (helper_platform.h); nothing here names a chip.
 */

#include <ctype.h>
#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "helper_log.h"
#include "helper_platform.h"
#include "helper_sha256.h"

/* Its name on the home network and its own network's: the last two bytes of
 * the device's Wi-Fi MAC after it. */
#define BRIDGE_NAME_FORMAT "autoflash-recovery-%02X%02X"
/* On its own network, how often to try the home network again - only while
 * nobody is joined to it - and for how long each time. */
#define HOME_RETRY_EVERY_MS 180000
#define HOME_RETRY_FOR_MS 20000
/* How long to try the home network before keeping to the bridge's own. */
#define STA_WINDOW_MS 45000
/* Wi-Fi details given (POST /wifi): tried this long after the answer has had
 * this long to go, the bridge's own network down meanwhile. */
#define GIVEN_AFTER_MS 1500
#define GIVEN_TRY_MS HOME_RETRY_FOR_MS
/* Details given that joined are kept only once something reaches the helper
 * there - the computer that gave them, finding it on that network: without,
 * they are taken back this long after they joined, the details before kept
 * and the helper's own network raised.  A guest network, say, joins but keeps
 * devices apart, and nothing would find it there.  Longer than the computer
 * looks for it (installer.GIVEN_WAIT). */
#define GIVEN_UNHEARD_MS 90000
/* A POST /wifi body: ssid= and password=, form-encoded as a page's form sends
 * them, each character at most three ("%XX"). */
#define GIVEN_BODY_MOST 320
/* How long a restart of its own waits for its answer to go. */
#define RESTART_AFTER_MS 1500

/* The Wi-Fi details a move gives this helper (tools/espressif/helper_protocol.py's
 * wifi_sector, a test keeping both alike), in its Wi-Fi sector
 * (plat_wifi_sector): WIFI_MAGIC, the network name's length (1 to 32) and the
 * password's (0 to 64), the name and the password each NUL-padded to its
 * field, then the SHA-256 of all before it.  None there, or one that does not
 * check, is no details: the stock firmware's own are read (plat_stock_wifi). */
#define WIFI_MAGIC "AFWIFIDT"
#define WIFI_SSID_AT 10
#define WIFI_PASSWORD_AT 42
#define WIFI_DIGEST_AT 106

char core_buffer[CORE_BUFFER_SIZE];
/* A POST /write's bytes, padded with 0xFF to a whole sector. */
static uint8_t s_block[WRITE_LIMIT];
/* What the checks read back, apart from core_buffer, which /info writes its
 * answer into. */
static uint8_t s_read[SECTOR];
/* Its name, on either network. */
static char s_name[24];

/* The home network, as the stock firmware saved it, or as given (POST /wifi)
 * once they joined, for trying it again; none at all where s_have_home is
 * false.  Kept in memory alone: nothing here writes Wi-Fi details to flash. */
static wifi_details_t s_sta_config;
static volatile bool s_have_home;
/* Details given and not yet tried (s_try_given), handed from the server's task
 * to station_watch's under the platform's lock; and what the last try came
 * to. */
static wifi_details_t s_given_config;
static volatile bool s_try_given;
typedef enum { GIVEN_NONE, GIVEN_TRYING, GIVEN_JOINED, GIVEN_NOT_FOUND, GIVEN_REFUSED, GIVEN_NO_ADDRESS,
               GIVEN_FAILED, GIVEN_UNHEARD } given_t;
static volatile given_t s_given;
/* Details given that joined and nothing has reached the helper through yet
 * (GIVEN_UNHEARD_MS), and the home network's before them, to go back to. */
static volatile bool s_given_unheard;
static volatile bool s_heard;
static wifi_details_t s_before_config;
static bool s_had_home;
/* The table's SHA-256 as this helper started: once the table is another, the
 * next start is the new table's to choose (restart_handler). */
static char s_start_table[65];

/* ---- the request: its query and body ---- */

typedef enum { QUERY_FOUND, QUERY_NONE, QUERY_CUT } query_t;

/* The value of `key` in a query - or a form-encoded body, which is the same
 * - copied into `value`: QUERY_CUT, the value cut short, where it does not fit
 * `room`.  Keys match whatever their case, the first that does is taken, and
 * a pair with no "=" ends the search: as ESP-IDF's httpd_query_key_value,
 * which the helper went by before its core was its own. */
static query_t query_value(const char *query, const char *key, char *value, size_t room)
{
    const char *pair = query;
    while (*pair != 0) {
        const char *equals = strchr(pair, '=');
        if (equals == NULL) {
            break;
        }
        const size_t key_length = (size_t)(equals - pair);
        if (key_length != strlen(key) || strncasecmp(pair, key, key_length) != 0) {
            pair = strchr(equals, '&');
            if (pair == NULL) {
                break;
            }
            pair++;
            continue;
        }
        const char *start = equals + 1;
        const char *end = strchr(start, '&');
        const size_t length = end != NULL ? (size_t)(end - start) : strlen(start);
        if (room > 0) {
            const size_t copied = length < room ? length : room - 1;
            memcpy(value, start, copied);
            value[copied] = 0;
        }
        return length < room ? QUERY_FOUND : QUERY_CUT;
    }
    return QUERY_NONE;
}

/* A number in the query, decimal or with 0x hex. */
static bool query_number(const char *query, const char *key, uint32_t *value)
{
    char text[12];
    if (query_value(query, key, text, sizeof(text)) != QUERY_FOUND) {
        return false;
    }
    char *end = NULL;
    unsigned long number = strtoul(text, &end, 0);
    if (end == text || *end != 0) {
        return false;
    }
#if ULONG_MAX > UINT32_MAX
    /* Where a long is wider than an address (a computer, in the host tests):
     * a number past 32 bits is all ones, as strtoul gives it on a chip. */
    if (number > UINT32_MAX && text[0] != '-') {
        number = UINT32_MAX;
    }
#endif
    *value = (uint32_t)number;
    return true;
}

/* A 64-character hex SHA-256 in the query, lower-cased. */
static bool query_digest(const char *query, const char *key, char text[65])
{
    if (query_value(query, key, text, 65) != QUERY_FOUND || strlen(text) != 64) {
        return false;
    }
    for (int i = 0; i < 64; i++) {
        char c = text[i] >= 'A' && text[i] <= 'F' ? (char)(text[i] - 'A' + 'a') : text[i];
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) {
            return false;
        }
        text[i] = c;
    }
    return true;
}

/* One form-encoded value (a page's form sends them so) decoded in place:
 * "+" a space, "%XX" a byte.  False for a "%" not followed by two hex digits. */
static bool form_decode(char *text)
{
    char *out = text;
    for (const char *in = text; *in; in++) {
        if (*in == '+') {
            *out++ = ' ';
        } else if (*in == '%') {
            if (!isxdigit((unsigned char)in[1]) || !isxdigit((unsigned char)in[2])) {
                return false;
            }
            const char digits[3] = {in[1], in[2], 0};
            const long byte = strtol(digits, NULL, 16);
            if (byte == 0) {
                return false;
            }
            *out++ = (char)byte;
            in += 2;
        } else {
            *out++ = *in;
        }
    }
    *out = 0;
    return true;
}

static int send_text(hp_req *req, const char *text)
{
    return hp_send(req, text, strlen(text));
}

int core_refuse(hp_req *req, const char *status, const char *format, ...)
{
    char message[300];
    va_list args;
    va_start(args, format);
    vsnprintf(message, sizeof(message), format, args);
    va_end(args);
    log_warn("%s", message);
    hp_status(req, status);
    hp_type(req, "text/plain");
    return send_text(req, message);
}

/* ---- reading ---- */

/* Long flash work - the whole chip hashed, a block written, a range erased or
 * checked - lets the idle task run once a second, or the task watchdog warns
 * (seen in the emulator on a classic ESP32's second core).  Called for every
 * sector, those skipped as already right too: else a long range already right
 * or clear is read through with no pause at all. */
static void breathe(void)
{
    static int64_t last;
    if (plat_uptime_us() - last > 1000000) {
        plat_yield();
        last = plat_uptime_us();
    }
}

static void hex(const unsigned char *digest, size_t length, char *text)
{
    for (size_t i = 0; i < length; i++) {
        snprintf(text + 2 * i, 3, "%02x", digest[i]);
    }
}

/* The SHA-256 of `length` bytes of flash from `at`, as lower-case hex. */
static bool flash_digest(uint32_t at, uint32_t length, char text[65])
{
    core_sha256_ctx sha;
    core_sha256_start(&sha);
    bool read = true;
    for (uint32_t offset = 0; offset < length && read; offset += sizeof(s_read)) {
        uint32_t chunk = length - offset < sizeof(s_read) ? length - offset : sizeof(s_read);
        read = plat_flash_read(at + offset, s_read, chunk);
        if (read) {
            core_sha256_update(&sha, s_read, chunk);
        }
        breathe();
    }
    unsigned char digest[32];
    core_sha256_finish(&sha, digest);
    hex(digest, sizeof(digest), text);
    return read;
}

/* The range a read asks for: `at` and `len` in the query, decimal or 0x hex,
 * or the whole chip without them.  False, with the reply sent, for one
 * outside the flash. */
static bool read_range(hp_req *req, uint32_t *at, uint32_t *length, uint32_t *size)
{
    *size = 0;
    if (!plat_flash_size(size) || *size == 0) {
        hp_status(req, STATUS_FAILED);
        send_text(req, "Could not read the flash size.\n");
        return false;
    }
    char query[96];
    uint32_t from = 0, count = *size;
    if (hp_query(req, query, sizeof(query)) == 0) {
        char none[2];
        bool has_at = query_value(query, "at", none, sizeof(none)) != QUERY_NONE;
        bool has_len = query_value(query, "len", none, sizeof(none)) != QUERY_NONE;
        if ((has_at && !query_number(query, "at", &from)) || (has_len && !query_number(query, "len", &count)) ||
            (has_at && !has_len)) {
            hp_status(req, STATUS_MALFORMED);
            send_text(req, "A range is at= and len=, in bytes.\n");
            return false;
        }
    }
    if (from > *size || count > *size - from) {
        hp_status(req, STATUS_OUTSIDE);
        send_text(req, "That range is outside the flash.\n");
        return false;
    }
    *at = from;
    *length = count;
    return true;
}

/* Stream the flash chip, bootloader and partition table included, exactly as
 * it reads: the whole chip, or the range asked for.  Read-only. */
static int flash_handler(hp_req *req)
{
    uint32_t at, length, size;
    if (!read_range(req, &at, &length, &size)) {
        return 0;
    }
    char size_text[12];
    snprintf(size_text, sizeof(size_text), "%lu", (unsigned long)size);
    hp_type(req, "application/octet-stream");
    hp_header(req, "Cache-Control", "no-store");
    hp_header(req, "X-Flash-Size", size_text);
    for (uint32_t offset = 0; offset < length; offset += sizeof(core_buffer)) {
        uint32_t chunk = length - offset < sizeof(core_buffer) ? length - offset : sizeof(core_buffer);
        if (!plat_flash_read(at + offset, core_buffer, chunk) || hp_chunk(req, core_buffer, chunk) != 0) {
            /* End without the final chunk so the host sees a broken transfer. */
            return -1;
        }
    }
    return hp_chunk(req, NULL, 0);
}

/* The SHA-256 of the whole flash chip, or of the range asked for, read here,
 * in lower-case hex, so the host can check what /flash sent it, or what it
 * wrote, byte for byte.  Read-only. */
static int flash_sha256_handler(hp_req *req)
{
    uint32_t at, length, size;
    if (!read_range(req, &at, &length, &size)) {
        return 0;
    }
    char text[66];
    if (!flash_digest(at, length, text)) {
        hp_status(req, STATUS_FAILED);
        return send_text(req, "Could not read the flash.\n");
    }
    text[64] = '\n';
    text[65] = 0;
    char size_text[12];
    snprintf(size_text, sizeof(size_text), "%lu", (unsigned long)size);
    hp_type(req, "text/plain");
    hp_header(req, "Cache-Control", "no-store");
    hp_header(req, "X-Flash-Size", size_text);
    return send_text(req, text);
}

/* ---- what it says ---- */

/* What the last Wi-Fi details given came to (POST /wifi), as /status and the
 * page say it after "wifi given: "; NULL where none were given.  The computer
 * goes by these words (helper_protocol.GIVEN_*; a test keeps them alike). */
static const char *given_text(void)
{
    switch (s_given) {
    case GIVEN_TRYING: return "trying";
    case GIVEN_JOINED: return "joined";
    case GIVEN_NOT_FOUND: return "not joined: no network of that name";
    case GIVEN_REFUSED: return "not joined: refused, the password may be wrong";
    case GIVEN_NO_ADDRESS: return "not joined: the network gave no address";
    case GIVEN_FAILED: return "not joined";
    case GIVEN_UNHEARD: return "not joined: it joined, but nothing reached it there, as on a guest network";
    default: return NULL;
    }
}

#if HELPER_PAGE
static const char INDEX_HEAD[] =
    "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
    "<title>Autoflash bridge</title>"
    "<style>body{font:16px system-ui;max-width:42rem;margin:3rem auto;padding:0 1rem}"
    "button{padding:.7rem 1rem}code{background:#eee;padding:.1rem .3rem}</style>"
    "<h1>Autoflash bridge</h1>";
/* Wi-Fi details typed here go to POST /wifi, as the computer sends them. */
static const char INDEX_WIFI[] =
    "<h2>Your Wi-Fi</h2><form method=post action=/wifi>"
    "<p><input name=ssid placeholder=Name maxlength=32 required> "
    "<input name=password type=password placeholder=Password maxlength=64> "
    "<button>Join it</button></form><p>";

static int root_handler(hp_req *req)
{
    hp_type(req, "text/html");
    hp_header(req, "Cache-Control", "no-store");
    const char *given = given_text();
    const char *parts[] = {INDEX_HEAD, plat_page_fallback(), INDEX_WIFI,
                           given != NULL ? "The last details given: " : "", given != NULL ? given : "",
                           plat_page_form()};
    for (size_t i = 0; i < sizeof(parts) / sizeof(parts[0]); i++) {
        if (parts[i][0] == 0) {
            continue; /* a chunk of nothing ends the answer */
        }
        int err = hp_chunk(req, parts[i], strlen(parts[i]));
        if (err != 0) {
            return err;
        }
    }
    return hp_chunk(req, NULL, 0);
}
#endif

void core_info_add(info_t *info, const char *format, ...)
{
    if (info->used >= info->room) {
        return;
    }
    va_list args;
    va_start(args, format);
    int added = vsnprintf(info->text + info->used, info->room - info->used, format, args);
    va_end(args);
    info->used += added > 0 ? (size_t)added : 0;
}

/* What a backup cannot tell, as plain "name: value" lines, and what the
 * computer goes by on every chip: the table a write names, this helper's own
 * image, the most it writes at once, and where the run's record goes.
 * Read-only: nothing here writes flash or sets a pin, and no Wi-Fi details
 * or whole MAC are in it. A platform's plat_info_chip may still say what
 * identifies the chip - the ESP8266's chip id is its MAC's last three
 * bytes, said with its flash id - so the computer never sends /info on, or
 * logs it where it would leave the computer. */
static int info_handler(hp_req *req)
{
    info_t info = {.text = core_buffer, .used = 0, .room = sizeof(core_buffer)};
    core_info_add(&info, BRIDGE_NAME "\n");
    plat_info_chip(&info);
    core_info_add(&info, "partition table: 0x%lx\n", (unsigned long)plat_table_at());
    char table[65];
    if (flash_digest(plat_table_at(), SECTOR, table)) {
        core_info_add(&info, "partition table sha256: %s\n", table);
    }
    uint32_t own_start, own_end;
    plat_own_image(&own_start, &own_end);
    core_info_add(&info, "own image: 0x%lx to 0x%lx\n", (unsigned long)own_start, (unsigned long)own_end);
    core_info_add(&info, "write limit: %d\n", WRITE_LIMIT);
    uint32_t record;
    if (plat_record_at(&record)) {
        core_info_add(&info, "run record: 0x%lx\n", (unsigned long)record);
    } else {
        core_info_add(&info, "run record: none\n");
    }
    plat_info_slots(&info);

    hp_type(req, "text/plain");
    hp_header(req, "Cache-Control", "no-store");
    return hp_send(req, info.text, info.used < info.room ? info.used : info.room);
}

/* Plain-text state for the host: which networks the bridge is on, and what
 * the last Wi-Fi details given came to.  No Wi-Fi name or password. */
static int status_handler(hp_req *req)
{
    char body[256];
    uint32_t ip = plat_wifi_ip();
    int used;
    if (ip != 0) {
        const uint8_t *octet = (const uint8_t *)&ip;
        used = snprintf(body, sizeof(body), BRIDGE_NAME "\nhome network: joined %d.%d.%d.%d\n", octet[0], octet[1],
                        octet[2], octet[3]);
    } else {
        used = snprintf(body, sizeof(body), BRIDGE_NAME "\nhome network: %s\n",
                        plat_wifi_trying() ? "joining" : "not joined");
    }
    const char *given = given_text();
    if (given != NULL) {
        used += snprintf(body + used, sizeof(body) - used, "wifi given: %s\n", given);
    }
    if (!plat_has_fallback()) {
        snprintf(body + used, sizeof(body) - used, "fallback: none - nothing but this helper would start\n");
    }
    hp_type(req, "text/plain");
    hp_header(req, "Cache-Control", "no-store");
    return send_text(req, body);
}

/* ---- writing: the computer plans each byte; this checks and carries it out ---- */

/* Whether a write of [at, at + length) is one this helper may do, given the
 * table the request names; the reason in `why` where not. */
static bool writable(uint32_t at, uint32_t length, bool whole, const char *table, char *why, size_t room)
{
    uint32_t size = 0;
    if (!plat_flash_size(&size)) {
        snprintf(why, room, "Could not read the flash size. Nothing was written.\n");
        return false;
    }
    if (at % SECTOR != 0 || length == 0 || at > size || length > size - at) {
        snprintf(why, room, "0x%lx+0x%lx is not whole sectors inside the flash. Nothing was written.\n",
                 (unsigned long)at, (unsigned long)length);
        return false;
    }
    uint32_t own_start, own_end;
    plat_own_image(&own_start, &own_end);
    if (at < own_end && own_start < at + length) {
        snprintf(why, room, "0x%lx+0x%lx reaches this helper's own image, 0x%lx to 0x%lx. Nothing was written.\n",
                 (unsigned long)at, (unsigned long)length, (unsigned long)own_start, (unsigned long)own_end);
        return false;
    }
    if (!plat_may_write(at, length, whole, why, room)) {
        return false;
    }
    char found[65];
    if (!flash_digest(plat_table_at(), SECTOR, found) || strcmp(found, table) != 0) {
        snprintf(why, room, "The partition table is %.64s, not the %.64s this was planned for. Nothing was written.\n",
                 found, table);
        return false;
    }
    return true;
}

/* Whether [at, at + length) lies in this helper's own region past its image
 * (plat_tail): no other firmware is there, so a write there needs no
 * plat_before_write, and nothing of the stock firmware's changes for it - the
 * run's record of itself goes there (tools/autoflash/run_record.py) before
 * the backup is read. */
static bool in_own_tail(uint32_t at, uint32_t length)
{
    uint32_t start, end;
    return plat_tail(&start, &end) && at >= start && at <= end && length <= end - at;
}

/* Whether the sector at `at` holds `want`, or is clear where `want` is NULL. */
static bool sector_is(uint32_t at, const uint8_t *want)
{
    if (!plat_flash_read(at, s_read, SECTOR)) {
        return false;
    }
    if (want != NULL) {
        return memcmp(s_read, want, SECTOR) == 0;
    }
    for (size_t i = 0; i < SECTOR; i++) {
        if (s_read[i] != 0xFF) {
            return false;
        }
    }
    return true;
}

/* One sector erased and written, the bytes that make it count last
 * (plat_write_last): a power cut part way leaves none of them there rather
 * than part of what they begin. */
static bool put_sector(uint32_t at, const uint8_t *data)
{
    const uint32_t first = plat_write_last(at);
    plat_wrote();
    bool done = plat_flash_erase(at, SECTOR);
    if (done && plat_vital(at)) {
        /* What the device starts on is broken until this write is done: said,
         * so a power cut can be told to have landed inside it. */
        log_info("erased 0x%lx", (unsigned long)at);
    }
    if (done) {
        done = plat_flash_write(at + first, data + first, SECTOR - first);
    }
    if (done && first != 0) {
        done = plat_flash_write(at, data, first);
    }
    return done;
}

/* Each sector of `data` not already there erased and written: so a write done
 * again, or one carried on, rewrites only what is not right yet.  The number
 * of sectors written, or -1. */
int core_put_sectors(uint32_t at, const uint8_t *data, uint32_t length)
{
    int written = 0;
    for (uint32_t offset = 0; offset < length; offset += SECTOR) {
        breathe();
        if (sector_is(at + offset, data + offset)) {
            continue;
        }
        if (!put_sector(at + offset, data + offset)) {
            return -1;
        }
        written++;
    }
    return written;
}

bool core_reads_back(uint32_t at, const uint8_t *data, uint32_t length)
{
    for (uint32_t offset = 0; offset < length; offset += SECTOR) {
        breathe();
        if (!sector_is(at + offset, data + offset)) {
            return false;
        }
    }
    return true;
}

/* POST /write?at=&sha256=&table=[&whole=1]: the body, at most WRITE_LIMIT
 * bytes, to `at`, the rest of its last sector erased.  Received whole and
 * checked against `sha256` before anything is written; then each sector not
 * already right is written, and all of it read back.  `whole`, for the
 * bootloader, a table, the boot selection or the identity: the old bytes are
 * kept first, and put back if it does not read back right.  This helper is
 * made the next start first (plat_before_write), but not for a write in its
 * own region past its image (in_own_tail). */
static int write_handler(hp_req *req)
{
    char query[200], sha[65], table[65];
    uint32_t at = 0, whole = 0;
    if (hp_query(req, query, sizeof(query)) != 0 || !query_number(query, "at", &at) ||
        !query_digest(query, "sha256", sha) || !query_digest(query, "table", table)) {
        return core_refuse(req, STATUS_MALFORMED, "A write is at=, sha256= and table=. Nothing was written.\n");
    }
    query_number(query, "whole", &whole);
    if (hp_body_length(req) == 0 || hp_body_length(req) > WRITE_LIMIT) {
        return core_refuse(req, STATUS_MALFORMED, "A write is 1 to %d bytes. Nothing was written.\n", WRITE_LIMIT);
    }
    const uint32_t length = hp_body_length(req);
    const uint32_t span = (length + SECTOR - 1) / SECTOR * SECTOR;
    char why[256];
    if (!writable(at, span, whole != 0, table, why, sizeof(why))) {
        /* Its body unread: the server reads and drops it once this returns
         * (on ESP-IDF, httpd_req_delete), so the refusal reaches the computer
         * whole. */
        return core_refuse(req, STATUS_UNSAFE, "%s", why);
    }

    size_t received = 0;
    int quiet = 0;
    while (received < length) {
        int got = hp_recv(req, s_block + received, length - received);
        if (got == HP_TIMEOUT && ++quiet < UPLOAD_QUIET_TIMEOUTS) {
            continue;
        }
        if (got <= 0) {
            return core_refuse(req, STATUS_CUT_OFF, "The write was cut off. Nothing was written.\n");
        }
        quiet = 0;
        received += (size_t)got;
    }
    memset(s_block + length, 0xFF, span - length);
    unsigned char digest[32];
    char got[65];
    core_sha256(s_block, length, digest);
    hex(digest, sizeof(digest), got);
    if (strcmp(got, sha) != 0) {
        return core_refuse(req, STATUS_SPOILT, "The bytes arrived as %.64s, not %.64s. Nothing was written.\n", got,
                           sha);
    }
    log_info("writing 0x%lx+0x%lx", (unsigned long)at, (unsigned long)length);
    if (!in_own_tail(at, span) && !plat_before_write(at)) {
        return core_refuse(req, STATUS_FAILED, "Could not make this helper the next start. Nothing was written.\n");
    }

    uint8_t *old = NULL;
    if (whole) {
        old = malloc(span);
        if (old == NULL || !plat_flash_read(at, old, span)) {
            free(old);
            return core_refuse(req, STATUS_FAILED, "Could not keep the old bytes. Nothing was written.\n");
        }
    }
    int written = core_put_sectors(at, s_block, span);
    if (written < 0 || !core_reads_back(at, s_block, span)) {
        bool back = old != NULL && core_put_sectors(at, old, span) >= 0 && core_reads_back(at, old, span);
        free(old);
        return core_refuse(req, STATUS_FAILED, "0x%lx did not read back as written%s.\n", (unsigned long)at,
                           old == NULL ? "; write it again"
                           : back      ? "; the old bytes are back"
                                       : "; the old bytes could not be put back");
    }
    free(old);
    log_info("wrote 0x%lx+0x%lx: %d of %lu sectors", (unsigned long)at, (unsigned long)length, written,
             (unsigned long)(span / SECTOR));
    char body[160];
    snprintf(body, sizeof(body), "written: %d of %lu sectors\nsha256: %s\n", written, (unsigned long)(span / SECTOR),
             sha);
    hp_type(req, "text/plain");
    return send_text(req, body);
}

/* POST /erase?at=&len=&table=: the range cleared, sectors already clear left
 * alone, then checked clear.  Never below plat_erase_from: nothing there is
 * erased, only written whole. */
static int erase_handler(hp_req *req)
{
    char query[200], table[65];
    uint32_t at = 0, length = 0;
    if (hp_query(req, query, sizeof(query)) != 0 || !query_number(query, "at", &at) ||
        !query_number(query, "len", &length) || !query_digest(query, "table", table)) {
        return core_refuse(req, STATUS_MALFORMED, "An erase is at=, len= and table=. Nothing was erased.\n");
    }
    char why[256];
    if (length % SECTOR != 0 || at < plat_erase_from()) {
        return core_refuse(req, STATUS_UNSAFE, "An erase is whole sectors from 0x%lx on. Nothing was erased.\n",
                           (unsigned long)plat_erase_from());
    }
    if (!writable(at, length, false, table, why, sizeof(why))) {
        return core_refuse(req, STATUS_UNSAFE, "%s", why);
    }
    if (!in_own_tail(at, length) && !plat_before_write(at)) {
        return core_refuse(req, STATUS_FAILED, "Could not make this helper the next start. Nothing was erased.\n");
    }
    int erased = 0;
    for (uint32_t offset = 0; offset < length; offset += SECTOR) {
        breathe();
        if (sector_is(at + offset, NULL)) {
            continue;
        }
        plat_wrote();
        if (!plat_flash_erase(at + offset, SECTOR) || !sector_is(at + offset, NULL)) {
            return core_refuse(req, STATUS_FAILED, "0x%lx did not erase; erase it again.\n",
                               (unsigned long)(at + offset));
        }
        erased++;
    }
    char body[96];
    snprintf(body, sizeof(body), "erased: %d of %lu sectors\n", erased, (unsigned long)(length / SECTOR));
    hp_type(req, "text/plain");
    return send_text(req, body);
}

static void delayed_restart(void *unused)
{
    (void)unused;
    plat_sleep_ms(RESTART_AFTER_MS);
    plat_restart();
}

bool core_restart_soon(void)
{
    return plat_task("restart", RESTART_STACK, delayed_restart);
}

/* Whether the query says again=1: a restart as switching the device off and
 * on would make, whatever starts next (restart_handler).  It names nothing
 * to start, so a restart into a slot or link named in the query, should a
 * platform need one, is a key of its own beside it. */
static bool restart_again(hp_req *req)
{
#if HELPER_RESTART_AGAIN
    char query[32], value[4];
    return hp_query(req, query, sizeof(query)) == 0 && query_value(query, "again", value, sizeof(value)) == QUERY_FOUND &&
           strcmp(value, "1") == 0;
#else
    (void)req; /* left out of this platform's build: refused as plain POST /restart is */
    return false;
#endif
}

static int restart_handler(hp_req *req)
{
    hp_type(req, "text/plain");
    hp_header(req, "Cache-Control", "no-store");
    /* No upload or write can be under way: the server runs every handler on
     * its one task, one request at a time.  On another table than the one it
     * started on (Tasmota's, written whole) the next start is that table's to
     * choose, and this helper never in it.  With again=1 it restarts all the
     * same, as switching the device off and on would, so a run that found the
     * device not taking a step can start it afresh unasked: what starts is
     * what a power cut would start - this helper again, or on a Beken device
     * the bootloader trying a whole image in the slot again - and nothing of
     * the run's record is written, so it is never taken for leaving.  Where
     * that is this helper again, its Wi-Fi sector is kept, as a power cut
     * keeps it, and it rejoins the network with it: only a restart away from
     * the helper erases it. */
    const char *label = NULL;
    uint32_t next_at = 0;
    const bool next = plat_next_start(&label, &next_at);
    char table[65];
    const bool new_table = s_start_table[0] != 0 && flash_digest(plat_table_at(), SECTOR, table) &&
                           strcmp(table, s_start_table) != 0;
    const bool again = restart_again(req);
    if (!next && !new_table && !again) {
        hp_status(req, STATUS_UNSAFE);
        return send_text(req, "The next start would be this bridge again: not restarting.\n");
    }
    if ((next || new_table) && !core_clear_wifi_sector()) {
        hp_status(req, STATUS_FAILED);
        return send_text(req, "The Wi-Fi details did not clear: not restarting.\n");
    }
    if (!core_restart_soon()) {
        hp_status(req, STATUS_UNAVAILABLE);
        return send_text(req, "Could not begin the restart: not restarting.\n");
    }
    char body[96];
    if (again) {
        snprintf(body, sizeof(body), "Restarting, as switching the device off and on would.\n");
    } else if (new_table) {
        snprintf(body, sizeof(body), "Restarting on the new partition table.\n");
    } else {
        snprintf(body, sizeof(body), "Restarting into %s at 0x%08lx.\n", label, (unsigned long)next_at);
    }
    log_info("%s", body);
    return send_text(req, body);
}

/* ---- the Wi-Fi sector ---- */

/* The station details in this helper's Wi-Fi sector, where they check: never
 * logged, and the copy read cleared. */
static bool read_wifi_sector(wifi_details_t *details)
{
    uint32_t at;
    if (!plat_wifi_sector(&at) || !plat_flash_read(at, s_read, SECTOR)) {
        return false;
    }
    unsigned char digest[32];
    core_sha256(s_read, WIFI_DIGEST_AT, digest);
    const uint8_t ssid_length = s_read[8], password_length = s_read[9];
    const bool found = memcmp(s_read, WIFI_MAGIC, strlen(WIFI_MAGIC)) == 0 && ssid_length >= 1 &&
                       ssid_length <= sizeof(details->ssid) && password_length <= sizeof(details->password) &&
                       memcmp(digest, s_read + WIFI_DIGEST_AT, sizeof(digest)) == 0;
    if (found) {
        memcpy(details->ssid, s_read + WIFI_SSID_AT, ssid_length); /* 32 bytes may fill it, with no NUL */
        memcpy(details->password, s_read + WIFI_PASSWORD_AT, password_length);
    }
    memset(s_read, 0, sizeof(s_read));
    return found;
}

/* This helper's Wi-Fi sector erased - on SPI NOR flash an erase leaves
 * nothing of what was there - and read back clear: true once it is, or where
 * there is none.  The last thing before a restart of its own. */
bool core_clear_wifi_sector(void)
{
    uint32_t at;
    if (!plat_wifi_sector(&at) || sector_is(at, NULL)) {
        return true;
    }
    if (!plat_flash_erase(at, SECTOR) || !sector_is(at, NULL)) {
        log_warn("Wi-Fi details at 0x%lx did not clear", (unsigned long)at);
        return false;
    }
    log_info("Wi-Fi details cleared at 0x%lx", (unsigned long)at);
    return true;
}

/* ---- Wi-Fi: the home network, its own, and details given ---- */

/* Raise the bridge's own network once the home network has given the bridge
 * no address for STA_WINDOW_MS - at start-up, or after losing it - so there
 * is always a way in.  On its own network, it tries the home network again
 * every HOME_RETRY_EVERY_MS while nobody is joined to it - a router back
 * after a restart is found again, and the run goes on there - and goes back
 * to its own if that fails.  Never both at once: on one radio, the joined
 * network dropped out while the bridge's own was up (v5). */
static void own_network(void)
{
    plat_wifi_own();
    log_info("AP ready: %s", s_name);
}

/* Whether the home network gives an address within `ms`. */
static bool joined_within(uint32_t ms)
{
    for (uint32_t waited = 0; plat_wifi_ip() == 0 && waited < ms; waited += 500) {
        plat_sleep_ms(500);
    }
    return plat_wifi_ip() != 0;
}

/* Wait `ms` on the bridge's own network, or less if Wi-Fi details are given. */
static void own_network_for(uint32_t ms)
{
    for (uint32_t waited = 0; !s_try_given && waited < ms; waited += 500) {
        plat_sleep_ms(500);
    }
}

/* What a try that did not join came to, by the station's last reason. */
static given_t given_failure(uint8_t reason)
{
    if (reason == 0) {
        return GIVEN_NO_ADDRESS;
    }
    switch (plat_wifi_failure(reason)) {
    case JOIN_NOT_FOUND: return GIVEN_NOT_FOUND;
    case JOIN_REFUSED: return GIVEN_REFUSED;
    default: return GIVEN_FAILED;
    }
}

/* The Wi-Fi details given (POST /wifi) tried, once its answer has gone: kept
 * for the home network if they join, the details before kept otherwise, and
 * what came of it said by s_given.  True when joined.  Not joined, the home
 * network is tried again where `home_after`, as at start-up, the bridge's own
 * raised where not: one or the other, never its own raised and dropped at
 * once - a stop just after a start, which ESP-IDF's handler of that start may
 * meet halfway ("netstack cb reg failed", ESP_ERR_WIFI_STOP_STATE). */
static bool try_given(bool home_after)
{
    plat_sleep_ms(GIVEN_AFTER_MS);
    static wifi_details_t details;
    plat_lock();
    details = s_given_config;
    memset(&s_given_config, 0, sizeof(s_given_config));
    s_try_given = false;
    plat_unlock();
    log_info("trying the Wi-Fi details given");
    plat_wifi_home(&details);
    if (joined_within(GIVEN_TRY_MS)) {
        s_before_config = s_sta_config;
        s_had_home = s_have_home;
        s_heard = false;
        s_given_unheard = true;
        s_sta_config = details;
        s_have_home = true;
        s_given = GIVEN_JOINED;
        memset(&details, 0, sizeof(details));
        log_info("joined with the Wi-Fi details given");
        return true;
    }
    memset(&details, 0, sizeof(details));
    const uint8_t reason = plat_wifi_reason();
    s_given = given_failure(reason);
    if (home_after) {
        log_warn("the Wi-Fi details given did not join (reason %u); the home network again", reason);
        plat_wifi_home(&s_sta_config);
    } else {
        log_warn("the Wi-Fi details given did not join (reason %u); the bridge's own again", reason);
        own_network();
    }
    return false;
}

static void station_watch(void *unused)
{
    (void)unused;
    for (;;) {
        if (s_have_home) {
            uint32_t without = 0, unheard = 0;
            while (!s_try_given && without < STA_WINDOW_MS && !(s_given_unheard && unheard >= GIVEN_UNHEARD_MS)) {
                plat_sleep_ms(1000);
                without = plat_wifi_ip() != 0 ? 0 : without + 1000;
                s_given_unheard = s_given_unheard && !s_heard;
                unheard += 1000;
            }
            if (s_try_given) {
                try_given(true);
                continue;
            }
            if (s_given_unheard) {
                s_given_unheard = false;
                s_sta_config = s_before_config;
                s_have_home = s_had_home;
                memset(&s_before_config, 0, sizeof(s_before_config));
                s_given = GIVEN_UNHEARD;
                log_warn("nothing reached the bridge with the Wi-Fi details given; the bridge's own again");
            } else {
                log_warn("no address on the home network; raising the bridge's own");
            }
            own_network();
        }
        for (;;) {
            own_network_for(HOME_RETRY_EVERY_MS);
            if (s_try_given) {
                if (try_given(false)) {
                    break;
                }
                continue;
            }
            if (!s_have_home || plat_wifi_own_joined()) {
                continue; /* nothing to try, or someone is using the bridge's own network */
            }
            log_info("nobody on the bridge's own network; trying the home network again");
            plat_wifi_home(&s_sta_config);
            if (joined_within(HOME_RETRY_FOR_MS)) {
                log_info("back on the home network; the bridge's own is down");
                break; /* watch it again, as at start-up */
            }
            log_warn("still no home network; the bridge's own again");
            own_network();
        }
    }
}

/* POST /wifi, form-encoded ssid= and password=, from the helper's page or the
 * computer: Wi-Fi details to join, tried at once (station_watch) once this
 * answer has gone, the bridge's own network down while they are.  Kept in
 * memory alone, and only once they join: a restart forgets them, and the
 * computer sends them again.  What came of it is on /status ("wifi given").
 * Neither the name nor the password is logged or sent back. */
static int wifi_handler(hp_req *req)
{
    static char body[GIVEN_BODY_MOST + 1];
    static char ssid[3 * 32 + 1], password[3 * 64 + 1];
    const size_t length = hp_body_length(req);
    if (length == 0 || length > GIVEN_BODY_MOST) {
        return core_refuse(req, STATUS_MALFORMED, "Wi-Fi details are ssid= and password=, form-encoded.\n");
    }
    size_t received = 0;
    while (received < length) {
        int got = hp_recv(req, body + received, length - received);
        if (got <= 0) {
            return core_refuse(req, STATUS_CUT_OFF, "The details were cut off. Nothing was tried.\n");
        }
        received += (size_t)got;
    }
    body[received] = 0;
    password[0] = 0;
    const bool well_formed = query_value(body, "ssid", ssid, sizeof(ssid)) == QUERY_FOUND &&
                             query_value(body, "password", password, sizeof(password)) != QUERY_CUT &&
                             form_decode(ssid) && form_decode(password);
    const size_t ssid_len = strlen(ssid), password_len = strlen(password);
    memset(body, 0, sizeof(body));
    if (!well_formed || ssid_len == 0 || ssid_len > 32 || (password_len > 0 && password_len < 8) || password_len > 64) {
        memset(password, 0, sizeof(password));
        return core_refuse(req, STATUS_MALFORMED, "A Wi-Fi name is 1 to 32 bytes, a password none or 8 to 64. "
                           "Nothing was tried.\n");
    }
    bool taken = false;
    plat_lock();
    if (!s_try_given && s_given != GIVEN_TRYING) {
        memset(&s_given_config, 0, sizeof(s_given_config));
        memcpy(s_given_config.ssid, ssid, ssid_len);
        memcpy(s_given_config.password, password, password_len);
        s_given = GIVEN_TRYING;
        s_try_given = taken = true;
    }
    plat_unlock();
    memset(password, 0, sizeof(password));
    if (!taken) {
        return core_refuse(req, STATUS_UNAVAILABLE, "Details given earlier are being tried. Nothing was tried.\n");
    }
    char reply[200];
    snprintf(reply, sizeof(reply), "Trying them for %d s; the bridge's own network goes meanwhile. Joined, it "
             "stays on that network; if not, it comes back here, and /status says why.\n", GIVEN_TRY_MS / 1000);
    hp_status(req, STATUS_TRYING);
    hp_type(req, "text/plain");
    return send_text(req, reply);
}

/* Each connection made to the helper: one while it is on a home network
 * (never both at once) reached it there, which keeps the details given. */
void core_connection_opened(void)
{
    if (plat_wifi_ip() != 0) {
        s_heard = true;
    }
}

void core_joined(uint32_t ip)
{
    const uint8_t *octet = (const uint8_t *)&ip;
    log_info("joined the home network: %d.%d.%d.%d", octet[0], octet[1], octet[2], octet[3]);
}

const hp_route core_routes[] = {
#if HELPER_PAGE
    {"/", false, root_handler},
#endif
    {"/status", false, status_handler},
    {"/wifi", true, wifi_handler},
    {"/flash", false, flash_handler},
    {"/flash-sha256", false, flash_sha256_handler},
    {"/info", false, info_handler},
    {"/write", true, write_handler},
    {"/erase", true, erase_handler},
    {"/restart", true, restart_handler},
};
const size_t core_route_count = sizeof(core_routes) / sizeof(core_routes[0]);

void core_start(void)
{
    if (!flash_digest(plat_table_at(), SECTOR, s_start_table)) {
        s_start_table[0] = 0; /* unreadable: no table read later counts as another */
    }
    /* Named after the device's own Wi-Fi MAC, on the home network and as its
     * own, as each firmware of the conversion is - and its own is open. */
    uint8_t mac[6];
    plat_mac(mac);
    snprintf(s_name, sizeof(s_name), BRIDGE_NAME_FORMAT, mac[4], mac[5]);

    /* The station too, without the stock Wi-Fi: details may be given later. */
    wifi_details_t station = {0};
    s_have_home = read_wifi_sector(&station) || plat_stock_wifi(&station);
    plat_wifi_init(s_name);
    if (s_have_home) {
        s_sta_config = station;
    }
    plat_wifi_start(s_have_home ? &station : NULL);
    memset(&station, 0, sizeof(station));
    if (s_have_home) {
        log_info("joining the home network; own network only if that fails");
    } else {
        log_info("AP ready: %s", s_name);
    }
    plat_task("sta_watch", WATCH_STACK, station_watch);
}
