/* The made-up device of fake_platform.h, but for its layout (fake_layout.c,
 * or a platform's own). */

#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "fake_platform.h"

uint8_t fake_flash[FAKE_FLASH_SIZE];
struct fake fake;
static pthread_mutex_t s_lock = PTHREAD_MUTEX_INITIALIZER;

/* Where the station's network gives it an address: 192.168.99.50. */
static const uint8_t ADDRESS[4] = {192, 168, 99, 50};
/* The made-up disconnect reasons the fake radio gives (plat_wifi_failure). */
enum { REASON_REFUSED = 15, REASON_NOT_FOUND = 201 };

void fake_reset(void)
{
    memset(fake_flash, 0xFF, sizeof(fake_flash));
    memset(&fake, 0, sizeof(fake));
    fake.table_at = 0x8000;
    for (int i = 0; i < 0xC0; i++) {
        fake_flash[0x8000 + i] = (uint8_t)(0xAA ^ i); /* a made-up table */
    }
    fake.own_start = 0x210000;
    fake.own_end = 0x2B0000;
    fake.slot_end = 0x400000;
    fake.tail = true;
    fake.fallback = true;
    fake.next = true;
    fake.next_label = "ota_0";
    fake.next_at = 0x20000;
    snprintf(fake.network, sizeof(fake.network), "Home-2G");
    snprintf(fake.password, sizeof(fake.password), "a made-up password");
    fake.router_up = true;
    fake.security = SECURITY_WPA2;
    memcpy(&fake.address, ADDRESS, sizeof(fake.address));
}

void fake_log(char level, const char *format, ...)
{
    if (fake.log_used + 2 >= sizeof(fake.log)) {
        return;
    }
    fake.log[fake.log_used++] = level;
    fake.log[fake.log_used++] = ' ';
    va_list args;
    va_start(args, format);
    int added = vsnprintf(fake.log + fake.log_used, sizeof(fake.log) - fake.log_used, format, args);
    va_end(args);
    fake.log_used += added > 0 ? (size_t)added : 0;
    if (fake.log_used + 1 < sizeof(fake.log)) {
        fake.log[fake.log_used++] = '\n';
        fake.log[fake.log_used] = 0;
    } else {
        fake.log_used = sizeof(fake.log) - 1;
    }
}

bool fake_logged(const char *text)
{
    return strstr(fake.log, text) != NULL;
}

/* ---- the flash ---- */

static bool inside(uint32_t at, uint32_t length)
{
    return at <= FAKE_FLASH_SIZE && length <= FAKE_FLASH_SIZE - at &&
           (fake.bound == 0 || at + length <= fake.bound);
}

#if !FAKE_LAYER_SAYS_SIZE
bool plat_flash_size(uint32_t *size)
{
    *size = FAKE_FLASH_SIZE;
    return true;
}
#endif

bool plat_flash_read(uint32_t at, void *data, uint32_t length)
{
    if (!inside(at, length) || (fake.read_end != 0 && at + length > fake.read_end)) {
        return false;
    }
    memcpy(data, fake_flash + at, length);
    return true;
}

bool plat_flash_erase(uint32_t at, uint32_t length)
{
    if (!inside(at, length) || at % SECTOR != 0 || length % SECTOR != 0) {
        return false;
    }
    if (fake.erase_fails_at != 0 && at <= fake.erase_fails_at && fake.erase_fails_at < at + length) {
        return false;
    }
    memset(fake_flash + at, 0xFF, length);
    return true;
}

bool plat_flash_write(uint32_t at, const void *data, uint32_t length)
{
    if (!inside(at, length)) {
        return false;
    }
    if (fake.write_count < FAKE_WRITES) {
        fake.writes[fake.write_count].at = at;
        fake.writes[fake.write_count].length = length;
    }
    fake.write_count++;
    const uint8_t *bytes = data;
    for (uint32_t i = 0; i < length; i++) {
        fake_flash[at + i] &= bytes[i]; /* NOR flash: a write only clears bits */
    }
    if (fake.spoil_writes > 0 && at <= fake.spoil_at && fake.spoil_at < at + length) {
        fake.spoil_writes--;
        fake_flash[fake.spoil_at] = (uint8_t)(bytes[fake.spoil_at - at] ^ 0x01);
    }
    return true;
}

