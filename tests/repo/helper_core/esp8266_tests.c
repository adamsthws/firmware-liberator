/*
 * The helper's core with an ESP8266 Sonoff's layout (layout_esp8266.c and
 * stock_esp8266.c, included whole for their state), tried against the
 * made-up device of fake_platform.h, on a flash of 1 MB or 4 MB: sector 0
 * boot.bin's header, the SDK's parameters, and made-up ea images in the
 * links.  Run by
 * tests/repo/test_esp8266_helper.py, as harness.h says; its fixtures there
 * are the boot parameters esp8266_boot.py reads (boot-vectors.bin) and
 * writes in normal mode (normal-vectors.bin), the size maps it knows
 * (size-maps.bin), a 3.8.2-shaped app with its settings (stock-app.bin,
 * stock-settings.bin), and an earlier record (stock-record.bin).
 */

#include "helper_core.c"
#include "layout_esp8266.c"
#include "stock_esp8266.c"

#include "harness.h"

/* The JEDEC ids of a 1 MB and a 4 MB flash chip, and one of 1 MB whose
 * capacity byte is no size's log2. */
#define CHIP_1M 0x1440EF
#define CHIP_4M 0x1640EF
#define CHIP_UNTOLD 0x3140EF

/* As the RTOS SDK and the ROM bound a read, an erase or a write. */
void layout_bound(uint32_t size)
{
    fake.bound = size;
}

#define STOCK_PARAM "\xfc\xe7\xff\xff\xff\xff\xff\xff" /* normal mode, user1, version 7 */

static void put_le32(uint8_t *at, uint32_t value)
{
    for (int i = 0; i < 4; i++) {
        at[i] = (uint8_t)(value >> (8 * i));
    }
}

/* A made-up ea image at `at`, as pack.py makes one: its IROM block an e9
 * file's bytes from 16, so the first flash segment's data (`body` long),
 * then the second's header and data (its read-only data, opening 8 bytes in
 * with an app description naming `project`, or none); then an e9 part of
 * one RAM segment, sealed.  Its length. */
static uint32_t ea_image(uint32_t at, const char *project, uint32_t body)
{
    static uint8_t image[0x8000];
    memset(image, 0, sizeof(image));
    image[0] = IMAGE_EA;
    image[1] = 0x04;
    uint32_t cursor = 16;
    for (uint32_t i = 0; i < body; i++) {
        image[cursor + i] = (uint8_t)(i * 13);
    }
    cursor += body;
    put_le32(image + cursor, 0x40200010 + at + cursor);
    put_le32(image + cursor + 4, 256);
    if (project != NULL) {
        put_le32(image + cursor + 8 + 8, APP_DESC_MAGIC);
        memcpy(image + cursor + 8 + 8 + APP_DESC_PROJECT_AT, project, strlen(project));
    }
    cursor += 8 + 256;
    cursor = (cursor + 15) & ~15u;
    put_le32(image + 12, cursor - 16);
    image[cursor] = IMAGE_E9;
    image[cursor + 1] = 1;
    cursor += 8;
    put_le32(image + cursor, 0x3FFE8000);
    put_le32(image + cursor + 4, 64);
    cursor += 8 + 64;
    cursor = (cursor + 16) & ~15u;
    const uint32_t crc = crc32_update(0, image, cursor);
    put_le32(image + cursor, crc & 0x80000000 ? crc ^ 0xFFFFFFFF : crc + 1);
    memcpy(fake_flash + at, image, cursor + 4);
    return cursor + 4;
}

/* The device as Sonoff's updater leaves it, this helper started, on a flash of
 * size map `map` and the chip `flash_id`: boot.bin's
 * header in sector 0, the parameters in normal mode naming `user2` or user1
 * (both copies alike, the flag naming the second, as a Sonoff's), Sonoff's
 * own image in the other slot and this helper's in its own. */
static void sonoff_on(uint32_t running, uint8_t map, uint32_t flash_id)
{
    memset(fake_flash, 0xFF, sizeof(fake_flash));
    const uint8_t boot_bin[8] = {0xE9, 0x03, 0x03, (uint8_t)(map << 4), 0x7C, 0x05, 0x10, 0x40};
    memcpy(fake_flash, boot_bin, sizeof(boot_bin));
    fake.bound = 0x100000; /* as the SDK is built */
    layout_find(flash_id);
    if (layout_flash.size != 0) { /* not served, they are not known to be anywhere */
        for (uint32_t copy = PARAMS_A; copy <= PARAMS_B; copy += SECTOR) {
            memcpy(fake_flash + copy, STOCK_PARAM, BOOT_HEADER);
            layout_boot_normal(fake_flash + copy, running == LINK_USER2);
        }
        fake_flash[PARAMS_FLAG] = 1;
        memset(fake_flash + PARAMS_FLAG + 1, 0, 3);
    }
    layout_running = running;
    s_known = false;
    s_wifi_at = WIFI_SECTOR_AT;
    ea_image(running == LINK_USER2 ? LINK_USER1 : LINK_USER2, NULL, 0x1000);
    ea_image(running, "helper", 0x1000);
}

static void sonoff_with_helper(uint32_t running)
{
    sonoff_on(running, 2, CHIP_1M);
}

/* This helper at user1, started by eboot, on the chip `flash_id`. */
static void under_eboot(uint32_t flash_id)
{
    sonoff_with_helper(LINK_USER1);
    put_le32(fake_flash + 4, 0x4010F45C); /* eboot's entry */
    layout_find(flash_id);
}

static const uint8_t *live(void)
{
    return fake_flash + (fake_flash[PARAMS_FLAG] == 0 ? PARAMS_A : PARAMS_B);
}

static void test_the_boot_parameter_is_read_as_esp8266_boot_reads_it(void)
{
    char path[512];
    snprintf(path, sizeof(path), "%s/boot-vectors.bin", s_fixtures);
    FILE *file = fopen(path, "rb");
    CHECK(file != NULL);
    uint8_t vector[BOOT_HEADER + 4];
    int count = 0;
    while (file != NULL && fread(vector, 1, sizeof(vector), file) == sizeof(vector)) {
        CHECK(layout_boot_start(vector) == le32(vector + BOOT_HEADER));
        count++;
    }
    if (file != NULL) {
        fclose(file);
    }
    CHECK(count > 8);
}

static void test_the_boot_parameter_is_set_as_esp8266_boot_sets_it(void)
{
    uint8_t param[BOOT_HEADER];
    memcpy(param, STOCK_PARAM, BOOT_HEADER);
    CHECK(layout_boot_enhanced(param, 0xA6000, 0x1000));
    CHECK(memcmp(param, "\xfc\x67\x00\x10\x00\x00\x60\x0a", BOOT_HEADER) == 0); /* esp8266_boot's test's */
    CHECK(layout_boot_normal(param, true));
    CHECK(param[0] == 0xFD && param[1] == 0xE7 && layout_boot_start(param) == LINK_USER2);
}

static void test_the_normal_mode_parameter_is_written_as_esp8266_boot_writes_it(void)
{
    /* Every version, in the form each is read in, or refused alike. */
    char path[512];
    snprintf(path, sizeof(path), "%s/normal-vectors.bin", s_fixtures);
    FILE *file = fopen(path, "rb");
    CHECK(file != NULL);
    uint8_t vector[2 * BOOT_HEADER + 2];
    int count = 0;
    while (file != NULL && fread(vector, 1, sizeof(vector), file) == sizeof(vector)) {
        uint8_t param[BOOT_HEADER];
        memcpy(param, vector, BOOT_HEADER);
        const bool written = layout_boot_normal(param, vector[BOOT_HEADER] != 0);
        CHECK(written == (vector[BOOT_HEADER + 1] != 0));
        CHECK(memcmp(param, vector + BOOT_HEADER + 2, BOOT_HEADER) == 0);
        count++;
    }
    if (file != NULL) {
        fclose(file);
    }
    CHECK(count == 128);
}

