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
 * own network.  A restart into itself again (again=1, or into= one of its own
 * links) keeps it, as a power cut does.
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
               GIVEN_FAILED, GIVEN_UNHEARD, GIVEN_WPA3_ONLY, GIVEN_PMF_REQUIRED } given_t;
static volatile given_t s_given;
/* What the network given asks to join, as the try found it, joined or not
 * (network_security). */
static volatile wifi_security_t s_given_security;
/* What the home network asks, found by a scan the first time /status is
 * asked once it is joined, and kept until the station is set to join again
 * (join_home): SECURITY_UNKNOWN until then. */
static volatile wifi_security_t s_home_security;
static volatile bool s_home_scanned;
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
    const int got = hp_query(req, query, sizeof(query));
    if (got == HP_QUERY_CUT) {
        hp_status(req, STATUS_MALFORMED);
        send_text(req, "A range is at= and len=, in bytes.\n");
        return false; /* never the whole flash for a range cut short */
    }
    if (got == 0) {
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
    case GIVEN_WPA3_ONLY: return "not joined: it offers WPA3 alone, which this helper cannot join";
    case GIVEN_PMF_REQUIRED:
        return "not joined: it requires protected management frames, which this helper cannot join";
    default: return NULL;
    }
}

/* A network's security as /status says it, after what came of it, "(...)";
 * NULL where it is not known.  The computer goes by these words
 * (helper_protocol.SECURITIES; a test keeps them alike). */
const char *core_security_text(wifi_security_t security)
{
    switch (security) {
    case SECURITY_OPEN: return "open";
    case SECURITY_WEP: return "wep";
    case SECURITY_WPA: return "wpa";
    case SECURITY_WPA2: return "wpa2";
    case SECURITY_WPA2_WPA3: return "wpa2/wpa3";
    case SECURITY_WPA2_PMF: return "wpa2-pmf";
    case SECURITY_WPA3: return "wpa3-only";
    default: return NULL;
    }
}

/* How much each kind asks of a station, least first, 0 for not known: by a
 * switch, as the enum's values are in the order the kinds were added. */
static int security_rank(wifi_security_t security)
{
    switch (security) {
    case SECURITY_OPEN: return 1;
    case SECURITY_WEP: return 2;
    case SECURITY_WPA: return 3;
    case SECURITY_WPA2: return 4;
    case SECURITY_WPA2_WPA3: return 5;
    case SECURITY_WPA2_PMF: return 6;
    case SECURITY_WPA3: return 7;
    default: return 0;
    }
}

/* What a network asks, from what each of its access points asks: the least of
 * them, as a station that can join any of them joins one that asks least.
 * A network some of whose access points offer WPA3 and others WPA2 is in
 * transition mode as a whole, WPA2 or WPA3 (SECURITY_WPA2_WPA3), and WPA3
 * alone only where every one asks it.  One that requires protected management
 * frames is no transition mode: SAE beside it or not, it is not told apart.
 * SECURITY_UNKNOWN where none is told. */
static wifi_security_t least_security(const wifi_security_t *found, int count)
{
    wifi_security_t least = SECURITY_UNKNOWN;
    bool sae = false;
    for (int i = 0; i < count; i++) {
        if (security_rank(found[i]) == 0) {
            continue;
        }
        sae = sae || found[i] == SECURITY_WPA2_WPA3 || found[i] == SECURITY_WPA3;
        if (least == SECURITY_UNKNOWN || security_rank(found[i]) < security_rank(least)) {
            least = found[i];
        }
    }
    return least == SECURITY_WPA2 && sae ? SECURITY_WPA2_WPA3 : least;
}

/* ---- an access point's elements, as a platform's scan passes them ---- */

const uint8_t *core_element(const uint8_t *elements, size_t length, uint8_t id, size_t *size)
{
    for (size_t at = 0; at + 2 <= length && at + 2 + elements[at + 1] <= length; at += 2 + elements[at + 1]) {
        if (elements[at] == id) {
            *size = elements[at + 1];
            return elements + at + 2;
        }
    }
    return NULL;
}

/* The key managements of an RSN element (802.11-2024 9.4.2.23.3, the AKM
 * suite selectors under 00-0F-AC) that say a station joins by PSK or SAE: PSK
 * 2, and SAE 8 or, with a group-dependent hash, 24 (SAE-EXT-KEY, as
 * hostapd's WPA_KEY_MGMT_SAE_EXT_KEY).  Their FT and SHA-256 forms (PSK's 4
 * and 6, SAE's 9 and 25) count only beside them, as a router offers them:
 * alone, a station would have to do FT or the SHA-256 handshake, which no
 * layer knows it does - so they are passed over, as 802.1X's and OWE's.  But
 * for PSK's alone with management frame protection required: that decides
 * it, a station needing PMF to join it whatever else it does. */
