/*
 * The helper's core with a BK7238's layout (layout_libretiny.c, included
 * whole for its state), tried against the made-up device of fake_platform.h
 * holding a made-up bootloader: its FAL table where the S61's bootloader
 * has it, its bytes CRC-striped as stored.  Run by
 * tests/repo/test_helper_core.py, as harness.h says.
 */

#include "helper_core.c"
#include "layout_libretiny.c"

#include "harness.h"

/* Where the S61's bootloader keeps its FAL table, in its own (striped) space:
 * in the flash's sector 0xE000. */
#define TABLE_LOGICAL 0xD2EC
#define TABLE_SECTOR 0xE000

static void put_le32(uint8_t *at, uint32_t value)
{
    for (int i = 0; i < 4; i++) {
        at[i] = (uint8_t)(value >> (8 * i));
    }
}

/* `length` bytes of the bootloader's own space written where they are
 * stored, past the stripes' CRCs. */
static void put_logical(uint32_t at, const uint8_t *data, uint32_t length)
{
    for (uint32_t i = 0; i < length; i++) {
        fake_flash[physical(at + i)] = data[i];
    }
}

static void fal_entry(uint8_t entry[FAL_ENTRY], const char *name, const char *device, uint32_t offset,
                      uint32_t length)
{
    memset(entry, 0, FAL_ENTRY);
    memcpy(entry, "01PE", 4);
    memcpy(entry + FAL_NAME_AT, name, strlen(name));
    memcpy(entry + 28, device, strlen(device));
    put_le32(entry + FAL_OFFSET_AT, offset);
    put_le32(entry + FAL_LENGTH_AT, length);
    put_le32(entry + FAL_CRC_AT, layout_crc32(0, entry, FAL_CRC_AT));
}

/* The bootloader's table, its app named `app` on `device` at `app_at`
 * (in the device's bytes), its download slot at `download`. */
static void bootloader_with(const char *app, const char *device, uint32_t app_at, uint32_t app_length,
                            uint32_t download, uint32_t length)
{
    uint8_t entry[FAL_ENTRY];
    fal_entry(entry, "bootloader", FAL_STRIPED_DEVICE, 0, 0x10000);
    put_logical(TABLE_LOGICAL, entry, FAL_ENTRY);
    fal_entry(entry, app, device, app_at, app_length);
    put_logical(TABLE_LOGICAL + FAL_ENTRY, entry, FAL_ENTRY);
    fal_entry(entry, "download", "beken_onchip", download, length);
    put_logical(TABLE_LOGICAL + 2 * FAL_ENTRY, entry, FAL_ENTRY);
}

/* The bootloader's table, the S61's but for its download slot at `download`. */
static void bootloader_installing_from(uint32_t download, uint32_t length)
{
    bootloader_with("app", FAL_STRIPED_DEVICE, 0x10000, 0x250000, download, length);
}

/* The device as the S61: its bootloader's table, the layout's state as it
 * starts. */
static void s61(void)
{
    s_table_read = s_table_ours = s_app_found = s_app_striped = s_slot_known = s_slot_whole = false;
    s_table_at = s_download_at = s_download_length = s_app_at = s_app_length = s_slot_length = 0;
    bootloader_installing_from(DOWNLOAD_AT, DOWNLOAD_END - DOWNLOAD_AT);
}

/* A made-up RBL of a body `length` long, its CRCs right, in `rbl`: the
 * header, then the body. */
static uint32_t made_rbl(uint8_t *rbl, uint32_t length, const char *name)
{
    memset(rbl, 0, RBL_HEADER);
    memcpy(rbl, "RBL\0", 4);
    put_le32(rbl + 4, 0x102);
    memcpy(rbl + RBL_NAME_AT, name, strlen(name));
    memcpy(rbl + 28, "5.0.0", 5);
    for (uint32_t i = 0; i < length; i++) {
        rbl[RBL_HEADER + i] = (uint8_t)(i * 13 + 7);
    }
    put_le32(rbl + RBL_BODY_CRC_AT, layout_crc32(0, rbl + RBL_HEADER, length));
    put_le32(rbl + RBL_BODY_SIZE_AT - 4, length * 2);
    put_le32(rbl + RBL_BODY_SIZE_AT, length);
    put_le32(rbl + RBL_HEADER_CRC_AT, layout_crc32(0, rbl, RBL_HEADER_CRC_AT));
    return RBL_HEADER + length;
}