static void test_each_version_is_read_in_its_own_form(void)
{
    /* 0x1f, which the SDK writes too, in boot_v1.2's: the slot in byte 0's
     * low nibble. */
    uint8_t v12[BOOT_HEADER] = {0xF1, 0x1F, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    CHECK(layout_boot_start(v12) == LINK_USER2);
    CHECK(layout_boot_normal(v12, false) && v12[0] == 0xF0 && v12[1] == 0x1F && layout_boot_start(v12) == LINK_USER1);
    CHECK(!layout_boot_enhanced(v12, LINK_HIGH, LINK_USER1));
    /* Version 3, the lowest the probe was run on, in the base form: usr_bin
     * 1 with boot_status set starts user2. */
    uint8_t v3[BOOT_HEADER] = {0xFD, 0xE3, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    CHECK(layout_boot_start(v3) == LINK_USER2);
    CHECK(layout_boot_enhanced(v3, LINK_HIGH, LINK_USER1) && layout_boot_start(v3) == LINK_HIGH);
    /* Neither usr_bin 1 nor boot_status: version 4 alone starts user1. */
    static const uint8_t v4[BOOT_HEADER] = {0xF8, 0xE4, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    static const uint8_t v5[BOOT_HEADER] = {0xF8, 0xE5, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    CHECK(layout_boot_start(v4) == LINK_USER1 && layout_boot_start(v5) == LINK_USER2);
}

static void test_boot_v1_2s_slot_is_written_as_its_whole_nibble(void)
{
    /* Byte 0 at 0xFD, bits of the base form's in the nibble: boot_v1.2
     * reads the nibble whole, so all of it is written. */
    uint8_t param[BOOT_HEADER] = {0xFD, 0x02, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    CHECK(layout_boot_start(param) == 0);
    CHECK(layout_boot_normal(param, false) && param[0] == 0xF0 && layout_boot_start(param) == LINK_USER1);
    param[0] = 0xFD;
    CHECK(layout_boot_normal(param, true) && param[0] == 0xF1 && layout_boot_start(param) == LINK_USER2);
}

/* Each copy of the parameters given `param`'s first bytes. */
static void params_are(const uint8_t param[BOOT_HEADER])
{
    for (uint32_t copy = PARAMS_A; copy <= PARAMS_B; copy += SECTOR) {
        memcpy(fake_flash + copy, param, BOOT_HEADER);
    }
    s_known = false;
}

static void test_boot_v1_2s_parameter_is_read_and_set_in_its_own_form(void)
{
    /* The slot in byte 0's whole low nibble, the version 2 in byte 1, and no
     * enhanced mode, which boot_v1.2 refuses. */
    uint8_t param[BOOT_HEADER] = {0xF1, 0x02, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    CHECK(layout_boot_start(param) == LINK_USER2);
    CHECK(layout_boot_normal(param, false) && param[0] == 0xF0 && param[1] == 0x02);
    CHECK(layout_boot_start(param) == LINK_USER1);
    CHECK(!layout_boot_enhanced(param, LINK_HIGH, LINK_USER1) && param[0] == 0xF0 && param[1] == 0x02);
    param[0] = 0xF5; /* boot_v1.7's normal form: not a slot boot_v1.2 knows */
    CHECK(layout_boot_start(param) == 0);
}

static void test_an_option_a_run_on_boot_v1_2_pins_in_its_normal_mode_alone(void)
{
    sonoff_with_helper(LINK_USER1);
    params_are((const uint8_t *)"\xf1\x02\xff\xff\xff\xff\xff\xff"); /* user2, Sonoff's */
    fake.write_count = 0;
    CHECK(plat_before_write(LINK_USER2));
    CHECK(live()[0] == 0xF0 && live()[1] == 0x02 && layout_boot_start(live()) == LINK_USER1);
    CHECK(memcmp(live() + 2, "\xff\xff\xff\xff\xff\xff", 6) == 0); /* no enhanced addresses */
}

static void test_a_parameter_of_a_version_not_known_is_never_rewritten(void)
{
    sonoff_with_helper(LINK_USER1);
    /* Version 5 (boot_v1.5's, one the probe was run on) is pinned in its own
     * normal mode, its version kept. */
    params_are((const uint8_t *)"\xfd\xe5\xff\xff\xff\xff\xff\xff");
    CHECK(plat_before_write(LINK_USER2));
    CHECK(live()[1] == 0xE5 && layout_boot_start(live()) == LINK_USER1);
    /* Version 9, whose reading is not known: nothing read from it, nothing
     * written, the write refused. */
    static const uint8_t unknown[BOOT_HEADER] = {0xFD, 0xE9, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
    params_are(unknown);
    const uint8_t flag = fake_flash[PARAMS_FLAG];
    fake.write_count = 0;
    CHECK(layout_boot_start(unknown) == 0);
    CHECK(!plat_before_write(LINK_USER2) && fake.write_count == 0);
    layout_startup();
    CHECK(fake.write_count == 0 && fake_flash[PARAMS_FLAG] == flag && memcmp(live(), unknown, BOOT_HEADER) == 0);
    CHECK(!plat_has_fallback());
    get(info_handler, NULL);
    CHECK(strstr(said(), "boot: version 9, not read\n") != NULL);
}

static void test_at_start_sonoffs_slot_is_selected_again(void)
{
    sonoff_with_helper(LINK_USER2);
    CHECK(layout_boot_start(live()) == LINK_USER2);
    layout_startup();
    CHECK(layout_boot_start(live()) == LINK_USER1 && (live()[1] & 0x80) != 0);
    CHECK(fake_flash[PARAMS_FLAG] == 0); /* the other copy written, then the flag naming it */
    const char *label = NULL;
    uint32_t at = 0;
    CHECK(plat_next_start(&label, &at) && at == LINK_USER1 && strcmp(label, "user1") == 0);
}

static void test_a_spoilt_sonoff_image_is_not_selected(void)
{
    sonoff_with_helper(LINK_USER2);
    fake_flash[LINK_USER1 + 0x100] ^= 1;
    layout_startup();
    CHECK(layout_boot_start(live()) == LINK_USER2);
    CHECK(!plat_has_fallback());
}

static void test_the_next_start_is_never_this_helpers_own_image(void)
{
    sonoff_with_helper(LINK_USER1);
    ea_image(LINK_USER2, "helper", 0x1000); /* the other slot this helper too */
    for (uint32_t copy = PARAMS_A; copy <= PARAMS_B; copy += SECTOR) {
        layout_boot_normal(fake_flash + copy, true);
    }
    s_known = false;
    CHECK(!plat_has_fallback());
}

static void test_sector_0_is_written_whole_its_header_last(void)
{
    sonoff_with_helper(LINK_USER2);
    char why[200];
    CHECK(!plat_may_write(0, 0x800, true, why, sizeof(why)));
    CHECK(!plat_may_write(0, SECTOR, false, why, sizeof(why)));
    CHECK(plat_may_write(0, SECTOR, true, why, sizeof(why)));
    CHECK(plat_write_last(0) == BOOT_HEADER && plat_write_last(PARAMS_FLAG) == 4 && plat_write_last(0x2000) == 0);
    CHECK(plat_vital(0) && plat_vital(PARAMS_FLAG) && !plat_vital(0x2000));
}

static void test_the_live_parameter_copy_is_never_written(void)
{
    sonoff_with_helper(LINK_USER2);
    char why[200];
    const uint32_t copy = fake_flash[PARAMS_FLAG] == 0 ? PARAMS_A : PARAMS_B;
    const uint32_t other = copy == PARAMS_A ? PARAMS_B : PARAMS_A;
    CHECK(!plat_may_write(copy, SECTOR, true, why, sizeof(why)));
    CHECK(strstr(why, "never the copy the flag names live") != NULL);
    CHECK(plat_may_write(other, SECTOR, true, why, sizeof(why)));
    CHECK(!plat_may_write(other, SECTOR, false, why, sizeof(why)));
    CHECK(plat_may_write(PARAMS_FLAG, SECTOR, true, why, sizeof(why)));
}

static void test_a_write_over_sonoff_pins_this_link_first(void)
{
    sonoff_with_helper(LINK_USER1);
    layout_startup(); /* Sonoff's user2 the next start */
    CHECK(plat_has_fallback());
    fake.write_count = 0;
    CHECK(plat_before_write(LINK_USER2));
    /* In normal mode, as Sonoff's updater leaves it: every boot.bin reads it. */
    CHECK((live()[1] & 0x80) != 0 && layout_boot_start(live()) == LINK_USER1 && live()[1] == 0xE7);
    CHECK(!plat_has_fallback());
    /* The other copy (here already so, from before the start-up's choice),
     * then the flag sector, its first word last. */
    CHECK(fake.write_count >= 2 && fake.writes[fake.write_count - 1].at == PARAMS_FLAG &&
          fake.writes[fake.write_count - 1].length == 4);
    const int written = fake.write_count;
    CHECK(plat_before_write(LINK_USER2 + SECTOR) && fake.write_count == written); /* pinned already */
}

static void test_the_high_link_is_pinned_in_enhanced_mode_falling_back_to_itself(void)
{
    sonoff_with_helper(LINK_USER1);
    ea_image(LINK_HIGH, "helper", 0x1000);
    layout_running = LINK_HIGH;
    CHECK(plat_before_write(LINK_USER1));
    CHECK((live()[1] & 0x80) == 0 && layout_boot_start(live()) == LINK_HIGH && le24(live() + 2) == LINK_HIGH);
}

/* The SDK's check of a copy: 0xEF and its first 32 bytes, the boot parameter
 * among them, each on another (docs/espressif-research.md). */
static uint8_t sdk_check(uint32_t copy)
{
    uint8_t value = 0xEF;
    for (uint32_t i = 0; i < 32; i++) {
        value ^= fake_flash[copy + i];
    }
    return value;
}

/* The flag sector as Sonoff's SDK writes it, each copy's check beside the
 * other: after its first word, how often written, the lengths checked, the
 * checks. */
static void sdk_saved(void)
{
    uint8_t *const flag = fake_flash + PARAMS_FLAG;
    memcpy(flag + 4, "\xaa\x55\xaa\x55\x03\0\0\0\x20\0\0\0\x20\0\0\0", 16);
    put_le32(flag + 20, sdk_check(PARAMS_A));
    put_le32(flag + 24, sdk_check(PARAMS_B));
    memcpy(flag + 28, "\x55\xaa\x55\xaa", 4);
}

/* Whether no check there is wrong: with a wrong one Sonoff's SDK leaves the
 * live copy for the other.  Right, or none kept: erased past the first word. */
static bool sdk_checks_hold(void)
{
    const uint8_t *const flag = fake_flash + PARAMS_FLAG;
    return clear(PARAMS_FLAG + 4, SECTOR - 4) ||
           (le32(flag + 20) == sdk_check(PARAMS_A) && le32(flag + 24) == sdk_check(PARAMS_B));
}

static void test_the_sdks_check_of_its_parameters_is_never_left_wrong(void)
{
    static const struct {
        uint8_t map;
        uint32_t chip;
    } flashes[] = {{2, CHIP_1M}, {4, CHIP_4M}};
    static const uint32_t links[] = {LINK_USER1, LINK_USER2, LINK_HIGH};
    for (size_t i = 0; i < 2; i++) {
        /* Sonoff's slot chosen again at the start, from either slot. */
        for (size_t link = 0; link < 2; link++) {
            sonoff_on(links[link], flashes[i].map, flashes[i].chip);
            sdk_saved();
            CHECK(sdk_checks_hold());
            const uint8_t was = live()[0];
            layout_startup();
            CHECK(live()[0] != was && sdk_checks_hold()); /* a byte the check covers */
        }
        /* The running link pinned before a write over Sonoff's, each way. */
        for (size_t link = 0; link < 3; link++) {
            sonoff_on(links[link] == LINK_USER1 ? LINK_USER2 : LINK_USER1, flashes[i].map, flashes[i].chip);
            layout_running = links[link];
            sdk_saved();
            const uint8_t *const before = live();
            CHECK(plat_before_write(0x40000) && live() != before && sdk_checks_hold());
        }
    }
}

static void test_sector_0_and_the_parameters_are_never_pinned_for(void)
{
    sonoff_with_helper(LINK_USER1);
    layout_startup();
    fake.write_count = 0;
    CHECK(plat_before_write(0) && plat_before_write(PARAMS_A) && plat_before_write(PARAMS_FLAG));
    CHECK(fake.write_count == 0);
}

static void test_under_eboot_nothing_is_pinned(void)
{
    sonoff_with_helper(LINK_USER1);
    put_le32(fake_flash + 4, 0x4010F45C); /* eboot's entry */
    fake.write_count = 0;
    CHECK(layout_loader() == LOADER_EBOOT && plat_before_write(0x2000) && fake.write_count == 0);
    CHECK(!plat_has_fallback());
}

static void test_the_record_and_the_wifi_sector_are_in_the_tail(void)
{
    sonoff_with_helper(LINK_USER2);
    uint32_t start, end, at;
    CHECK(plat_tail(&start, &end) && start == RECORD_AT && end == RECORD_AT + RUN_RECORD_SIZE + SECTOR);
    CHECK(plat_record_at(&at) && at == RECORD_AT && plat_wifi_sector(&at) && at == WIFI_SECTOR_AT);
    plat_own_image(&start, &end);
    CHECK(start == LINK_USER2 && end == LINK_USER2 + LINK_MOST && end <= RECORD_AT);
    layout_running = LINK_HIGH;
    plat_own_image(&start, &end);
    CHECK(start == LINK_HIGH && end == RECORD_AT);
}

static void test_a_restart_into_a_link_is_checked(void)
{
    sonoff_with_helper(LINK_USER1);
    char why[200];
    ea_image(LINK_HIGH, "helper", 0x1000);
    CHECK(!layout_start_into(0x50000, false, why, sizeof(why)) && strstr(why, "none of this helper's links"));
    CHECK(!layout_start_into(LINK_HIGH, false, why, sizeof(why)) && strstr(why, "does not start"));
    for (uint32_t copy = PARAMS_A; copy <= PARAMS_B; copy += SECTOR) {
        CHECK(layout_boot_enhanced(fake_flash + copy, LINK_HIGH, LINK_USER1));
    }
    CHECK(layout_start_into(LINK_HIGH, false, why, sizeof(why)));
    CHECK(layout_start_into(LINK_HIGH, true, why, sizeof(why))); /* boot.bin written back under eboot */
    fake_flash[LINK_HIGH + 0x200] ^= 1;
    CHECK(!layout_start_into(LINK_HIGH, false, why, sizeof(why)) && strstr(why, "does not hold this helper whole"));
    fake_flash[LINK_HIGH + 0x200] ^= 1;
    put_le32(fake_flash + 4, 0x4010F45C);
    CHECK(!layout_start_into(LINK_HIGH, false, why, sizeof(why)) && strstr(why, "not boot.bin"));
}

static void test_a_restart_into_a_user_link_reads_the_normal_mode_parameter(void)
{
    /* As Sonoff's updater leaves it, in normal mode, starting this helper's
     * user1. */
    sonoff_with_helper(LINK_USER1);
    char why[200];
    CHECK((live()[1] & 0x80) != 0 && layout_start_into(LINK_USER1, false, why, sizeof(why)));
    CHECK(!layout_start_into(LINK_USER2, false, why, sizeof(why)) && strstr(why, "does not start"));
    sonoff_with_helper(LINK_USER2);
    CHECK((live()[1] & 0x80) != 0 && layout_start_into(LINK_USER2, false, why, sizeof(why)));
}

static void test_an_image_is_checked_without_reading_past_its_end(void)
{
    /* Flash past the image's last word refused: its check reads nothing of
     * it, finding the app description ahead only within the IROM block. */
    sonoff_with_helper(LINK_USER1);
    const uint32_t length = ea_image(LINK_USER2, "helper", 0x1000);
    fake.read_end = LINK_USER2 + length;
    bool helper = false;
    CHECK(layout_whole_ea(LINK_USER2, &helper) && helper);
    fake.read_end = LINK_USER2 + length - 1;
    CHECK(!layout_whole_ea(LINK_USER2, &helper) && !helper);
    fake.read_end = 0;
}

/* A file of the fixtures into the flash at `at`; its length, 0 if none. */
static size_t load_at(const char *name, uint32_t at)
{
    char path[512];
    snprintf(path, sizeof(path), "%s/%s", s_fixtures, name);
    FILE *file = fopen(path, "rb");
    if (file == NULL) {
        return 0;
    }
    const size_t read = fread(fake_flash + at, 1, FAKE_FLASH_SIZE - at, file);
    fclose(file);
    return read;
}

static void test_sonoffs_wifi_is_read_with_the_key_in_its_app(void)
{
    sonoff_with_helper(LINK_USER2);
    CHECK(load_at("stock-app.bin", LINK_USER1) > 0 && load_at("stock-settings.bin", STOCK_SETTINGS_AT) == SECTOR);
    wifi_details_t found = {0}, filled;
    /* Filled as every family's helper fills them (core_wifi_details): all
     * of it, NUL-padded, whatever was there before. */
    memset(&found, 0xA5, sizeof(found));
    CHECK(stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found));
    CHECK(core_wifi_details(&filled, "Home-2G", 7, "a made-up password", 18));
    CHECK(memcmp(&found, &filled, sizeof(found)) == 0);
    /* Both copies sound, holding different networks: the second, as 3.8.2
     * reads them. */
    CHECK(load_at("stock-settings-other.bin", STOCK_SETTINGS_AT + SECTOR) == SECTOR);
    memset(&found, 0, sizeof(found));
    CHECK(stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found));
    CHECK(memcmp(found.ssid, "Other-2G", 9) == 0);
    /* The second not sound: the first. */
    fake_flash[STOCK_SETTINGS_AT + SECTOR + 20] ^= 1;
    memset(&found, 0, sizeof(found));
    CHECK(stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found));
    CHECK(memcmp(found.ssid, "Home-2G", 8) == 0);
    /* Neither sound: none. */
    fake_flash[STOCK_SETTINGS_AT + 20] ^= 1;
    CHECK(!stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found));
}

static void test_a_key_that_is_none_is_passed_over(void)
{
    /* Before the key, 32 bytes under which the settings' first block begins as
     * a JSON object all the same; and those alone, as in an app that keeps no
     * stores. */
    sonoff_with_helper(LINK_USER2);
    CHECK(load_at("stock-app-false-key.bin", LINK_USER1) > 0 &&
          load_at("stock-settings.bin", STOCK_SETTINGS_AT) == SECTOR);
    wifi_details_t found = {0};
    CHECK(stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found));
    CHECK(memcmp(found.ssid, "Home-2G", 8) == 0);
    CHECK(load_at("stock-app-false-key-alone.bin", LINK_USER1) > 0);
    CHECK(!stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found));
}

static void test_settings_whose_fill_is_wrong_are_not_read(void)
{
    /* The object whole, then a byte of its fill another than the rest, and a
     * fill longer than a block: no key's, whatever begins right. */
    static const char *const files[] = {"stock-settings-fill-spoilt.bin", "stock-settings-fill-long.bin"};
    for (size_t i = 0; i < 2; i++) {
        sonoff_with_helper(LINK_USER2);
        CHECK(load_at("stock-app.bin", LINK_USER1) > 0 && load_at(files[i], STOCK_SETTINGS_AT) == SECTOR);
        wifi_details_t found = {0};
        CHECK(read_record(STOCK_SETTINGS_AT) != 0); /* sound but for that */
        CHECK(!stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found));
    }
}

