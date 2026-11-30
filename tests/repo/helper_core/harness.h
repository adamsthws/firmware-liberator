/*
 * What the C tests of the helper's core share (core_tests.c, beken_tests.c):
 * each includes the core whole (helper_core.c), so its own functions and
 * state can be tried as they are, then this - the checks, the made-up
 * device reset between tests, requests to it, and the run:
 *
 *     PROGRAM DIR     DIR holds the Wi-Fi sectors helper_protocol.py makes
 *
 * Each test prints "ok NAME", or "not ok NAME: line N: what" for each check
 * that failed; the exit status is 0 only if every check passed.
 */
#ifndef HARNESS_H
#define HARNESS_H

#include <stdio.h>

#include "fake_platform.h"

static const char *s_test;
static bool s_failed;
static int s_failures;
static const char *s_fixtures;
/* What the station scenarios give at 5 s, and whether they have yet; unused
 * by a program without them, as the helpers below may be. */
static const char *s_give __attribute__((unused));
static bool s_given_yet, s_heard_yet;

static void check(bool passed, const char *what, int line)
{
    if (!passed) {
        printf("not ok %s: line %d: %s\n", s_test, line, what);
        s_failed = true;
    }
}

#define CHECK(condition) check((condition), #condition, __LINE__)

/* ---- the made-up device and its requests ---- */

static void reset(void)
{
    fake_reset();
    fake.surveys_first = !JOINS_EVERY_KIND; /* as the ESP8266's, the one such platform */
    memset(s_block, 0, sizeof(s_block));
    memset(s_read, 0, sizeof(s_read));
    memset(s_name, 0, sizeof(s_name));
    memset(&s_sta_config, 0, sizeof(s_sta_config));
    memset(&s_given_config, 0, sizeof(s_given_config));
    memset(&s_before_config, 0, sizeof(s_before_config));
    s_have_home = s_try_given = s_given_unheard = s_heard = s_had_home = false;
    s_given = GIVEN_NONE;
    s_given_security = s_home_security = SECURITY_UNKNOWN;
    s_home_scanned = false;
    s_start_table[0] = 0;
    s_given_yet = s_heard_yet = false;
}

static const char *sha_of(const void *data, size_t length)
{
    static char text[65];
    unsigned char digest[32];
    core_sha256(data, length, digest);
    hex(digest, sizeof(digest), text);
    return text;
}

/* The SHA-256 of the table's sector, where the layout says it is, as a write
 * names it. */
static const char *table_sha(void)
{
    static char text[65];
    snprintf(text, sizeof(text), "%s", sha_of(fake_flash + plat_table_at(), SECTOR));
    return text;
}

static struct hp_req s_req;

/* The answer's body as text. */
static const char *said(void)
{
    static char text[sizeof(s_req.answer) + 1];
    memcpy(text, s_req.answer, s_req.answer_length);
    text[s_req.answer_length] = 0;
    return text;
}

static bool answered(const char *status)
{
    return strncmp(s_req.status, status, strlen(status)) == 0;
}

static int get(hp_handler handler, const char *query)
{
    return fake_ask(&s_req, handler, query, NULL, 0);
}

/* POST /write of `data` at `at`, its own SHA-256, the made-up table's. */
static int write_at(uint32_t at, const void *data, size_t length, bool whole)
{
    static char query[200];
    /* Each taken before the next: table_sha goes through sha_of's one buffer,
     * and a call's arguments may be worked out in any order. */
    char sha[65];
    snprintf(sha, sizeof(sha), "%s", sha_of(data, length));
    snprintf(query, sizeof(query), "at=0x%lx&sha256=%s&table=%s&whole=%d", (unsigned long)at, sha, table_sha(),
             whole ? 1 : 0);
    return fake_ask(&s_req, write_handler, query, data, length);
}

static int erase_at(uint32_t at, uint32_t length)
{
    static char query[200];
    snprintf(query, sizeof(query), "at=0x%lx&len=0x%lx&table=%s", (unsigned long)at, (unsigned long)length,
             table_sha());
    return fake_ask(&s_req, erase_handler, query, NULL, 0);
}

static bool clear(uint32_t at, uint32_t length)
{
    for (uint32_t i = 0; i < length; i++) {
        if (fake_flash[at + i] != 0xFF) {
            return false;
        }
    }
    return true;
}

static uint8_t s_data[WRITE_LIMIT + 1];

/* 4 KiB and 4 bytes of a pattern: two sectors, the last part cleared. */
static size_t pattern(void)
{
    for (size_t i = 0; i < sizeof(s_data); i++) {
        s_data[i] = (uint8_t)(i * 7 + 3);
    }
    return SECTOR + 4;
}

/* A Wi-Fi sector made by helper_protocol.wifi_sector, from the fixtures. */
static bool load_sector(const char *name, uint8_t sector[SECTOR])
{
    char path[512];
    snprintf(path, sizeof(path), "%s/%s", s_fixtures, name);
    FILE *file = fopen(path, "rb");
    if (file == NULL) {
        return false;
    }
    size_t read = fread(sector, 1, SECTOR, file);
    fclose(file);
    return read == SECTOR;
}

__attribute__((unused)) static wifi_details_t details(const char *ssid, const char *password)
{
    wifi_details_t made = {0};
    memcpy(made.ssid, ssid, strlen(ssid));
    memcpy(made.password, password, strlen(password));
    return made;
}

struct test {
    const char *name;
    void (*run)(void);
};
#define TEST(name) {#name, name}

static int run_tests(const struct test *tests, size_t count, int argc, char **argv)
{
    if (argc != 2) {
        fprintf(stderr, "usage: %s FIXTURES\n", argv[0]);
        return 2;
    }
    s_fixtures = argv[1];
    for (size_t i = 0; i < count; i++) {
        s_test = tests[i].name;
        s_failed = false;
        reset();
        tests[i].run();
        if (s_failed) {
            s_failures++;
        } else {
            printf("ok %s\n", s_test);
        }
    }
    printf("%zu tests, %d failed\n", count, s_failures);
    return s_failures == 0 ? 0 : 1;
}

#endif