static uint8_t s_rbl[3 * SECTOR];

/* A whole RBL in the slot, put there as the bootloader would find it. */
static uint32_t rbl_in_slot(void)
{
    const uint32_t length = made_rbl(s_rbl, sizeof(s_rbl) - RBL_HEADER - 100, "app");
    memcpy(fake_flash + DOWNLOAD_AT, s_rbl, length);
    return length;
}

static bool unchanged(uint32_t at, uint32_t length, uint8_t was)
{
    for (uint32_t i = 0; i < length; i++) {
        if (fake_flash[at + i] != was) {
            return false;
        }
    }
    return true;
}

static void test_the_crc_is_zlibs(void)
{
    CHECK(layout_crc32(0, "123456789", 9) == 0xCBF43926);
    CHECK(layout_crc32(layout_crc32(0, "1234", 4), "56789", 5) == 0xCBF43926);
}

static void test_info_says_the_table_its_image_the_record_and_the_slot(void)
{
    s61();
    fake.now_us = 12000000;
    get(info_handler, NULL);
    char expected[440];
    snprintf(expected, sizeof(expected),
             "partition table: 0xe000\npartition table sha256: %s\nown image: 0x11000 to 0x286000\n"
             "write limit: 65536\nrun record: 0x3de000\nboot id: %s\nuptime: 12\n"
             "running slot: app at 0x11000, 0x275000 bytes\n"
             "download slot: download at 0x286000, 0x15a000 bytes\nfallback slot: none\n",
             sha_of(fake_flash + TABLE_SECTOR, SECTOR), boot_id());
    CHECK(answered("200") && strstr(said(), expected) != NULL);
    const uint32_t length = rbl_in_slot();
    plat_wrote();
    get(info_handler, NULL);
    snprintf(expected, sizeof(expected), "\nfallback slot: download at 0x286000, 0x%lx bytes\n", (unsigned long)length);
    CHECK(strstr(said(), expected) != NULL);
}

static void test_only_the_download_slot_is_written(void)
{
    s61();
    const size_t length = pattern();
    const uint8_t table[1] = {fake_flash[TABLE_SECTOR]};
    const struct { uint32_t at, length; bool whole; } refused[] = {
        {0x0, SECTOR, true},       {TABLE_SECTOR, SECTOR, true}, {0x10000, SECTOR, false}, {APP_AT, SECTOR, false},
        {APP_END - SECTOR, SECTOR, false}, {0x3E0000, SECTOR, false}, {0x3E1000, SECTOR, true},
        {0x3E2000, SECTOR, false}, {0x3FF000, SECTOR, true}, {DOWNLOAD_END - SECTOR, 2 * SECTOR, false},
    };
    for (size_t i = 0; i < sizeof(refused) / sizeof(refused[0]); i++) {
        write_at(refused[i].at, s_data, refused[i].length, refused[i].whole);
        CHECK(answered(STATUS_UNSAFE) && strstr(said(), "Nothing was written.") != NULL);
    }
    write_at(0x3E0000, s_data, SECTOR, false);
    CHECK(strstr(said(), "A write is inside the download slot, 0x286000 to 0x3e0000") != NULL);
    CHECK(fake.write_count == 0 && fake_flash[TABLE_SECTOR] == table[0] && unchanged(0x3E0000, 0x20000, 0xFF));
    const uint32_t taken[] = {DOWNLOAD_AT, 0x300000, RECORD_AT, DOWNLOAD_END - SECTOR};
    for (size_t i = 0; i < sizeof(taken) / sizeof(taken[0]); i++) {
        write_at(taken[i], s_data, i < 3 ? length : SECTOR, false);
        CHECK(answered("200"));
    }
}