/* Nothing of the settings read left in memory. */
static bool forgotten(void)
{
    for (size_t i = 0; i < sizeof(s_record); i++) {
        if (s_record[i] != 0) {
            return false;
        }
    }
    return true;
}

static void test_the_settings_read_are_not_left_in_memory(void)
{
    sonoff_with_helper(LINK_USER2);
    wifi_details_t found = {0};
    CHECK(load_at("stock-settings.bin", STOCK_SETTINGS_AT) == SECTOR);
    CHECK(!stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found) && forgotten()); /* no key */
    CHECK(load_at("stock-app.bin", LINK_USER1) > 0);
    CHECK(stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found) && forgotten());
    CHECK(load_at("stock-record.bin", STOCK_SETTINGS_AT) == SECTOR);
    fake_flash[STOCK_SETTINGS_AT + 2 * SECTOR] = 0;
    CHECK(stock_record_wifi_from(STOCK_SETTINGS_AT, &found) && forgotten());
    fake_flash[STOCK_SETTINGS_AT + EARLIER_WORD_AT] ^= 1;
    CHECK(!stock_record_wifi_from(STOCK_SETTINGS_AT, &found) && forgotten());
}

static void test_the_settings_are_read_whatever_their_strings_hold(void)
{
    /* Brackets, quotes and backslashes in a name and a password, and bytes
     * that are not UTF-8 or are control characters in the rest; a body whose
     * fill is a whole block. */
    static const char *const files[] = {"stock-settings-odd.bin", "stock-settings-block.bin"};
    for (size_t i = 0; i < 2; i++) {
        sonoff_with_helper(LINK_USER2);
        CHECK(load_at("stock-app.bin", LINK_USER1) > 0 && load_at(files[i], STOCK_SETTINGS_AT) == SECTOR);
        wifi_details_t found = {0};
        CHECK(stock_wifi_from(STOCK_SETTINGS_AT, LINK_USER1, STOCK_SLOT_LIMIT, &found));
        CHECK(memcmp(found.ssid, "Home\"}]{\\", 9) == 0 && memcmp(found.password, "a \\\"}password", 13) == 0);
    }
}

