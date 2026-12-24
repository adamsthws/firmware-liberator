/*
 * A made-up device for the helper's core in the host tests: 4 MiB of NOR
 * flash in memory (FAKE_FLASH_SIZE) (an erase sets bytes to 0xff, a write only clears bits), a
 * layout - an ESP32-C3's (fake_layout.c and layout_espidf.c) or a BK7238's
 * (layout_libretiny.c), as the tests are built - a request and its answer in
 * memory, and a radio, a clock and tasks the tests drive.
 */
#ifndef FAKE_PLATFORM_H
#define FAKE_PLATFORM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "helper_platform.h"

/* 4 MiB unless the build says otherwise (-DFAKE_FLASH_SIZE=0x100000, say),
 * for a chip with flash of another size. */
#ifndef FAKE_FLASH_SIZE
#define FAKE_FLASH_SIZE 0x400000
#endif
/* Set by the build where the layer says the flash's size itself
 * (plat_flash_size), as the ESP8266's does. */
#ifndef FAKE_LAYER_SAYS_SIZE
#define FAKE_LAYER_SAYS_SIZE 0
#endif
#define FAKE_LOG_SIZE 16384
#define FAKE_WRITES 64
#define FAKE_SURVEY_FRESH_US 5000000

extern uint8_t fake_flash[FAKE_FLASH_SIZE];

struct fake {
    /* The layout: the helper in ota_1 of Sonoff's table, as on an S60. */
    uint32_t table_at, own_start, own_end, slot_end;
    bool tail; /* whether plat_tail says there is one */
    /* What starts next, and what pinning the helper does. */
    bool fallback, next;
    const char *next_label;
    uint32_t next_at;
    bool pin_fails;
    int before_writes, wrote;
    /* Each plat_flash_write, in order; one sector's next write spoilt (a byte
     * flipped), and erases or tasks that fail. */
    struct { uint32_t at, length; } writes[FAKE_WRITES];
    int write_count;
    uint32_t spoil_at;
    int spoil_writes;
    uint32_t erase_fails_at;
    uint32_t read_end; /* nonzero: a read ending past it is refused */
    uint32_t bound; /* nonzero: nothing is read, written or erased past it, as past an SDK's own bound */
    bool tasks_fail;
    /* The stock firmware's Wi-Fi, where it saved some. */
    bool has_stock;
    wifi_details_t stock;
    /* The radio: the one network there is, its password, whether it is up,
     * and what the helper did with it. */
    char network[33], password[65];
    bool router_up;
    uint32_t address; /* given on joining (network byte order) */
    uint32_t ip;
    bool trying, own;
    uint8_t reason;
    wifi_security_t security; /* what its first access point asks to join */
    wifi_security_t others[3]; /* and what each other of the same name asks */
    int other_count;
    int scans;                /* plat_wifi_scan's, each stopping the station's try where not joined */
    /* Set, the radio is surveyed as the station is set to join, as the
     * ESP8266's is (its beacons heard before it joins), and a scan before
     * joining is answered from that survey while its try goes on and
     * FAKE_SURVEY_FRESH_US has not passed, else surveyed afresh: surveys
     * counts them, and when and what the last one was. */
    bool surveys_first;
    int surveys;
    int64_t surveyed_at;
    char surveyed[33];
    int64_t join_at;
    int homes, owns, own_joined;
    wifi_details_t home; /* the last details tried */
    bool started, started_home;
    /* Tasks begun, and restarts. */
    char tasks[4][16];
    uint32_t task_stacks[4];
    int task_count;
    void (*watch)(void *);
    /* The clock: each sleep moves it on, then calls `tick` (the test's
     * scenario); past `until` the task sleeping ends. */
    int64_t now_us, until_us;
    void (*tick)(void);
    /* The last word plat_random gave. */
    uint32_t random;
    char log[FAKE_LOG_SIZE];
    size_t log_used;
};
extern struct fake fake;

/* A request as the computer sends it, and the helper's answer. */
struct hp_req {
    const char *query; /* NULL: none */
    const uint8_t *body;
    size_t length;     /* Content-Length */
    size_t comes;      /* how much of the body comes before the connection ends */
    int timeouts;      /* receive timeouts before the body begins to come */
    size_t sent;       /* of the body, given to the core */
    char status[48];
    const char *type;
    char headers[256];
    uint8_t answer[16384];
    size_t answer_length;
    int chunks;
    bool ended;
};

void fake_reset(void);
/* The request `query` with `body`, whole, answered by `handler`. */
int fake_ask(struct hp_req *req, hp_handler handler, const char *query, const void *body, size_t length);
/* Whether the log holds `text`. */
bool fake_logged(const char *text);
/* The watch task begun by core_start run until `until_us`, scenario `tick`
 * called at each sleep. */
void fake_run_watch(int64_t until_us, void (*tick)(void));

#endif
