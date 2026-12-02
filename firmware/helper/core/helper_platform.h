/*
 * What the helper's core asks of the platform it runs on: ESP-IDF's
 * (espidf/main/platform_espidf.c), and a fake one in the host tests
 * (tests/repo/helper_core/).  Each says what the chip and its bootloader
 * make of the device's flash; the protocol on top is the core's alone.
 */
#ifndef HELPER_PLATFORM_H
#define HELPER_PLATFORM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "helper_core.h"

/* ---- the flash, by address from 0; true where it was done ---- */
bool plat_flash_size(uint32_t *size);
bool plat_flash_read(uint32_t at, void *data, uint32_t length);
/* Whole sectors. */
bool plat_flash_erase(uint32_t at, uint32_t length);
bool plat_flash_write(uint32_t at, const void *data, uint32_t length);

/* ---- the device's layout, and what may be written where ---- */
/* The sector a write's `table=` SHA-256 is of: what decides how the device
 * starts, so a plan made for another is refused. */
uint32_t plat_table_at(void);
/* This helper's own image, which nothing may be written over. */
void plat_own_image(uint32_t *start, uint32_t *end);
/* Where the region past the image that is this helper's own lies: a write
 * there changes nothing another firmware needs, so it needs no
 * plat_before_write.  False where there is none. */
bool plat_tail(uint32_t *start, uint32_t *end);
/* Where this helper's Wi-Fi sector is, where it has one. */
bool plat_wifi_sector(uint32_t *at);
/* Where the run's record goes (RUN_RECORD_SIZE bytes), in this helper's own
 * region (plat_tail); false where it has no room for one.  The computer
 * writes it, and writes it complete as the helper leaves for what the run
 * wrote (tools/autoflash/run_record.py): left there, it is that run's
 * history, which no later run carries on. */
bool plat_record_at(uint32_t *at);
/* Whether a write of [at, at + length), whole or not, is one the chip's
 * layout allows, past the core's own rules; the reason in `why` where not. */
bool plat_may_write(uint32_t at, uint32_t length, bool whole, char *why, size_t room);
/* Where an erase may begin, at the lowest. */
uint32_t plat_erase_from(void);
/* How many bytes at the start of the sector at `at` are written last, after
 * the rest of it: those that make it count, as a partition table's first
 * entry. */
uint32_t plat_write_last(uint32_t at);
/* Whether the sector at `at` is one the device cannot start without: its
 * erase is logged, so a power cut can be told to have landed inside it. */
bool plat_vital(uint32_t at);
/* Before a write or erase of what is not this helper's own: the helper made
 * the next start where something else would start, so a power cut part way
 * starts it again.  False where it could not be. */
bool plat_before_write(uint32_t at);
/* After anything is written or erased: what starts next may be another now. */
void plat_wrote(void);
/* Whether something other than this helper would start next. */
bool plat_has_fallback(void);
/* What POST /restart restarts into, its name and where it is; false where
 * it would be this helper again. */
bool plat_next_start(const char **label, uint32_t *at);
/* Whether POST /restart?into=`at` starts this helper's own link that begins
 * at `at`, nothing else starting next (the core has asked plat_next_start
 * first); `new_table` where the table is another than this helper started on.
 * False, the reason in `why`, where it would not: a platform whose helper has
 * one link takes core_one_link_start_into. */
bool plat_start_into(uint32_t at, bool new_table, char *why, size_t room);
/* The stock firmware's own Wi-Fi details, read-only, where it saved any. */
bool plat_stock_wifi(wifi_details_t *details);

/* ---- what the helper says of itself ---- */
/* The page's paragraph on what starts next, and its form for an upload. */
const char *plat_page_fallback(void);
const char *plat_page_form(void);
/* /info's lines on the chip and its flash, before the core's lines on the
 * table and the helper's own image; and those on the slots and the pins,
 * after them. */
void plat_info_chip(info_t *info);
void plat_info_slots(info_t *info);

/* ---- Wi-Fi ---- */
void plat_mac(uint8_t mac[6]);
/* The radio set up, named `name` on the home network and as its own open
 * network. */
void plat_wifi_init(const char *name);
/* Started for the first time: on the home network, or its own where `home`
 * is NULL. */
void plat_wifi_start(const wifi_details_t *home);
/* Each change of network a restart of Wi-Fi, as at start-up: stopped, set,
 * started again, rather than the mode changed while it runs.  The home
 * network's station, its radio kept awake; or its own network alone. */