static void test_the_earlier_records_wifi_is_read_where_the_stores_give_none(void)
{
    sonoff_with_helper(LINK_USER2);
    wifi_details_t found = {0}, filled;
    CHECK(load_at("stock-record.bin", STOCK_SETTINGS_AT) == SECTOR);
    fake_flash[STOCK_SETTINGS_AT + 2 * SECTOR] = 0;
    memset(&found, 0xA5, sizeof(found));
    CHECK(layout_stock_wifi(&found) && core_wifi_details(&filled, "Home-2G", 7, "a made-up password", 18));
    CHECK(memcmp(&found, &filled, sizeof(found)) == 0);
    /* The copy the flag names alone. */
    fake_flash[STOCK_SETTINGS_AT + 2 * SECTOR] = 1;
    CHECK(!layout_stock_wifi(&found));
    CHECK(load_at("stock-record-full.bin", STOCK_SETTINGS_AT + SECTOR) == SECTOR);
    CHECK(layout_stock_wifi(&found));
    /* Fields filled to their ends have no NUL, and what follows is not theirs. */
    CHECK(memcmp(found.ssid, "a network's name of 32 bytes ...", 32) == 0 && found.password[63] == 'p');
    /* No word, no record. */
    fake_flash[STOCK_SETTINGS_AT + SECTOR + EARLIER_WORD_AT] ^= 1;
    CHECK(!layout_stock_wifi(&found));
}

static void test_no_store_is_read_as_an_earlier_record(void)
{
    /* Stores the app holds no key for, and stores it does. */
    sonoff_with_helper(LINK_USER2);
    wifi_details_t found = {0};
    CHECK(load_at("stock-settings.bin", STOCK_SETTINGS_AT) == SECTOR);
    fake_flash[STOCK_SETTINGS_AT + 2 * SECTOR] = 0;
    CHECK(!stock_record_wifi_from(STOCK_SETTINGS_AT, &found) && !layout_stock_wifi(&found));
    CHECK(load_at("stock-app.bin", LINK_USER1) > 0 && layout_stock_wifi(&found));
    CHECK(memcmp(found.ssid, "Home-2G", 8) == 0);
}

/* ---- the flash's layout ---- */

static void test_each_size_map_is_served_or_not(void)
{
    char path[512];
    snprintf(path, sizeof(path), "%s/size-maps.bin", s_fixtures);
    FILE *file = fopen(path, "rb");
    CHECK(file != NULL);
    uint8_t row[12]; /* the map, the flash's size and user2, 0 for a map there is none of */
    int served = 0;
    while (file != NULL && fread(row, 1, sizeof(row), file) == sizeof(row)) {
        const uint8_t map = row[0];
        const uint32_t size = le32(row + 4), user2 = le32(row + 8);
        memset(fake_flash, 0xFF, SECTOR);
        memcpy(fake_flash, "\xe9\x03\x03\x00\x7c\x05\x10\x40", 8);
        fake_flash[3] = (uint8_t)(map << 4 | 0x0F);
        fake.bound = 0x100000;
        layout_find(0x1840EF); /* 16 MB, large enough for each */
        CHECK(layout_flash.map == map);
        if (user2 == LINK_USER2) {
            CHECK(layout_flash.size == size && PARAMS_A == size - 0x3000 && PARAMS_B == size - 0x2000 &&
                  PARAMS_FLAG == size - 0x1000 && fake.bound == size);
            served++;
        } else {
            CHECK(layout_flash.size == 0 && fake.bound == 0x100000);
        }
        bool listed = false;
        for (size_t i = 0; i < sizeof(SIZE_MAPS) / sizeof(SIZE_MAPS[0]); i++) {
            if (SIZE_MAPS[i].map == map) {
                CHECK(SIZE_MAPS[i].size == size && SIZE_MAPS[i].user2 == user2);
                listed = true;
            }
        }
        CHECK(listed == (size != 0));
    }
    if (file != NULL) {
        fclose(file);
    }
    CHECK(served == 3);
}

static void test_a_1_mb_flash_is_laid_out_as_ever(void)
{
    sonoff_with_helper(LINK_USER1);
    CHECK(layout_flash.size == 0x100000 && PARAMS_A == 0xFD000 && PARAMS_B == 0xFE000 && PARAMS_FLAG == 0xFF000);
    /* On a larger chip too, and on one whose id tells no size, bounded alike. */
    static const uint32_t chips[] = {CHIP_1M, CHIP_4M, CHIP_UNTOLD};
    for (size_t i = 0; i < 3; i++) {
        sonoff_on(LINK_USER1, 2, chips[i]);
        uint32_t size;
        CHECK(plat_flash_size(&size) && size == 0x100000 && PARAMS_A == 0xFD000);
        CHECK(get(flash_handler, "at=0xff000&len=0x1000") == 0 && answered("200"));
        get(flash_handler, "at=0x100000&len=0x1000");
        CHECK(answered(STATUS_OUTSIDE));
        write_at(0x100000, s_data, SECTOR, false);
        CHECK(answered(STATUS_UNSAFE) && clear(0x100000, SECTOR));
    }
}

static void test_a_4_mb_flash_has_its_parameters_at_its_own_end(void)
{
    sonoff_on(LINK_USER2, 4, CHIP_4M);
    CHECK(layout_flash.size == 0x400000 && PARAMS_A == 0x3FD000 && layout_boot_start(live()) == LINK_USER2);
    layout_startup();
    /* Sonoff's slot chosen again, there: nothing written at a 1 MB flash's. */
    CHECK(PARAMS_FLAG == 0x3FF000 && fake_flash[PARAMS_FLAG] == 0 && layout_boot_start(live()) == LINK_USER1);
    CHECK(clear(0xFD000, 3 * SECTOR) && plat_has_fallback());
    pattern();
    write_at(0x200000, s_data, SECTOR, false);
    CHECK(answered("200") && memcmp(fake_flash + 0x200000, s_data, SECTOR) == 0);
    write_at(0x3FD000, s_data, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE)); /* a parameter sector, not whole */
    CHECK(get(flash_handler, "at=0x3ff000&len=0x1000") == 0 && answered("200"));
    static info_t info;
    static char text[256];
    info = (info_t){.text = text, .room = sizeof(text)};
    layout_info(&info);
    CHECK(strcmp(text, "flash size: 4194304\nflash chip size: 4194304\nsize map: 4\nparameters: 0x3fd000\n") == 0);
}