static void test_an_erase_is_only_in_the_slot(void)
{
    s61();
    erase_at(APP_END - SECTOR, SECTOR);
    CHECK(answered(STATUS_UNSAFE) && strcmp(said(), "An erase is whole sectors from 0x286000 on. Nothing was erased.\n")
                                         == 0);
    erase_at(DOWNLOAD_END, SECTOR);
    CHECK(answered(STATUS_UNSAFE));
    erase_at(0x0, SECTOR);
    CHECK(answered(STATUS_UNSAFE));
    memset(fake_flash + 0x300000, 0, SECTOR);
    erase_at(0x300000, SECTOR);
    CHECK(answered("200") && clear(0x300000, SECTOR));
}

static void test_a_bootloader_installing_from_elsewhere_has_nothing_written(void)
{
    s61();
    bootloader_installing_from(0x132000, 0xA6000); /* the SDK's 2 MB table */
    pattern();
    write_at(0x300000, s_data, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "This device's bootloader installs from 0x132000+0xa6000, not the "
                                                    "download slot at 0x286000+0x15a000") != NULL);
    CHECK(clear(0x300000, SECTOR));
    /* A slot of the same length elsewhere. */
    reset();
    s61();
    bootloader_installing_from(0x200000, DOWNLOAD_END - DOWNLOAD_AT);
    write_at(0x300000, s_data, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE) && clear(0x300000, SECTOR));
    /* No table at all. */
    reset();
    s61();
    memset(fake_flash, 0xFF, BOOTLOADER_END);
    write_at(0x300000, s_data, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE) && clear(0x300000, SECTOR));
}

static void test_a_bootloader_keeping_its_app_elsewhere_has_nothing_written(void)
{
    const uint32_t slot = DOWNLOAD_END - DOWNLOAD_AT;
    /* Ending as far as the slot, or short of it, as an app partition may. */
    const struct {
        const char *name, *device;
        uint32_t at, length;
        bool taken;
    } apps[] = {
        {"app", FAL_STRIPED_DEVICE, 0x10000, 0x250000, true},
        {"app", FAL_STRIPED_DEVICE, 0x10000, 0x200000, true},
        {"app", FAL_STRIPED_DEVICE, 0x10000, 0x250001, false},  /* into the slot */
        {"app", FAL_STRIPED_DEVICE, 0x20000, 0x200000, false},  /* not where this helper runs */
        {"app", FAL_STRIPED_DEVICE, 0x10000, 0xFFFFFFF0, false},  /* its end past 4 GiB */
        {"app", "beken_onchip", 0x11000, 0x250000, false},      /* not striped */
        {"apps", FAL_STRIPED_DEVICE, 0x10000, 0x250000, false}, /* no app entry */
    };
    for (size_t i = 0; i < sizeof(apps) / sizeof(apps[0]); i++) {
        reset();
        s61();
        bootloader_with(apps[i].name, apps[i].device, apps[i].at, apps[i].length, DOWNLOAD_AT, slot);
        pattern();
        write_at(0x300000, s_data, SECTOR, false);
        if (apps[i].taken) {
            CHECK(answered("200") && memcmp(fake_flash + 0x300000, s_data, SECTOR) == 0);
        } else {
            CHECK(answered(STATUS_UNSAFE) && strstr(said(), "This device's bootloader puts its app elsewhere than "
                                                            "0x11000 to 0x286000") != NULL);
            CHECK(clear(0x300000, SECTOR));
        }
    }
}