/* One link, as ESP-IDF's and LibreTiny's helpers have. */
bool plat_start_into(uint32_t at, bool new_table, char *why, size_t room)
{
    return core_one_link_start_into(at, new_table, why, room);
}

bool plat_stock_wifi(wifi_details_t *details)
{
    if (fake.has_stock) {
        *details = fake.stock;
    }
    return fake.has_stock;
}

const char *plat_page_form(void)
{
    return "<p>form</p>";
}

void plat_info_chip(info_t *info)
{
    core_info_add(info, "chip: fake\nflash size: %d\n", FAKE_FLASH_SIZE);
}

/* ---- the radio ---- */

void plat_mac(uint8_t mac[6])
{
    static const uint8_t made_up[6] = {0x12, 0x34, 0x56, 0xAB, 0xCD, 0xEF};
    memcpy(mac, made_up, sizeof(made_up));
}

void plat_wifi_init(const char *name)
{
    (void)name;
}

/* Whether `details` are the network's own. */
static bool joins(const wifi_details_t *details)
{
    return strncmp((const char *)details->ssid, fake.network, sizeof(details->ssid)) == 0 &&
           strncmp((const char *)details->password, fake.password, sizeof(details->password)) == 0;
}

/* The radio surveyed for `network`, where it is so (surveys_first). */
static void survey(const wifi_details_t *network)
{
    fake.surveys++;
    fake.surveyed_at = fake.now_us;
    memset(fake.surveyed, 0, sizeof(fake.surveyed));
    memcpy(fake.surveyed, network->ssid, sizeof(network->ssid));
}

static void station(const wifi_details_t *home)
{
    if (fake.surveys_first) {
        survey(home);
    }
    fake.home = *home;
    fake.own = false;
    fake.trying = true;
    fake.ip = 0;
    fake.reason = 0;
    fake.join_at = 0;
    if (strncmp((const char *)home->ssid, fake.network, sizeof(home->ssid)) != 0 || !fake.router_up) {
        fake.reason = REASON_NOT_FOUND;
    } else if (!joins(home)) {
        fake.reason = REASON_REFUSED;
    } else {
        fake.join_at = fake.now_us + 2000000;
    }
}

void plat_wifi_start(const wifi_details_t *home)
{
    fake.started = true;
    fake.started_home = home != NULL;
    if (home != NULL) {
        station(home);
    } else {
        fake.own = true;
    }
}

void plat_wifi_home(const wifi_details_t *home)
{
    fake.homes++;
    station(home);
}

void plat_wifi_own(void)
{
    fake.owns++;
    fake.own = true;
    fake.trying = false;
    fake.ip = 0;
    fake.join_at = 0;
}

uint32_t plat_wifi_ip(void)
{
    return fake.ip;
}

bool plat_wifi_trying(void)
{
    return fake.trying;
}

uint8_t plat_wifi_reason(void)
{
    return fake.reason;
}

join_failure_t plat_wifi_failure(uint8_t reason)
{
    return reason == REASON_NOT_FOUND ? JOIN_NOT_FOUND : reason == REASON_REFUSED ? JOIN_REFUSED : JOIN_FAILED;
}

bool plat_wifi_own_joined(void)
{
    return fake.own && fake.own_joined > 0;
}

int plat_wifi_scan(const wifi_details_t *network, wifi_security_t *found, int most)
{
    fake.scans++;
    const bool surveyed_lately = fake.surveys_first && fake.trying && fake.surveys > 0 &&
                                 fake.now_us - fake.surveyed_at < FAKE_SURVEY_FRESH_US &&
                                 strncmp(fake.surveyed, (const char *)network->ssid, sizeof(network->ssid)) == 0;
    if (fake.ip == 0 && !surveyed_lately) {
        fake.trying = false;
        fake.join_at = 0;
        if (fake.surveys_first) {
            survey(network);
        }
    }
    if (strncmp((const char *)network->ssid, fake.network, sizeof(network->ssid)) != 0 || !fake.router_up) {
        return 0;
    }
    int kept = 0;
    for (int i = -1; i < fake.other_count && kept < most; i++) {
        found[kept++] = i < 0 ? fake.security : fake.others[i];
    }
    return kept;
}

/* ---- the system ---- */

int64_t plat_uptime_us(void)
{
    return fake.now_us;
}

/* Made-up words, another each call. */
uint32_t plat_random(void)
{
    fake.random = fake.random * 1103515245u + 12345u;
    return fake.random;
}