static void test_a_flash_not_served_is_neither_read_nor_written(void)
{
    /* Two 1 MB halves (5 and 6), a map there is none of, and a map larger
     * than its chip, or than a chip whose id tells no size may be. */
    static const struct {
        uint8_t map;
        uint32_t flash_id;
    } flashes[] = {{5, 0x1540EF}, {6, CHIP_4M}, {7, CHIP_4M}, {4, CHIP_1M}, {4, 0x1540EF}, {4, CHIP_UNTOLD},
                   {2, 0x1340EF}};
    for (size_t i = 0; i < sizeof(flashes) / sizeof(flashes[0]); i++) {
        sonoff_on(LINK_USER2, flashes[i].map, flashes[i].flash_id);
        fake.write_count = 0;
        layout_startup();
        CHECK(!plat_has_fallback());
        get(flash_handler, NULL);
        CHECK(answered(STATUS_FAILED));
        write_at(0x20000, s_data, SECTOR, false);
        CHECK(answered(STATUS_UNSAFE));
        write_at(RECORD_AT, s_data, SECTOR, false);
        CHECK(answered(STATUS_UNSAFE));
        erase_at(0x20000, SECTOR);
        CHECK(answered(STATUS_UNSAFE));
        get(layout_handler, "map=2"); /* the header's word is not another's to change */
        CHECK(answered(STATUS_UNSAFE) && fake.write_count == 0 && layout_flash.size == 0);
        char text[256], said_map[32];
        info_t info = {.text = text, .room = sizeof(text)};
        layout_info(&info);
        snprintf(said_map, sizeof(said_map), "size map: %u, not served\n", (unsigned)flashes[i].map);
        CHECK(strstr(text, said_map) != NULL && strstr(text, "flash size") == NULL &&
              strstr(text, "parameters") == NULL);
    }
}

static void test_a_flash_not_served_has_no_parameters_to_choose_by(void)
{
    /* Its layout's places are all 0, so sector 0 would be read as the first
     * copy: here bytes that name the running link, beside Sonoff's firmware
     * whole in the other, which the start would choose again by writing the
     * second copy over this helper. */
    sonoff_on(LINK_USER1, 5, 0x1540EF);
    fake_flash[1] = 0x87;
    fake_flash[2 * SECTOR] = 0;
    CHECK(layout_flash.size == 0 && layout_loader() == LOADER_BOOT_BIN &&
          layout_boot_start(fake_flash) == layout_running);
    uint32_t at;
    uint8_t header[BOOT_HEADER];
    CHECK(!live_params(&at, header));
    static uint8_t before[3 * SECTOR];
    memcpy(before, fake_flash, sizeof(before));
    fake.write_count = 0;
    layout_startup();
    CHECK(fake.write_count == 0 && memcmp(before, fake_flash, sizeof(before)) == 0 && !plat_has_fallback());
}

static void test_under_eboot_nothing_is_written_until_the_layout_is_told(void)
{
    under_eboot(CHIP_4M);
    pattern();
    char text[256];
    info_t info = {.text = text, .room = sizeof(text)};
    layout_info(&info);
    CHECK(strcmp(text, "flash chip size: 4194304\nsize map: not told\n") == 0);
    fake.write_count = 0;
    write_at(RECORD_AT, s_data, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "size map is not told") != NULL);
    erase_at(LINK_USER2, SECTOR);
    CHECK(answered(STATUS_UNSAFE) && fake.write_count == 0);
    /* Read to the chip's end, and no further. */
    CHECK(get(flash_handler, "at=0x3ff000&len=0x1000") == 0 && answered("200"));
    get(flash_handler, "at=0x3ff000&len=0x2000");
    CHECK(answered(STATUS_OUTSIDE));
    get(layout_handler, "map=4");
    CHECK(answered("200") && strcmp(said(), "size map: 4\n") == 0 && PARAMS_A == 0x3FD000);
    write_at(0x3F0000, s_data, SECTOR, false);
    CHECK(answered("200") && memcmp(fake_flash + 0x3F0000, s_data, SECTOR) == 0);
    /* A 1 MB chip's, and one whose id tells no size. */
    under_eboot(CHIP_UNTOLD);
    CHECK(get(flash_handler, "at=0xff000&len=0x1000") == 0 && answered("200"));
    get(flash_handler, "at=0x100000&len=0x1000");
    CHECK(answered(STATUS_OUTSIDE));
    get(layout_handler, "map=4");
    CHECK(answered(STATUS_UNSAFE));
    get(layout_handler, "map=2");
    CHECK(answered("200") && PARAMS_A == 0xFD000);
}

static void test_the_layout_told_is_one_served_and_kept_once_written_by(void)
{
    under_eboot(CHIP_4M);
    static const char *const malformed[] = {NULL, "", "map=", "map=x", "map=2x", "map=16", "map=-1", "size=2",
                                            "map=2&map=2222222222"};
    for (size_t i = 0; i < sizeof(malformed) / sizeof(malformed[0]); i++) {
        get(layout_handler, malformed[i]);
        CHECK(answered(STATUS_MALFORMED) && layout_flash.map == MAP_NOT_TOLD);
    }
    static const char *const refused[] = {"map=0", "map=5", "map=6", "map=7"};
    for (size_t i = 0; i < 4; i++) {
        get(layout_handler, refused[i]);
        CHECK(answered(STATUS_UNSAFE) && layout_flash.map == MAP_NOT_TOLD);
    }
    /* Told again alike, or another before anything is written: taken. */
    get(layout_handler, "map=4");
    get(layout_handler, "map=4");
    CHECK(answered("200") && layout_flash.map == 4);
    get(layout_handler, "map=2");
    CHECK(answered("200") && PARAMS_A == 0xFD000);
    pattern();
    write_at(RECORD_AT, s_data, SECTOR, false);
    CHECK(answered("200"));
    get(layout_handler, "map=4");
    CHECK(answered(STATUS_UNSAFE) && PARAMS_A == 0xFD000);
    get(layout_handler, "map=2");
    CHECK(answered("200"));
    /* Under boot.bin, the header's own map alone. */
    sonoff_on(LINK_USER1, 2, CHIP_4M);
    get(layout_handler, "map=2");
    CHECK(answered("200"));
    get(layout_handler, "map=4");
    CHECK(answered(STATUS_UNSAFE) && PARAMS_A == 0xFD000);
}

static void test_the_layout_is_kept_as_the_loader_changes_under_it(void)
{
    /* eboot written over boot.bin, as W1 and I1 end: its header's map is the
     * firmware's own, not Sonoff's. */
    sonoff_on(LINK_USER2, 4, CHIP_4M);
    uint8_t sector[SECTOR];
    memset(sector, 0xFF, sizeof(sector));
    memcpy(sector, "\xe9\x01\x03\x20\x5c\xf4\x10\x40", 8);
    write_at(0, sector, SECTOR, true);
    CHECK(answered("200") && layout_loader() == LOADER_EBOOT && PARAMS_A == 0x3FD000);
    pattern();
    write_at(0x200000, s_data, SECTOR, false);
    CHECK(answered("200"));
    /* boot.bin back, naming the layout: on.  Naming another: nothing after. */
    memcpy(sector, "\xe9\x03\x03\x40\x7c\x05\x10\x40", 8);
    write_at(0, sector, SECTOR, true);
    CHECK(answered("200"));
    write_at(0x201000, s_data, SECTOR, false);
    CHECK(answered("200"));
    sector[3] = 0x20;
    write_at(0, sector, SECTOR, true);
    CHECK(answered("200"));
    write_at(0x202000, s_data, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "names size map 2, not 4") != NULL && clear(0x202000, SECTOR));
    erase_at(0x201000, SECTOR);
    CHECK(answered(STATUS_UNSAFE) && !clear(0x201000, SECTOR));
    /* But sector 0 itself, whole and alone: the right boot.bin goes there, or
     * eboot, and all is written on. */
    char why[256];
    CHECK(!plat_may_write(0, 2 * SECTOR, true, why, sizeof(why)) && !plat_may_write(0, SECTOR, false, why, sizeof(why)));
    erase_at(0, SECTOR);
    CHECK(answered(STATUS_UNSAFE) && layout_loader() == LOADER_BOOT_BIN);
    sector[3] = 0x40;
    write_at(0, sector, SECTOR, true);
    CHECK(answered("200") && fake_flash[3] == 0x40);
    write_at(0x202000, s_data, SECTOR, false);
    CHECK(answered("200"));
    sector[3] = 0x20;
    write_at(0, sector, SECTOR, true);
    memcpy(sector, "\xe9\x01\x03\x20\x5c\xf4\x10\x40", 8);
    write_at(0, sector, SECTOR, true);
    CHECK(answered("200") && layout_loader() == LOADER_EBOOT);
    write_at(0x203000, s_data, SECTOR, false);
    CHECK(answered("200") && PARAMS_A == 0x3FD000);
}