static const uint8_t RSN_OUI[3] = {0x00, 0x0f, 0xac};
#define RSN_VERSION 1
#define AKM_PSK 2
#define AKM_FT_PSK 4
#define AKM_PSK_SHA256 6
#define AKM_SAE 8
#define AKM_SAE_EXT_KEY 24
/* Management frame protection required, in the RSN capabilities: it counts
 * whether capable (bit 7) is set beside it or not, as hostapd takes it. */
#define RSN_MFPR 0x0040

/* Read strictly: unknown where the version is not 1, where the element stops
 * anywhere before its key managements end, or where it offers neither PSK
 * nor SAE (802.1X, OWE, FT or SHA-256 alone, but PSK's with MFPR, which is
 * wpa2-pmf).  Capabilities cut off, or not
 * there, are read as no MFPR, as the standard's default. */
wifi_security_t core_rsn_security(const uint8_t *rsn, size_t length)
{
    /* version, group cipher, then the pairwise ciphers and the key
     * managements, each a count and as many suites */
    size_t at = 2 + 4;
    if (length < at + 2 || (rsn[0] | rsn[1] << 8) != RSN_VERSION) {
        return SECURITY_UNKNOWN;
    }
    at += 2 + 4 * (size_t)(rsn[at] | rsn[at + 1] << 8);
    if (length < at + 2) {
        return SECURITY_UNKNOWN;
    }
    const size_t managements = (size_t)(rsn[at] | rsn[at + 1] << 8);
    at += 2;
    if (length < at + 4 * managements) {
        return SECURITY_UNKNOWN;
    }
    bool psk = false, psk_form = false, sae = false;
    for (size_t i = 0; i < managements; i++, at += 4) {
        if (memcmp(rsn + at, RSN_OUI, sizeof(RSN_OUI)) == 0) {
            psk = psk || rsn[at + 3] == AKM_PSK;
            psk_form = psk_form || rsn[at + 3] == AKM_FT_PSK || rsn[at + 3] == AKM_PSK_SHA256;
            sae = sae || rsn[at + 3] == AKM_SAE || rsn[at + 3] == AKM_SAE_EXT_KEY;
        }
    }
    const bool required = length >= at + 2 && ((rsn[at] | rsn[at + 1] << 8) & RSN_MFPR) != 0;
    if (!psk && !sae) {
        return psk_form && required ? SECURITY_WPA2_PMF : SECURITY_UNKNOWN;
    }
    if (!psk) {
        return SECURITY_WPA3;
    }
    if (required) {
        return SECURITY_WPA2_PMF;
    }
    return sae ? SECURITY_WPA2_WPA3 : SECURITY_WPA2;
}

/* The access points of a home network a scan keeps, the rest left: a home
 * network has a few at most. */
#define SCAN_MOST 8

/* What the network `network` names asks, from a scan for it (plat_wifi_scan),
 * joined or not: never the joined link's own security, which on a router in
 * transition mode says SAE, what was negotiated. */
static wifi_security_t network_security(const wifi_details_t *network)
{
    wifi_security_t found[SCAN_MOST];
    const int count = plat_wifi_scan(network, found, SCAN_MOST);
    return least_security(found, count < 0 ? 0 : count > SCAN_MOST ? SCAN_MOST : count);
}

/* The station set to join `details`, as the home network: what that network
 * asks is scanned for again once it is joined (s_home_scanned). */
static void join_home(const wifi_details_t *details)
{
    s_home_scanned = false;
    plat_wifi_home(details);
}

/* Whether this helper's own Wi-Fi joins every kind of network: ESP-IDF's and
 * LibreTiny's do, and for them cannot_join folds away. */
#define JOINS_EVERY_KIND (HELPER_JOINS_WPA3 && HELPER_JOINS_PMF)

/* What this helper's own Wi-Fi cannot join, by what a network asks: why not,
 * GIVEN_NONE where it can. */
static given_t unjoinable(wifi_security_t security)
{
    if (!HELPER_JOINS_WPA3 && security == SECURITY_WPA3) {
        return GIVEN_WPA3_ONLY;
    }
    if (!HELPER_JOINS_PMF && security == SECURITY_WPA2_PMF) {
        return GIVEN_PMF_REQUIRED;
    }
    return GIVEN_NONE;
}