static void test_a_table_across_two_sectors_has_nothing_written(void)
{
    s61();
    memset(fake_flash + 0xD000, 0xFF, 0x2000);
    uint8_t entry[FAL_ENTRY];
    fal_entry(entry, "download", "beken_onchip", DOWNLOAD_AT, DOWNLOAD_END - DOWNLOAD_AT);
    put_logical(0xE000 / STRIPED * STRIPE - 20, entry, FAL_ENTRY); /* its first bytes in 0xD000, the rest in 0xE000 */
    pattern();
    write_at(0x300000, s_data, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE) && clear(0x300000, SECTOR));
}

static void test_the_slots_header_goes_in_after_the_rest_of_its_sector(void)
{
    s61();
    pattern();
    write_at(DOWNLOAD_AT, s_data, SECTOR, false);
    CHECK(answered("200") && memcmp(fake_flash + DOWNLOAD_AT, s_data, SECTOR) == 0);
    CHECK(fake.write_count == 2);
    CHECK(fake.writes[0].at == DOWNLOAD_AT + RBL_HEADER && fake.writes[0].length == SECTOR - RBL_HEADER);
    CHECK(fake.writes[1].at == DOWNLOAD_AT && fake.writes[1].length == RBL_HEADER);
    /* Nothing the device starts on: no erase said. */
    CHECK(!fake_logged("erased 0x"));
}

/* A restart leaves the run's record as it is: the computer wrote it
 * complete first, the run's history, which a later run's helper finds in
 * the slot's end that Sonoff's updater keeps. */
static void test_a_restart_needs_a_whole_rbl_and_leaves_the_record(void)
{
    s61();
    core_start();
    memset(fake_flash + RECORD_AT, 0x5A, RUN_RECORD_SIZE);
    get(restart_handler, NULL);
    CHECK(answered(STATUS_UNSAFE) && fake_flash[RECORD_AT] == 0x5A);
    get(status_handler, NULL);
    CHECK(strstr(said(), "fallback: none - nothing but this helper would start\n") != NULL);
    rbl_in_slot();
    plat_wrote();
    get(status_handler, NULL);
    CHECK(strstr(said(), "fallback:") == NULL);
    get(restart_handler, NULL);
    CHECK(answered("200") && strcmp(said(), "Restarting into download at 0x00286000.\n") == 0);
    CHECK(fake_flash[RECORD_AT] == 0x5A && fake_flash[RECORD_AT + RUN_RECORD_SIZE - 1] == 0x5A);
    CHECK(!fake_logged("run record") && !fake_logged("erased"));
    CHECK(!fake_logged("Wi-Fi details cleared"));
    CHECK(memcmp(fake_flash + DOWNLOAD_AT, s_rbl, RBL_HEADER) == 0);
}

/* again=1 with nothing whole in the slot: this helper starts again, as after
 * a power cut, the record as it was. */
static void test_a_restart_asked_again_needs_no_rbl_and_leaves_the_record(void)
{
    s61();
    core_start();
    fake.task_count = 0;
    memset(fake_flash + RECORD_AT, 0x5A, RUN_RECORD_SIZE);
    get(restart_handler, "again=1");
    CHECK(answered("200") && strcmp(said(), "Restarting, as switching the device off and on would.\n") == 0);
    CHECK(fake.task_count == 1 && fake_flash[RECORD_AT] == 0x5A &&
          fake_flash[RECORD_AT + RUN_RECORD_SIZE - 1] == 0x5A && !fake_logged("erased"));
}