/* A beacon's elements: its SSID, then `rsn` (an RSN element's body, NULL
 * for none). */
static size_t elements(uint8_t *out, const uint8_t *rsn, size_t rsn_length)
{
    size_t n = 0;
    out[n++] = 0;
    out[n++] = 4;
    memcpy(out + n, "Home", 4);
    n += 4;
    if (rsn != NULL) {
        out[n++] = 48;
        out[n++] = (uint8_t)rsn_length;
        memcpy(out + n, rsn, rsn_length);
        n += rsn_length;
    }
    return n;
}

static void test_each_kind_of_network_is_read_from_its_rsn_element(void)
{
    /* The bodies the emulator's access point sends (bekensim's wpa2.cpp,
     * rsn_ie_body): CCMP group and pairwise, then the key managements, then
     * the capabilities. */
    static const uint8_t wpa2[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 2, 0, 0};
    static const uint8_t mixed[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 2, 0, 0, 0x0f, 0xac, 2,
                                    0, 0x0f, 0xac, 8, 0x80, 0};
    static const uint8_t wpa3[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 8, 0xc0, 0};
    static const uint8_t mixed_required[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 2, 0, 0, 0x0f, 0xac, 2,
                                             0, 0x0f, 0xac, 8, 0xc0, 0};
    uint8_t buffer[64];
    CHECK(layout_security(buffer, elements(buffer, NULL, 0), 0x0421, false) == SECURITY_OPEN);
    CHECK(layout_security(buffer, elements(buffer, NULL, 0), 0x0431, false) == SECURITY_WEP);
    CHECK(layout_security(buffer, elements(buffer, wpa2, sizeof(wpa2)), 0x0431, false) == SECURITY_WPA2);
    CHECK(layout_security(buffer, elements(buffer, mixed, sizeof(mixed)), 0x0431, false) == SECURITY_WPA2_WPA3);
    CHECK(layout_security(buffer, elements(buffer, wpa3, sizeof(wpa3)), 0x0431, false) == SECURITY_WPA3);
    /* Offering both but requiring protected management frames: joined by PSK
     * with them, which a station without SAE may have. */
    CHECK(layout_security(buffer, elements(buffer, mixed_required, sizeof(mixed_required)), 0x0431, false) ==
          SECURITY_WPA2_PMF);
    /* WPA's vendor element alone. */
    const uint8_t wpa[] = {0, 4, 'H', 'o', 'm', 'e', 221, 6, 0x00, 0x50, 0xf2, 0x01, 1, 0};
    CHECK(layout_security(wpa, sizeof(wpa), 0x0431, false) == SECURITY_WPA);
    /* Cut short, or 802.1X alone: not known. */
    CHECK(layout_security(buffer, elements(buffer, wpa2, 10), 0x0431, false) == SECURITY_UNKNOWN);
    static const uint8_t enterprise[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 1, 0, 0};
    CHECK(layout_security(buffer, elements(buffer, enterprise, sizeof(enterprise)), 0x0431, false) == SECURITY_UNKNOWN);
}

static void test_protected_management_frames_required_with_psk_alone_is_its_own_kind(void)
{
    static const uint8_t required[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 2, 0xc0, 0};
    static const uint8_t capable[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 2, 0x80, 0};
    /* PSK-SHA256 alone: management frames required decide it; without, a
     * handshake no layer knows its station does. */
    static const uint8_t sha256[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 6, 0xc0, 0};
    static const uint8_t sha256_capable[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 6,
                                             0x80, 0};
    uint8_t buffer[64];
    CHECK(layout_security(buffer, elements(buffer, required, sizeof(required)), 0x0431, false) == SECURITY_WPA2_PMF);
    CHECK(layout_security(buffer, elements(buffer, capable, sizeof(capable)), 0x0431, false) == SECURITY_WPA2);
    CHECK(layout_security(buffer, elements(buffer, sha256, sizeof(sha256)), 0x0431, false) == SECURITY_WPA2_PMF);
    CHECK(layout_security(buffer, elements(buffer, sha256_capable, sizeof(sha256_capable)), 0x0431, false) ==
          SECURITY_UNKNOWN);
}

static void test_elements_cut_short_are_read_by_the_privacy_bit(void)
{
    static const uint8_t wpa2[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 2, 0, 0};
    uint8_t buffer[64];
    const size_t whole = elements(buffer, wpa2, sizeof(wpa2));
    /* The RSN element running past what was passed: unknown, never WEP or
     * open, whatever the privacy bit says. */
    for (size_t cut = whole - sizeof(wpa2) - 1; cut < whole; cut++) {
        CHECK(layout_security(buffer, cut, 0x0431, true) == SECURITY_UNKNOWN);
        CHECK(layout_security(buffer, cut, 0x0421, true) == SECURITY_UNKNOWN);
    }
    /* Cut where an element ends, no RSN element heard: with the privacy bit
     * set one may have followed; clear, there is none (802.11 9.4.1.4). */
    CHECK(layout_security(buffer, elements(buffer, NULL, 0), 0x0431, true) == SECURITY_UNKNOWN);
    CHECK(layout_security(buffer, elements(buffer, NULL, 0), 0x0421, true) == SECURITY_OPEN);
    /* The RSN element whole within the cut: read. */
    CHECK(layout_security(buffer, whole, 0x0431, true) == SECURITY_WPA2);
    /* WPA's vendor element cut off, from its id on: unknown with the bit
     * clear too.  Another vendor's, cut off where its OUI says so: open. */
    const uint8_t wpa[] = {0, 4, 'H', 'o', 'm', 'e', 221, 22, 0x00, 0x50, 0xf2, 0x01, 1, 0};
    for (size_t cut = 7; cut <= sizeof(wpa); cut++) {
        CHECK(layout_security(wpa, cut, 0x0421, true) == SECURITY_UNKNOWN);
    }
    const uint8_t other[] = {0, 4, 'H', 'o', 'm', 'e', 221, 22, 0x00, 0x10, 0x18, 0x02, 1, 0};
    CHECK(layout_security(other, sizeof(other), 0x0421, true) == SECURITY_OPEN);
    CHECK(layout_security(other, sizeof(other), 0x0431, true) == SECURITY_UNKNOWN);
}

/* A beacon named `ssid`, with `rsn` (an RSN element's body, NULL for open),
 * then the four bytes of its FCS: as the emulator's access point sent one at
 * first (rates, channel, TIM, ERP, extended rates, RSN), or, `as_routers`,
 * as routers and the emulator's now send one (bekensim's wifipeer.cpp,
 * ap_ies: a country after the TIM, HT capabilities and operation after the
 * RSN element's place).  What the SDK passes of it, at most 112 bytes, is
 * what follows in `out`, and the rest of `out` is not the frame's.  Its
 * rx_ctrl length, which counts the FCS. */
static size_t beacon_of(uint8_t *out, size_t room, const char *ssid, const uint8_t *rsn, size_t rsn_length,
                        bool as_routers)
{
    memset(out, 0xA5, room); /* past the frame: not the frame's */
    size_t n = 0;
    out[n++] = 0x80; /* a beacon */
    n = MGMT_HEADER;
    memcpy(out + 16, "\x02\x00\x00\x00\x00\x01", 6);
    n += 8 + 2; /* timestamp, interval */
    const uint16_t capabilities = rsn != NULL ? 0x0431 : 0x0421;
    out[n++] = (uint8_t)capabilities;
    out[n++] = (uint8_t)(capabilities >> 8);
    static const uint8_t after_ssid[] = {1, 8, 0x82, 0x84, 0x8b, 0x96, 0x0c, 0x12, 0x18, 0x24, /* rates */
                                         3, 1, 1,                                              /* channel */
                                         5, 4, 0, 1, 0, 0,                                     /* TIM */
                                         42, 1, 0,                                             /* ERP */
                                         50, 4, 0x30, 0x48, 0x60, 0x6c};                       /* extended rates */
    out[n++] = 0;
    out[n++] = (uint8_t)strlen(ssid);
    memcpy(out + n, ssid, strlen(ssid));
    n += strlen(ssid);
    if (as_routers) {
        /* rates, channel, TIM, then the country, the ERP and extended rates */
        memcpy(out + n, after_ssid, 19);
        n += 19;
        memcpy(out + n, "\x07\x06" "DE \x01\x0d\x14", 8);
        n += 8;
        memcpy(out + n, after_ssid + 19, sizeof(after_ssid) - 19);
        n += sizeof(after_ssid) - 19;
    } else {
        memcpy(out + n, after_ssid, sizeof(after_ssid));
        n += sizeof(after_ssid);
    }
    if (rsn != NULL) {
        out[n++] = 48;
        out[n++] = (uint8_t)rsn_length;
        memcpy(out + n, rsn, rsn_length);
        n += rsn_length;
    }
    if (as_routers) {
        /* HT capabilities (26 bytes) and HT operation (22), after the RSN
         * element's place */
        out[n++] = 45;
        out[n++] = 26;
        memset(out + n, 0, 26);
        memcpy(out + n, "\xad\x01\x17\xff\xff", 5);
        n += 26;
        out[n++] = 61;
        out[n++] = 22;
        memset(out + n, 0, 22);
        out[n] = 1;
        n += 22;
    }
    memcpy(out + n, "\x5e\x1f\x9c\xd2", 4); /* its FCS */
    return n + 4;
}