/* With the station just set to join `details`, where this helper cannot join
 * every kind of network: what the network asks scanned for at once (into
 * `security`), and the try begun again where it can join it and the scan
 * stopped it - not where the platform answered from the survey it made as it
 * set the station to join, the try going on (the ESP8266's).  Why it cannot,
 * GIVEN_NONE where it can or has joined meanwhile.  So a
 * network it cannot join is said within a scan, not after a try's whole
 * time, and the helper's own network is not dropped for it longer.  Used
 * where the station starts to join of itself: details given (try_given), the
 * home network at start-up (station_watch's first pass) and on the retries
 * from its own; never on the way back to the home network after details
 * given did not join, as that network was joined before. */
static given_t cannot_join(const wifi_details_t *details, wifi_security_t *security)
{
    *security = SECURITY_UNKNOWN;
    if (JOINS_EVERY_KIND) {
        return GIVEN_NONE;
    }
    *security = network_security(details);
    if (plat_wifi_ip() != 0) {
        return GIVEN_NONE;
    }
    const given_t cannot = unjoinable(*security);
    if (cannot == GIVEN_NONE && !plat_wifi_trying()) {
        join_home(details);
    }
    return cannot;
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

/* The same in words, for the page, after "the network asks for ". */
static const char *security_words(wifi_security_t security)
{
    switch (security) {
    case SECURITY_OPEN: return "no password";
    case SECURITY_WEP: return "WEP";
    case SECURITY_WPA: return "WPA";
    case SECURITY_WPA2: return "WPA2";
    case SECURITY_WPA2_WPA3: return "WPA2 or WPA3";
    case SECURITY_WPA2_PMF: return "WPA2 with protected management frames required";
    case SECURITY_WPA3: return "WPA3 alone";
    default: return NULL;
    }
}

static int root_handler(hp_req *req)
{
    hp_type(req, "text/html");
    hp_header(req, "Cache-Control", "no-store");
    const char *given = given_text();
    const char *security = given != NULL && s_given != GIVEN_TRYING ? security_words(s_given_security) : NULL;
    const char *parts[] = {INDEX_HEAD, plat_page_fallback(), INDEX_WIFI,
                           given != NULL ? "The last details given: " : "", given != NULL ? given : "",
                           security != NULL ? "; the network asks for " : "", security != NULL ? security : "",
                           given != NULL ? "." : "", plat_page_form()};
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

bool core_wifi_details(wifi_details_t *details, const void *ssid, size_t ssid_length, const void *password,
                       size_t password_length)
{
    if (ssid_length == 0 || ssid_length > sizeof(details->ssid) || password_length > sizeof(details->password)) {
        return false;
    }
    memset(details, 0, sizeof(*details));
    memcpy(details->ssid, ssid, ssid_length);
    memcpy(details->password, password, password_length);
    return true;
}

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

/* Which start of this helper it is (/info's "boot id"): 16 hex digits,
 * another at each start, which the computer tells a restart by
 * (tools/autoflash/restart.py), as it does Tasmota's by its boot count - a
 * helper back within seconds can answer every look, and looks lost to a
 * Wi-Fi blip are no restart.  Random, not a count kept: memory that outlives
 * a restart (the ESP's RTC memory) starts again at a power cut, so a count
 * there can come back to a number it said before, and one in flash would be
 * a write at every start where not every layout has room of the helper's
 * own.  Made at the first /info, not at the start: by then Wi-Fi is up,
 * which ESP-IDF's generator takes its noise from, and in an emulator whose
 * generator starts the same at every start, the microsecond it is asked
 * differs.  Empty until then. */
static char s_boot_id[17];

static const char *boot_id(void)
{
    if (s_boot_id[0] == 0) {
        uint32_t high = plat_random();
        uint32_t low = plat_random() ^ (uint32_t)plat_uptime_us();
        snprintf(s_boot_id, sizeof(s_boot_id), "%08lx%08lx", (unsigned long)high, (unsigned long)low);
    }
    return s_boot_id;
}

/* What a backup cannot tell, as plain "name: value" lines, and what the
 * computer goes by on every chip: the table a write names, this helper's own
 * image, the most it writes at once, where the run's record goes, and which
 * start this is (boot_id) with how long ago it was, in whole seconds.
 * Read-only: nothing here writes flash or sets a pin, and no Wi-Fi details
 * or whole MAC are in it. A platform's plat_info_chip may still say what
 * identifies the chip - the ESP8266's chip id is its MAC's last three
 * bytes, said with its flash id (firmware/helper/esp8266/README.md) - so
 * the computer never sends /info on, or logs it where it would leave the
 * computer. */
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
    core_info_add(&info, "boot id: %s\nuptime: %lu\n", boot_id(), (unsigned long)(plat_uptime_us() / 1000000));
    plat_info_slots(&info);

    hp_type(req, "text/plain");
    hp_header(req, "Cache-Control", "no-store");
    return hp_send(req, info.text, info.used < info.room ? info.used : info.room);
}

/* Plain-text state for the host, into `body` (`room` bytes, cut short where
 * it does not fit): which networks the bridge is on, and what the last Wi-Fi
 * details given came to.  No Wi-Fi name or password. */
static void status_text(char *body, size_t room)
{
    info_t status = {.text = body, .used = 0, .room = room};
    uint32_t ip = plat_wifi_ip();
    if (ip != 0) {
        if (!s_home_scanned) {
            s_home_security = network_security(&s_sta_config);
            s_home_scanned = true;
        }
        const uint8_t *octet = (const uint8_t *)&ip;
        const char *security = core_security_text(s_home_security);
        core_info_add(&status, BRIDGE_NAME "\nhome network: joined %d.%d.%d.%d%s%s%s\n", octet[0], octet[1],
                      octet[2], octet[3], security != NULL ? " (" : "", security != NULL ? security : "",
                      security != NULL ? ")" : "");
    } else {
        core_info_add(&status, BRIDGE_NAME "\nhome network: %s\n", plat_wifi_trying() ? "joining" : "not joined");
    }
    const char *given = given_text();
    if (given != NULL) {
        const char *security = s_given != GIVEN_TRYING ? core_security_text(s_given_security) : NULL;
        core_info_add(&status, "wifi given: %s%s%s%s\n", given, security != NULL ? " (" : "",
                      security != NULL ? security : "", security != NULL ? ")" : "");
    }
    if (!plat_has_fallback()) {
        core_info_add(&status, "fallback: none - nothing but this helper would start\n");
    }
}

static int status_handler(hp_req *req)
{
    char body[320];
    status_text(body, sizeof(body));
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

/* What a POST /restart asks for (restart_handler): plain, the next start
 * whatever it is; again=1, as switching the device off and on would, what a
 * power cut would start; or into=<address>, this helper's link that begins
 * there, which the platform starts (plat_start_into).  again=1 is the link it
 * runs from, as a power cycle has it: a Beken bootloader trying a whole image
 * in the slot again among it, which into= never is. */
typedef enum { RESTART_PLAIN, RESTART_AGAIN, RESTART_INTO, RESTART_MALFORMED } restart_t;

static restart_t restart_asked(hp_req *req, uint32_t *into)
{
#if HELPER_RESTART_AGAIN
    char query[48], value[4];
    const int got = hp_query(req, query, sizeof(query));
    if (got == HP_QUERY_CUT) {
        return RESTART_MALFORMED; /* into= may be in what was cut: never taken for a plain restart */
    }
    if (got != 0) {
        return RESTART_PLAIN;
    }
    if (query_value(query, "into", value, sizeof(value)) != QUERY_NONE) {
        return query_number(query, "into", into) ? RESTART_INTO : RESTART_MALFORMED;
    }
    return query_value(query, "again", value, sizeof(value)) == QUERY_FOUND && strcmp(value, "1") == 0
               ? RESTART_AGAIN
               : RESTART_PLAIN;
#else
    (void)req; /* left out of this platform's build: refused as plain POST /restart is */
    (void)into;
    return RESTART_PLAIN;
#endif
}

bool core_one_link_start_into(uint32_t at, bool new_table, char *why, size_t room)
{
    uint32_t own_start, own_end;
    plat_own_image(&own_start, &own_end);
    if (new_table) {
        snprintf(why, room, "The partition table is another than this helper started on, and it chooses what "
                 "starts: not restarting.\n");
        return false;
    }
    if (at != own_start) {
        snprintf(why, room, "This helper starts only at 0x%08lx, where it runs: not restarting.\n",
                 (unsigned long)own_start);
        return false;
    }
    return true;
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
     * the run's record is written, so it is never taken for leaving.  With
     * into=, a link of this helper's own, which the platform checks it starts,
     * and nothing else would.  Where what starts is this helper, its Wi-Fi
     * sector is kept, as a power cut keeps it, and it rejoins the network with
     * it: only a restart away from the helper erases it. */
    const char *label = NULL;
    uint32_t next_at = 0, into = 0;
    const bool next = plat_next_start(&label, &next_at);
    char table[65];
    const bool new_table = s_start_table[0] != 0 && flash_digest(plat_table_at(), SECTOR, table) &&
                           strcmp(table, s_start_table) != 0;
    const restart_t asked = restart_asked(req, &into);
    if (asked == RESTART_MALFORMED) {
        return core_refuse(req, STATUS_MALFORMED, "A restart into a link is into=, its address: not restarting.\n");
    }
    char why[160];
    if (asked == RESTART_INTO && next) {
        return core_refuse(req, STATUS_UNSAFE, "The next start is %s at 0x%08lx, not this helper: not restarting.\n",
                           label, (unsigned long)next_at);
    }
    if (asked == RESTART_INTO && !plat_start_into(into, new_table, why, sizeof(why))) {
        return core_refuse(req, STATUS_UNSAFE, "%s", why);
    }
    if (asked == RESTART_PLAIN && !next && !new_table) {
        hp_status(req, STATUS_UNSAFE);
        return send_text(req, "The next start would be this bridge again: not restarting.\n");
    }
    const bool away = asked != RESTART_INTO && (next || new_table);
    if (away && !core_clear_wifi_sector()) {
        hp_status(req, STATUS_FAILED);
        return send_text(req, "The Wi-Fi details did not clear: not restarting.\n");
    }
    if (!core_restart_soon()) {
        hp_status(req, STATUS_UNAVAILABLE);
        return send_text(req, "Could not begin the restart: not restarting.\n");
    }
    char body[96];
    if (asked == RESTART_INTO) {
        snprintf(body, sizeof(body), "Restarting into this helper at 0x%08lx.\n", (unsigned long)into);
    } else if (asked == RESTART_AGAIN) {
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
    join_home(&details);
    wifi_security_t security;
    given_t cannot = cannot_join(&details, &security);
    if (cannot == GIVEN_NONE && joined_within(GIVEN_TRY_MS)) {
        s_before_config = s_sta_config;
        s_had_home = s_have_home;
        s_heard = false;
        s_given_unheard = true;
        s_sta_config = details;
        s_have_home = true;
        s_given_security = s_home_security = network_security(&details);
        s_home_scanned = true;
        s_given = GIVEN_JOINED;
        memset(&details, 0, sizeof(details));
        log_info("joined with the Wi-Fi details given");
        return true;
    }
    const uint8_t reason = plat_wifi_reason();
    if (cannot == GIVEN_NONE) {
        /* Found by a scan, the try stopped: so the computer learns what the
         * network asks even of details that did not join - and where the scan
         * before it could not tell, why. */
        security = network_security(&details);
        cannot = unjoinable(security);
    } else {
        log_warn("the network given asks %s, which this helper cannot join: not tried",
                 core_security_text(security));
    }
    memset(&details, 0, sizeof(details));
    s_given_security = security;
    s_given = cannot != GIVEN_NONE ? cannot : given_failure(reason);
    if (home_after) {
        log_warn("the Wi-Fi details given did not join (reason %u); the home network again", reason);
        join_home(&s_sta_config);
    } else {
        log_warn("the Wi-Fi details given did not join (reason %u); the bridge's own again", reason);
        own_network();
    }
    return false;
}

static void station_watch(void *unused)
{
    (void)unused;
    /* The home network the station started to join (plat_wifi_start): one this
     * helper cannot join raises its own network at once, not after
     * STA_WINDOW_MS. */
    wifi_security_t security;
    given_t cannot = s_have_home ? cannot_join(&s_sta_config, &security) : GIVEN_NONE;
    for (;;) {
        if (s_have_home) {
            uint32_t without = 0, unheard = 0;
            while (cannot == GIVEN_NONE && !s_try_given && without < STA_WINDOW_MS &&
                   !(s_given_unheard && unheard >= GIVEN_UNHEARD_MS)) {
                plat_sleep_ms(1000);
                without = plat_wifi_ip() != 0 ? 0 : without + 1000;
                s_given_unheard = s_given_unheard && !s_heard;
                unheard += 1000;
            }
            if (s_try_given) {
                cannot = GIVEN_NONE;
                try_given(true);
                continue;
            }
            if (cannot != GIVEN_NONE) {
                cannot = GIVEN_NONE;
                log_warn("the home network asks %s, which this helper cannot join; raising the bridge's own",
                         core_security_text(security));
            } else if (s_given_unheard) {
                s_given_unheard = false;
                s_sta_config = s_before_config;
                s_home_scanned = false;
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
            join_home(&s_sta_config);
            if (cannot_join(&s_sta_config, &security) != GIVEN_NONE) {
                log_warn("the home network still asks %s, which this helper cannot join; the bridge's own again",
                         core_security_text(security));
            } else if (joined_within(HOME_RETRY_FOR_MS)) {
                log_info("back on the home network; the bridge's own is down");
                break; /* watch it again, as on its first pass */
            } else {
                log_warn("still no home network; the bridge's own again");
            }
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
        s_given_security = SECURITY_UNKNOWN;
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