static void test_an_rbl_not_whole_is_no_start(void)
{
    struct { const char *name; uint32_t at; uint8_t flip; } spoilt[] = {
        {"app", DOWNLOAD_AT + RBL_HEADER + 100, 0x01},     /* its body */
        {"app", DOWNLOAD_AT + 40, 0x01},                   /* its header */
        {"app", DOWNLOAD_AT, 0x20},                        /* its magic */
        {"bootloader", 0, 0},                              /* not the app's */
    };
    for (size_t i = 0; i < sizeof(spoilt) / sizeof(spoilt[0]); i++) {
        reset();
        s61();
        const uint32_t length = made_rbl(s_rbl, 2 * SECTOR, spoilt[i].name);
        memcpy(fake_flash + DOWNLOAD_AT, s_rbl, length);
        if (spoilt[i].flip) {
            fake_flash[spoilt[i].at] ^= spoilt[i].flip;
        }
        core_start();
        get(restart_handler, NULL);
        CHECK(answered(STATUS_UNSAFE));
        get(info_handler, NULL);
        CHECK(strstr(said(), "\nfallback slot: none\n") != NULL);
    }
    /* One running into the record is not whole: clearing the record would spoil it. */
    reset();
    s61();
    static uint8_t long_rbl[RBL_HEADER + DOWNLOAD_END - DOWNLOAD_AT];
    const uint32_t length = made_rbl(long_rbl, RECORD_AT - DOWNLOAD_AT - RBL_HEADER + 1, "app");
    memcpy(fake_flash + DOWNLOAD_AT, long_rbl, length);
    core_start();
    get(restart_handler, NULL);
    CHECK(answered(STATUS_UNSAFE));
    reset();
    s61();
    const uint32_t fits = made_rbl(long_rbl, RECORD_AT - DOWNLOAD_AT - RBL_HEADER, "app");
    memcpy(fake_flash + DOWNLOAD_AT, long_rbl, fits);
    core_start();
    get(restart_handler, NULL);
    CHECK(answered("200"));
}

static void test_the_slot_is_looked_at_again_after_a_write(void)
{
    s61();
    core_start();
    const uint32_t length = made_rbl(s_rbl, sizeof(s_rbl) - RBL_HEADER - 100, "app");
    write_at(DOWNLOAD_AT, s_rbl, length, false);
    CHECK(answered("200"));
    get(status_handler, NULL);
    CHECK(strstr(said(), "fallback:") == NULL);
    erase_at(DOWNLOAD_AT, SECTOR);
    CHECK(answered("200"));
    get(status_handler, NULL);
    CHECK(strstr(said(), "fallback: none") != NULL);
}

static void test_the_page_says_what_waits_in_the_slot(void)
{
    s61();
    get(root_handler, NULL);
    CHECK(strstr(said(), "<p>Nothing whole waits in the download slot: this helper starts again after a power "
                         "cycle.</p>") != NULL);
    rbl_in_slot();
    plat_wrote();
    get(root_handler, NULL);
    CHECK(strstr(said(), "<p>The download slot holds a whole update: the bootloader installs it at the next "
                         "start.</p>") != NULL);
}

static void test_there_is_no_wifi_sector(void)
{
    s61();
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    memcpy(fake_flash + RECORD_AT - SECTOR, sector, SECTOR);
    core_start();
    CHECK(fake.started && !fake.started_home && fake.own);
    CHECK(core_clear_wifi_sector() && fake_flash[RECORD_AT - SECTOR] == sector[0]);
}

static const struct test TESTS[] = {
    TEST(test_the_crc_is_zlibs),
    TEST(test_info_says_the_table_its_image_the_record_and_the_slot),
    TEST(test_only_the_download_slot_is_written),
    TEST(test_an_erase_is_only_in_the_slot),
    TEST(test_a_bootloader_installing_from_elsewhere_has_nothing_written),
    TEST(test_a_bootloader_keeping_its_app_elsewhere_has_nothing_written),
    TEST(test_a_table_across_two_sectors_has_nothing_written),
    TEST(test_the_slots_header_goes_in_after_the_rest_of_its_sector),
    TEST(test_a_restart_needs_a_whole_rbl_and_leaves_the_record),
    TEST(test_a_restart_asked_again_needs_no_rbl_and_leaves_the_record),
    TEST(test_an_rbl_not_whole_is_no_start),
    TEST(test_the_slot_is_looked_at_again_after_a_write),
    TEST(test_the_page_says_what_waits_in_the_slot),
    TEST(test_there_is_no_wifi_sector),
};

int main(int argc, char **argv)
{
    return run_tests(TESTS, sizeof(TESTS) / sizeof(TESTS[0]), argc, argv);
}