static size_t beacon(uint8_t *out, size_t room, const char *ssid, const uint8_t *rsn, size_t rsn_length)
{
    return beacon_of(out, room, ssid, rsn, rsn_length, false);
}

static size_t routers(uint8_t *out, size_t room, const char *ssid, const uint8_t *rsn, size_t rsn_length)
{
    return beacon_of(out, room, ssid, rsn, rsn_length, true);
}

static const uint8_t WPA2[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 2, 0, 0};
static const uint8_t MIXED[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 2, 0, 0, 0x0f, 0xac, 2,
                                0, 0x0f, 0xac, 8, 0x80, 0};
static const uint8_t WPA3[] = {1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 4, 1, 0, 0, 0x0f, 0xac, 8, 0xc0, 0};

static void test_a_heard_beacons_fcs_is_not_read_as_an_element(void)
{
    uint8_t frame[160];
    /* The rx_ctrl length counts the FCS (the emulator's MAC, as the
     * hardware's, reports the frame and its FCS): an open network's
     * elements end four bytes before it. */
    const size_t open = beacon(frame, sizeof(frame), "home-wifi", NULL, 0);
    CHECK(open == 79);
    bool cut = true;
    CHECK(layout_heard_length(open, &cut) == 75 && !cut);
    CHECK(layout_heard_security(frame, open) == SECURITY_OPEN);
    CHECK(layout_heard_security(frame, beacon(frame, sizeof(frame), "home-wifi", WPA2, sizeof(WPA2))) == SECURITY_WPA2);
    CHECK(layout_heard_security(frame, beacon(frame, sizeof(frame), "home-wifi", MIXED, sizeof(MIXED))) ==
          SECURITY_WPA2_WPA3);
    CHECK(layout_heard_security(frame, beacon(frame, sizeof(frame), "home-wifi", WPA3, sizeof(WPA3))) == SECURITY_WPA3);
    /* Open with a name of 30 characters: 96 bytes, whole. */
    CHECK(layout_heard_security(frame, beacon(frame, sizeof(frame), "home-wifi-with-a-long-name-xyz", NULL, 0)) ==
          SECURITY_OPEN);
}

static void test_a_heard_beacon_ending_by_byte_112_is_whole(void)
{
    uint8_t frame[160];
    /* WPA2 beacons of 110 bytes and of 112: the FCS past what the SDK
     * passes, the frame itself within it. */
    const size_t of_110 = beacon(frame, sizeof(frame), "home-wifi-22-chars-abc", WPA2, sizeof(WPA2));
    CHECK(of_110 == 114);
    bool cut = true;
    CHECK(layout_heard_length(of_110, &cut) == 110 && !cut);
    CHECK(layout_heard_security(frame, of_110) == SECURITY_WPA2);
    const size_t of_112 = beacon(frame, sizeof(frame), "home-wifi-24-chars-abcde", WPA2, sizeof(WPA2));
    CHECK(of_112 == 116);
    CHECK(layout_heard_length(of_112, &cut) == 112 && !cut);
    CHECK(layout_heard_security(frame, of_112) == SECURITY_WPA2);
    /* One byte longer, its RSN element cut by one: unknown. */
    const size_t of_113 = beacon(frame, sizeof(frame), "home-wifi-25-chars-abcdef", WPA2, sizeof(WPA2));
    CHECK(of_113 == 117);
    CHECK(layout_heard_length(of_113, &cut) == 112 && cut);
    CHECK(layout_heard_security(frame, of_113) == SECURITY_UNKNOWN);
}

static void test_an_rsn_element_past_byte_112_reads_as_unknown(void)
{
    uint8_t frame[160];
    /* A name of 30 characters: the RSN element starts at byte 96 and runs
     * past 112, for WPA2 (to 118) and mixed (to 122).  Never WEP or open. */
    const char *const name = "home-wifi-with-a-long-name-xyz";
    const size_t wpa2 = beacon(frame, sizeof(frame), name, WPA2, sizeof(WPA2));
    CHECK(wpa2 == 122);
    bool cut = false;
    CHECK(layout_heard_length(wpa2, &cut) == 112 && cut);
    CHECK(layout_heard_security(frame, wpa2) == SECURITY_UNKNOWN);
    const size_t mixed = beacon(frame, sizeof(frame), name, MIXED, sizeof(MIXED));
    CHECK(mixed == 126);
    CHECK(layout_heard_security(frame, mixed) == SECURITY_UNKNOWN);
    /* Nor as WEP from bytes past the frame's 112 that happen to end an element. */
    frame[112] = 0;
    CHECK(layout_heard_security(frame, mixed) == SECURITY_UNKNOWN);
    /* Shorter than a beacon's fixed fields, and an FCS alone: unknown. */
    CHECK(layout_heard_security(frame, MGMT_HEADER + BEACON_FIXED - 1 + 4) == SECURITY_UNKNOWN);
    CHECK(layout_heard_length(3, &cut) == 0 && !cut);
}

static void test_a_routers_beacon_is_read_past_the_112_byte_bound_where_it_can_be(void)
{
    uint8_t frame[200];
    bool cut = false;
    /* Named home-wifi: the RSN element at byte 83, whole; HT capabilities
     * after it whole by byte 111, and HT operation cut. */
    const size_t open = routers(frame, sizeof(frame), "home-wifi", NULL, 0);
    CHECK(open == 139);
    CHECK(layout_heard_length(open, &cut) == 112 && cut);
    /* No RSN element where it would be, and the privacy bit clear: open. */
    CHECK(layout_heard_security(frame, open) == SECURITY_OPEN);
    CHECK(layout_heard_security(frame, routers(frame, sizeof(frame), "home-wifi", WPA2, sizeof(WPA2))) ==
          SECURITY_WPA2);
    CHECK(layout_heard_security(frame, routers(frame, sizeof(frame), "home-wifi", MIXED, sizeof(MIXED))) ==
          SECURITY_WPA2_WPA3);
    CHECK(layout_heard_security(frame, routers(frame, sizeof(frame), "home-wifi", WPA3, sizeof(WPA3))) ==
          SECURITY_WPA3);
    /* The privacy bit set and no RSN element: WEP, or WPA's vendor element
     * to come after the cut. Unknown, never WEP. */
    routers(frame, sizeof(frame), "home-wifi", NULL, 0);
    frame[MGMT_HEADER + 10] |= 0x10;
    CHECK(layout_heard_security(frame, open) == SECURITY_UNKNOWN);
}

static void test_a_routers_beacon_with_a_long_name_reads_its_cut_rsn_element_as_unknown(void)
{
    uint8_t frame[200];
    /* A name of 30 characters: the RSN element starts at byte 104 and runs
     * past 112, for WPA2 and mixed alike: unknown, never WEP or open. */
    const char *const name = "home-wifi-with-a-long-name-xyz";
    CHECK(layout_heard_security(frame, routers(frame, sizeof(frame), name, WPA2, sizeof(WPA2))) == SECURITY_UNKNOWN);
    CHECK(layout_heard_security(frame, routers(frame, sizeof(frame), name, MIXED, sizeof(MIXED))) ==
          SECURITY_UNKNOWN);
    /* Open: HT capabilities, from byte 104, cut too, but the privacy bit is
     * clear, which an RSN element sets: open. */
    CHECK(layout_heard_security(frame, routers(frame, sizeof(frame), name, NULL, 0)) == SECURITY_OPEN);
    /* The privacy bit clear and an RSN element cut off all the same: unknown. */
    const size_t cut_rsn = routers(frame, sizeof(frame), name, WPA2, sizeof(WPA2));
    frame[MGMT_HEADER + 10] &= (uint8_t)~0x10;
    CHECK(layout_heard_security(frame, cut_rsn) == SECURITY_UNKNOWN);
}