/* The clock moved on; the station joins, or loses the network, as the
 * router is; then the scenario's turn. */
void plat_sleep_ms(uint32_t ms)
{
    fake.now_us += (int64_t)ms * 1000;
    if (fake.trying && fake.ip != 0 && !fake.router_up) {
        fake.ip = 0;
        fake.reason = REASON_NOT_FOUND;
    }
    if (fake.trying && fake.ip == 0 && fake.join_at == 0 && fake.router_up && joins(&fake.home)) {
        fake.join_at = fake.now_us + 2000000;
    }
    if (fake.trying && fake.join_at != 0 && fake.now_us >= fake.join_at && fake.router_up) {
        fake.join_at = 0;
        fake.ip = fake.address;
        core_joined(fake.ip);
    }
    if (fake.tick != NULL) {
        fake.tick();
    }
    if (fake.until_us != 0 && fake.now_us >= fake.until_us) {
        pthread_exit(NULL);
    }
}

void plat_yield(void)
{
}

void plat_lock(void)
{
    pthread_mutex_lock(&s_lock);
}

void plat_unlock(void)
{
    pthread_mutex_unlock(&s_lock);
}

bool plat_task(const char *name, uint32_t stack, void (*run)(void *unused))
{
    if (fake.tasks_fail) {
        return false;
    }
    if (fake.task_count < 4) {
        fake.task_stacks[fake.task_count] = stack;
        snprintf(fake.tasks[fake.task_count++], sizeof(fake.tasks[0]), "%s", name);
    }
    if (strcmp(name, "sta_watch") == 0) {
        fake.watch = run;
    }
    return true;
}

void plat_restart(void)
{
}

static void *watch(void *unused)
{
    fake.watch(unused);
    return NULL;
}

void fake_run_watch(int64_t until_us, void (*tick)(void))
{
    fake.until_us = until_us;
    fake.tick = tick;
    pthread_t thread;
    pthread_create(&thread, NULL, watch, NULL);
    pthread_join(thread, NULL);
    fake.until_us = 0;
    fake.tick = NULL;
}

/* ---- the request ---- */

int fake_ask(struct hp_req *req, hp_handler handler, const char *query, const void *body, size_t length)
{
    memset(req, 0, sizeof(*req));
    snprintf(req->status, sizeof(req->status), "200 OK");
    req->query = query;
    req->body = body;
    req->length = length;
    req->comes = length;
    return handler(req);
}

int hp_query(hp_req *req, char *text, size_t room)
{
    if (req->query == NULL) {
        return -1;
    }
    snprintf(text, room, "%s", req->query);
    return strlen(req->query) < room ? 0 : HP_QUERY_CUT;
}

size_t hp_body_length(hp_req *req)
{
    return req->length;
}

/* The body in pieces of at most 1000 bytes, as a network gives it. */
int hp_recv(hp_req *req, void *data, size_t length)
{
    if (req->timeouts > 0) {
        req->timeouts--;
        return HP_TIMEOUT;
    }
    size_t left = req->comes - req->sent;
    size_t take = length < left ? length : left;
    take = take < 1000 ? take : 1000;
    memcpy(data, req->body + req->sent, take);
    req->sent += take;
    return (int)take;
}

void hp_status(hp_req *req, const char *status)
{
    snprintf(req->status, sizeof(req->status), "%s", status);
}

void hp_type(hp_req *req, const char *type)
{
    req->type = type;
}

void hp_header(hp_req *req, const char *name, const char *value)
{
    size_t used = strlen(req->headers);
    snprintf(req->headers + used, sizeof(req->headers) - used, "%s: %s\n", name, value);
}

static int answer(hp_req *req, const void *data, size_t length)
{
    if (req->ended || length > sizeof(req->answer) - req->answer_length) {
        return -1;
    }
    memcpy(req->answer + req->answer_length, data, length);
    req->answer_length += length;
    return 0;
}

int hp_send(hp_req *req, const void *data, size_t length)
{
    int failed = answer(req, data, length);
    req->ended = true;
    return failed;
}

/* A chunk of no bytes ends the answer, whatever `data`: ESP-IDF's server sends
 * the last chunk for one. */
int hp_chunk(hp_req *req, const void *data, size_t length)
{
    if (req->ended) {
        return -1;
    }
    if (length == 0) {
        req->ended = true;
        return 0;
    }
    req->chunks++;
    return answer(req, data, length);
}