void plat_wifi_home(const wifi_details_t *home);
void plat_wifi_own(void);
/* The station's address (network byte order), 0 until it has one. */
uint32_t plat_wifi_ip(void);
/* Whether the station is trying to join. */
bool plat_wifi_trying(void);
/* The station's last disconnect reason since plat_wifi_home, 0 for none. */
uint8_t plat_wifi_reason(void);
typedef enum { JOIN_FAILED, JOIN_NOT_FOUND, JOIN_REFUSED } join_failure_t;
/* What a disconnect reason says of a try that did not join. */
join_failure_t plat_wifi_failure(uint8_t reason);
/* Whether anybody is joined to its own network. */
bool plat_wifi_own_joined(void);
/* What an access point asks of a station to join it, as a scan finds it
 * (/status says what a network asks, from every access point of its name -
 * the core's network_security - the computer judging by it whether the
 * firmware a device goes to can join: tools/autoflash/wifi_security.py):
 *   SECURITY_WPA2      PSK (WPA2, or WPA/WPA2), protected management frames
 *                      not required, no SAE;
 *   SECURITY_WPA2_WPA3 PSK and SAE (transition mode), management frames not
 *                      required: a station without SAE joins it by PSK;
 *   SECURITY_WPA2_PMF  PSK, protected management frames required (MFPR), SAE
 *                      beside it or not: a station with them joins it by PSK;
 *   SECURITY_WPA3      SAE alone: a station needs SAE, and so PMF;
 *   SECURITY_UNKNOWN   what the platform cannot tell (enterprise, WAPI, OWE,
 *                      an element cut short).
 * SECURITY_WPA2_PMF was added after SECURITY_WPA3, so the values are no
 * order: what each asks, least first, is the core's security_rank, and
 * nothing indexes a table by a value. */
typedef enum { SECURITY_UNKNOWN, SECURITY_OPEN, SECURITY_WEP, SECURITY_WPA, SECURITY_WPA2, SECURITY_WPA2_WPA3,
               SECURITY_WPA3, SECURITY_WPA2_PMF } wifi_security_t;
/* A blocking scan for the access points named as `network` is: what each
 * asks, into `found`, at most `most` of them; how many.  Where the station
 * is trying to join and has not, its try is stopped first (a scan is refused
 * while it connects), unless the platform answers from a survey of that
 * network it made moments before, as it set the station to join it: the try
 * then goes on, and plat_wifi_trying says so.  Joined, it stays joined.
 * - MFPR is read where the platform can read it without leaving its link:
 *   on the ESP8266 from its survey of each access point's beacon (by BSSID).
 * - A platform that cannot read it says the SDK's kind (SECURITY_WPA2 or
 *   SECURITY_WPA2_WPA3) for a network that requires it: ESP-IDF's and
 *   LibreTiny's, whose scan results have no MFPR.
 *   That is allowed only where its helper joins such a network
 *   (HELPER_JOINS_PMF 1) and every final on its chips does
 *   (wifi_security.JOINS' pmf_required; tests/repo/test_helper_core.py holds
 *   both to READS_MFPR).
 * - Never the joined link's own security, which says what was negotiated
 *   (SAE on a router in transition mode), not what the network asks. */
int plat_wifi_scan(const wifi_details_t *network, wifi_security_t *found, int most);

/* ---- what the core reads for a platform's scan ---- */
/* What an RSN element asks, from its body (`rsn`, `length` bytes: what
 * follows its ID and length): SECURITY_WPA2, SECURITY_WPA2_WPA3,
 * SECURITY_WPA2_PMF or SECURITY_WPA3, else SECURITY_UNKNOWN. */
wifi_security_t core_rsn_security(const uint8_t *rsn, size_t length);
/* The body of the first element `id` among `elements` (a beacon's or probe
 * response's, after its fixed fields) that is whole there, its size in
 * `size`; NULL where none is, or the elements are cut before one. */
const uint8_t *core_element(const uint8_t *elements, size_t length, uint8_t id, size_t *size);
/* A security as /status says it ("wpa2-pmf"), for a layer's log too; NULL
 * for SECURITY_UNKNOWN. */
const char *core_security_text(wifi_security_t security);

/* ---- the system ---- */
/* Time since start, in microseconds. */
int64_t plat_uptime_us(void);
/* A random word, from the chip's own generator: for which start this is
 * (/info's "boot id"). */
uint32_t plat_random(void);
void plat_sleep_ms(uint32_t ms);
/* The other tasks given a turn, the watchdog's among them. */
void plat_yield(void);
/* The core's lock, held a moment at a time, as between the server's task
 * and the station watch's. */
void plat_lock(void);
void plat_unlock(void);
/* `run` started on a task of its own, with `stack` bytes of stack; it never
 * returns.  False where it could not be started. */
bool plat_task(const char *name, uint32_t stack, void (*run)(void *unused));
void plat_restart(void);

#endif