static void test_a_write_in_the_tail_needs_no_pin_and_one_over_sonoff_does(void)
{
    sonoff_with_helper(LINK_USER1);
    layout_startup();
    core_start();
    pattern(); /* its first sector: the write limit here */
    write_at(RECORD_AT, s_data, SECTOR - 4, false);
    CHECK(answered("200") && memcmp(fake_flash + RECORD_AT, s_data, SECTOR - 4) == 0);
    CHECK(clear(RECORD_AT + SECTOR - 4, 4));
    CHECK(plat_has_fallback()); /* Sonoff's still the next start */
    erase_at(LINK_USER2, SECTOR);
    CHECK(answered("200") && clear(LINK_USER2, SECTOR));
    CHECK(!plat_has_fallback() && layout_boot_start(live()) == LINK_USER1);
}

static void test_the_wifi_sector_is_read_at_start(void)
{
    sonoff_with_helper(LINK_USER1);
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    memcpy(fake_flash + WIFI_SECTOR_AT, sector, SECTOR);
    core_start();
    CHECK(fake.started && fake.started_home && memcmp(fake.home.ssid, "Home-2G", 8) == 0);
}

static void test_started_by_eboot_its_wifi_sector_is_the_first_past_its_image(void)
{
    /* As a move sends it through Tasmota's or ESPHome's update: eboot in
     * sector 0, this helper's e9 image at 0x1000 (two segments, 0x5010 bytes
     * in all with the checksum's line), the network in the sector after it. */
    sonoff_with_helper(LINK_USER1);
    put_le32(fake_flash + 4, 0x4010F45C); /* eboot's entry */
    memset(fake_flash + LINK_USER1, 0, 0x6000);
    fake_flash[LINK_USER1] = IMAGE_E9;
    fake_flash[LINK_USER1 + 1] = 2;
    put_le32(fake_flash + LINK_USER1 + 8 + 4, 0x4000);
    put_le32(fake_flash + LINK_USER1 + 8 + 8 + 0x4000 + 4, 0xFF0);
    CHECK(layout_e9_end(LINK_USER1, LINK_USER1 + LINK_MOST) == LINK_USER1 + 0x5010);
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    memcpy(fake_flash + LINK_USER1 + 0x6000, sector, SECTOR);
    layout_startup();
    uint32_t at;
    CHECK(plat_wifi_sector(&at) && at == LINK_USER1 + 0x6000);
    core_start();
    CHECK(fake.started && fake.started_home && memcmp(fake.home.ssid, "Home-2G", 8) == 0);
    /* Its own image ends where that sector begins, not LINK_MOST on: the way
     * back writes the backup over the sector, so a cut after Sonoff's
     * firmware is whole leaves no password there, though no restart cleared
     * it. */
    uint32_t start, end;
    plat_own_image(&start, &end);
    CHECK(start == LINK_USER1 && end == LINK_USER1 + 0x6000);
    get(info_handler, NULL);
    CHECK(strstr(said(), "own image: 0x1000 to 0x7000\n") != NULL);
    erase_at(LINK_USER1 + 0x6000, SECTOR);
    CHECK(answered("200") && clear(LINK_USER1 + 0x6000, SECTOR));
    memcpy(fake_flash + LINK_USER1 + 0x6000, sector, SECTOR);
    /* Leaving, it clears that sector, not the tail's. */
    CHECK(core_clear_wifi_sector() && clear(LINK_USER1 + 0x6000, SECTOR));
    /* Started by boot.bin, the tail's, as a move between links writes it. */
    sonoff_with_helper(LINK_USER1);
    layout_startup();
    CHECK(plat_wifi_sector(&at) && at == WIFI_SECTOR_AT);
    /* An image that runs on past where a user link may: the tail's. */
    sonoff_with_helper(LINK_USER1);
    put_le32(fake_flash + 4, 0x4010F45C);
    fake_flash[LINK_USER1] = IMAGE_E9;
    fake_flash[LINK_USER1 + 1] = 1;
    put_le32(fake_flash + LINK_USER1 + 8 + 4, LINK_MOST);
    CHECK(layout_e9_end(LINK_USER1, LINK_USER1 + LINK_MOST) == 0);
    layout_startup();
    CHECK(plat_wifi_sector(&at) && at == WIFI_SECTOR_AT);
}

static void test_info_says_the_links_and_the_boot_parameter(void)
{
    sonoff_with_helper(LINK_USER2);
    layout_startup();
    get(info_handler, NULL);
    CHECK(strstr(said(), "running slot: user2 at 0x81000\n") != NULL);
    CHECK(strstr(said(), "fallback slot: user1 at 0x1000\n") != NULL);
    CHECK(strstr(said(), "boot: normal 0x1000\n") != NULL);
    CHECK(strstr(said(), "run record: 0xf5000\n") != NULL);
    /* Which start this is, beside boot.bin's own "boot" line. */
    CHECK(strstr(said(), "\nboot id: ") != NULL && strstr(said(), "\nuptime: ") != NULL);
}

static const struct test TESTS[] = {
    TEST(test_the_boot_parameter_is_read_as_esp8266_boot_reads_it),
    TEST(test_the_boot_parameter_is_set_as_esp8266_boot_sets_it),
    TEST(test_the_normal_mode_parameter_is_written_as_esp8266_boot_writes_it),
    TEST(test_boot_v1_2s_parameter_is_read_and_set_in_its_own_form),
    TEST(test_each_version_is_read_in_its_own_form),
    TEST(test_boot_v1_2s_slot_is_written_as_its_whole_nibble),
    TEST(test_an_option_a_run_on_boot_v1_2_pins_in_its_normal_mode_alone),
    TEST(test_a_parameter_of_a_version_not_known_is_never_rewritten),
    TEST(test_at_start_sonoffs_slot_is_selected_again),
    TEST(test_a_spoilt_sonoff_image_is_not_selected),
    TEST(test_the_next_start_is_never_this_helpers_own_image),
    TEST(test_sector_0_is_written_whole_its_header_last),
    TEST(test_the_live_parameter_copy_is_never_written),
    TEST(test_a_write_over_sonoff_pins_this_link_first),
    TEST(test_the_high_link_is_pinned_in_enhanced_mode_falling_back_to_itself),
    TEST(test_the_sdks_check_of_its_parameters_is_never_left_wrong),
    TEST(test_sector_0_and_the_parameters_are_never_pinned_for),
    TEST(test_under_eboot_nothing_is_pinned),
    TEST(test_the_record_and_the_wifi_sector_are_in_the_tail),
    TEST(test_a_restart_into_a_link_is_checked),
    TEST(test_a_restart_into_a_user_link_reads_the_normal_mode_parameter),
    TEST(test_an_image_is_checked_without_reading_past_its_end),
    TEST(test_sonoffs_wifi_is_read_with_the_key_in_its_app),
    TEST(test_a_key_that_is_none_is_passed_over),
    TEST(test_settings_whose_fill_is_wrong_are_not_read),
    TEST(test_the_settings_read_are_not_left_in_memory),
    TEST(test_the_settings_are_read_whatever_their_strings_hold),
    TEST(test_the_earlier_records_wifi_is_read_where_the_stores_give_none),
    TEST(test_no_store_is_read_as_an_earlier_record),
    TEST(test_each_size_map_is_served_or_not),
    TEST(test_a_1_mb_flash_is_laid_out_as_ever),
    TEST(test_a_4_mb_flash_has_its_parameters_at_its_own_end),
    TEST(test_a_flash_not_served_is_neither_read_nor_written),
    TEST(test_a_flash_not_served_has_no_parameters_to_choose_by),
    TEST(test_under_eboot_nothing_is_written_until_the_layout_is_told),
    TEST(test_the_layout_told_is_one_served_and_kept_once_written_by),
    TEST(test_the_layout_is_kept_as_the_loader_changes_under_it),
    TEST(test_each_kind_of_network_is_read_from_its_rsn_element),
    TEST(test_protected_management_frames_required_with_psk_alone_is_its_own_kind),
    TEST(test_elements_cut_short_are_read_by_the_privacy_bit),
    TEST(test_a_heard_beacons_fcs_is_not_read_as_an_element),
    TEST(test_a_heard_beacon_ending_by_byte_112_is_whole),
    TEST(test_an_rsn_element_past_byte_112_reads_as_unknown),
    TEST(test_a_routers_beacon_is_read_past_the_112_byte_bound_where_it_can_be),
    TEST(test_a_routers_beacon_with_a_long_name_reads_its_cut_rsn_element_as_unknown),
    TEST(test_a_write_in_the_tail_needs_no_pin_and_one_over_sonoff_does),
    TEST(test_the_wifi_sector_is_read_at_start),
    TEST(test_started_by_eboot_its_wifi_sector_is_the_first_past_its_image),
    TEST(test_info_says_the_links_and_the_boot_parameter),
};

int main(int argc, char **argv)
{
    return run_tests(TESTS, sizeof(TESTS) / sizeof(TESTS[0]), argc, argv);
}
