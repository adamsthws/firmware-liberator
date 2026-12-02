/*
 * The helper's core, tried on this computer against the made-up device of
 * fake_platform.h, with an Espressif chip's layout (fake_layout.c, and the
 * ESP-IDF layout rules it is built with, layout_espidf.c).  Run by
 * tests/repo/test_helper_core.py, as harness.h says.
 */

#include "helper_core.c"

#include "harness.h"
#include "layout_espidf.h"

/* ---- the request: its query and form ---- */

static void test_a_query_is_read_as_esp_idfs_server_reads_it(void)
{
    char value[12];
    CHECK(query_value("at=0x10&len=4096", "at", value, sizeof(value)) == QUERY_FOUND && strcmp(value, "0x10") == 0);
    CHECK(query_value("at=0x10&len=4096", "len", value, sizeof(value)) == QUERY_FOUND && strcmp(value, "4096") == 0);
    CHECK(query_value("AT=5", "at", value, sizeof(value)) == QUERY_FOUND && strcmp(value, "5") == 0);
    CHECK(query_value("at=1&at=2", "at", value, sizeof(value)) == QUERY_FOUND && strcmp(value, "1") == 0);
    CHECK(query_value("len=1", "at", value, sizeof(value)) == QUERY_NONE);
    CHECK(query_value("", "at", value, sizeof(value)) == QUERY_NONE);
    /* A pair with no "=" ends the search, as it does there. */
    CHECK(query_value("flag&at=1", "at", value, sizeof(value)) == QUERY_NONE);
    CHECK(query_value("at=", "at", value, sizeof(value)) == QUERY_FOUND && value[0] == 0);
    CHECK(query_value("at=123456789012", "at", value, sizeof(value)) == QUERY_CUT &&
          strcmp(value, "12345678901") == 0);
}

static void test_numbers_are_decimal_or_hex(void)
{
    uint32_t value = 0;
    CHECK(query_number("at=0x10", "at", &value) && value == 16);
    CHECK(query_number("at=4096", "at", &value) && value == 4096);
    CHECK(query_number("at=010", "at", &value) && value == 8); /* strtoul's octal, as ever */
    CHECK(!query_number("at=", "at", &value));
    CHECK(!query_number("at=12abc", "at", &value));
    CHECK(!query_number("len=1", "at", &value));
    /* Past 32 bits, all ones: refused later as outside the flash. */
    CHECK(query_number("at=0x100000000", "at", &value) && value == 0xFFFFFFFF);
    CHECK(query_number("at=-1", "at", &value) && value == 0xFFFFFFFF);
}

static void test_a_digest_is_64_hex_digits_lower_cased(void)
{
    char text[65];
    char query[100];
    snprintf(query, sizeof(query), "sha256=%s", "ABCDEF0123456789abcdef0123456789ABCDEF0123456789abcdef0123456789");
    CHECK(query_digest(query, "sha256", text) &&
          strcmp(text, "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789") == 0);
    CHECK(!query_digest("sha256=abc", "sha256", text));
    snprintf(query, sizeof(query), "sha256=%064d", 0);
    query[7] = 'x';
    CHECK(!query_digest(query, "sha256", text));
    snprintf(query, sizeof(query), "sha256=%065d", 0);
    CHECK(!query_digest(query, "sha256", text));
}

static void test_a_form_value_is_decoded(void)
{
    char text[32];
    snprintf(text, sizeof(text), "a+b%%20c");
    CHECK(form_decode(text) && strcmp(text, "a b c") == 0);
    snprintf(text, sizeof(text), "Caf%%C3%%A9");
    CHECK(form_decode(text) && strcmp(text, "Caf\xC3\xA9") == 0);
    snprintf(text, sizeof(text), "%%7e%%7E");
    CHECK(form_decode(text) && strcmp(text, "~~") == 0);
    const char *refused[] = {"a%00b", "%G0", "%4", "100%", "%", "%%41"};
    for (size_t i = 0; i < sizeof(refused) / sizeof(refused[0]); i++) {
        snprintf(text, sizeof(text), "%s", refused[i]);
        CHECK(!form_decode(text));
    }
}

/* ---- reading ---- */

/* The header a read's answer says the flash's size in. */
static const char *flash_size_header(void)
{
    static char header[40];
    snprintf(header, sizeof(header), "X-Flash-Size: %d\n", FAKE_FLASH_SIZE);
    return header;
}

/* A query for `length` bytes `back` bytes before the flash's end (past it,
 * where `back` is negative). */
static const char *near_the_end(long back, uint32_t length)
{
    static char query[48];
    snprintf(query, sizeof(query), "at=0x%lx&len=0x%lx", (long)FAKE_FLASH_SIZE - back, (unsigned long)length);
    return query;
}

static void test_a_range_is_read_as_the_flash_holds_it(void)
{
    CHECK(get(flash_handler, "at=0x8000&len=0x1000") == 0);
    CHECK(answered("200") && s_req.ended);
    CHECK(s_req.answer_length == SECTOR && memcmp(s_req.answer, fake_flash + 0x8000, SECTOR) == 0);
    CHECK(strcmp(s_req.type, "application/octet-stream") == 0);
    CHECK(strstr(s_req.headers, flash_size_header()) != NULL);
    CHECK(strstr(s_req.headers, "Cache-Control: no-store\n") != NULL);
    /* len alone reads from 0. */
    CHECK(get(flash_handler, "len=0x10") == 0 && answered("200") && memcmp(s_req.answer, fake_flash, 16) == 0);
}

static void test_a_range_outside_the_flash_or_badly_formed_is_refused(void)
{
    get(flash_handler, near_the_end(SECTOR, 0x2000));
    CHECK(answered(STATUS_OUTSIDE) && strcmp(said(), "That range is outside the flash.\n") == 0);
    get(flash_handler, near_the_end(-FAKE_FLASH_SIZE, 0x10));
    CHECK(answered(STATUS_OUTSIDE));
    get(flash_sha256_handler, near_the_end(0, 1));
    CHECK(answered(STATUS_OUTSIDE));
    get(flash_handler, "at=0x1000");
    CHECK(answered(STATUS_MALFORMED) && strcmp(said(), "A range is at= and len=, in bytes.\n") == 0);
    get(flash_handler, "at=x&len=1");
    CHECK(answered(STATUS_MALFORMED));
}

static void test_a_range_is_hashed_on_the_device(void)
{
    pattern();
    memcpy(fake_flash + 0x100000, s_data, 0x2000);
    CHECK(get(flash_sha256_handler, "at=0x100000&len=0x2000") == 0 && answered("200"));
    char expected[66];
    snprintf(expected, sizeof(expected), "%s\n", sha_of(fake_flash + 0x100000, 0x2000));
    CHECK(strcmp(said(), expected) == 0);
    CHECK(strstr(s_req.headers, flash_size_header()) != NULL);
    /* No range: the whole chip. */
    get(flash_sha256_handler, NULL);
    snprintf(expected, sizeof(expected), "%s\n", sha_of(fake_flash, FAKE_FLASH_SIZE));
    CHECK(strcmp(said(), expected) == 0);
}

/* ---- writing ---- */

static void test_a_write_is_written_once_and_read_back(void)
{
    const size_t length = pattern();
    CHECK(write_at(0x100000, s_data, length, false) == 0 && answered("200"));
    char expected[160];
    snprintf(expected, sizeof(expected), "written: 2 of 2 sectors\nsha256: %s\n", sha_of(s_data, length));
    CHECK(strcmp(said(), expected) == 0);
    CHECK(memcmp(fake_flash + 0x100000, s_data, length) == 0 && clear(0x100000 + length, 2 * SECTOR - length));
    CHECK(fake.before_writes == 1);
    CHECK(fake_logged("I writing 0x100000+0x1004\n") && fake_logged("I wrote 0x100000+0x1004: 2 of 2 sectors\n"));
    /* The same again rewrites nothing. */
    fake.write_count = 0;
    write_at(0x100000, s_data, length, false);
    CHECK(answered("200") && strstr(said(), "written: 0 of 2 sectors\n") != NULL && fake.write_count == 0);
}

static void test_a_write_names_its_bytes_sha256(void)
{
    const size_t length = pattern();
    char query[200];
    snprintf(query, sizeof(query), "at=0x100000&sha256=%064d&table=%s", 1, table_sha());
    fake_ask(&s_req, write_handler, query, s_data, length);
    CHECK(answered(STATUS_SPOILT) && clear(0x100000, 2 * SECTOR));
    CHECK(strstr(said(), "Nothing was written.") != NULL);
    snprintf(query, sizeof(query), "at=0x100000&sha256=%s&table=%s", "x", table_sha());
    fake_ask(&s_req, write_handler, query, s_data, length);
    CHECK(answered(STATUS_MALFORMED) &&
          strcmp(said(), "A write is at=, sha256= and table=. Nothing was written.\n") == 0);
    /* Upper case is the same digest. */
    char upper[65];
    snprintf(upper, sizeof(upper), "%s", sha_of(s_data, length));
    for (int i = 0; i < 64; i++) {
        upper[i] = (char)toupper((unsigned char)upper[i]);
    }
    snprintf(query, sizeof(query), "at=0x100000&sha256=%s&table=%s", upper, table_sha());
    fake_ask(&s_req, write_handler, query, s_data, length);
    CHECK(answered("200"));
}

static void test_a_write_for_another_table_is_refused(void)
{
    const size_t length = pattern();
    char query[200];
    snprintf(query, sizeof(query), "at=0x100000&sha256=%s&table=%064d", sha_of(s_data, length), 0);
    fake_ask(&s_req, write_handler, query, s_data, length);
    CHECK(answered(STATUS_UNSAFE) && strncmp(said(), "The partition table is ", 23) == 0);
    CHECK(clear(0x100000, 2 * SECTOR) && fake.before_writes == 0);
    /* The table checked is the one the platform says is in use. */
    char at_0x8000[65];
    snprintf(at_0x8000, sizeof(at_0x8000), "%s", table_sha());
    fake.table_at = 0xC000;
    snprintf(query, sizeof(query), "at=0x100000&sha256=%s&table=%s", sha_of(s_data, length), at_0x8000);
    fake_ask(&s_req, write_handler, query, s_data, length);
    CHECK(answered(STATUS_UNSAFE));
    write_at(0x100000, s_data, length, false);
    CHECK(answered("200"));
}

static void test_a_write_over_its_own_image_is_refused(void)
{
    const size_t length = pattern();
    write_at(fake.own_start + SECTOR, s_data, length, false);
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "reaches this helper's own image, 0x210000 to 0x2b0000") != NULL);
    write_at(fake.own_start - SECTOR, s_data, length, false); /* its second sector is the image's first */
    CHECK(answered(STATUS_UNSAFE));
    write_at(fake.own_end - SECTOR, s_data, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE));
    write_at(fake.own_start - SECTOR, s_data, SECTOR, false);
    CHECK(answered("200"));
    write_at(fake.own_end, s_data, SECTOR, false);
    CHECK(answered("200"));
}

static void test_a_write_is_1_to_the_limit_bytes(void)
{
    pattern();
    write_at(0x100000, s_data, 0, false);
    char expected[64];
    snprintf(expected, sizeof(expected), "A write is 1 to %d bytes. Nothing was written.\n", WRITE_LIMIT);
    CHECK(answered(STATUS_MALFORMED) && strcmp(said(), expected) == 0);
    write_at(0x100000, s_data, WRITE_LIMIT + 1, false);
    CHECK(answered(STATUS_MALFORMED));
    write_at(0x100000, s_data, WRITE_LIMIT, false);
    snprintf(expected, sizeof(expected), "written: %d of %d sectors", WRITE_LIMIT / SECTOR, WRITE_LIMIT / SECTOR);
    CHECK(answered("200") && strstr(said(), expected) != NULL);
}

static void test_a_write_is_whole_sectors_inside_the_flash(void)
{
    const size_t length = pattern();
    write_at(0x100800, s_data, length, false);
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "is not whole sectors inside the flash") != NULL);
    write_at(FAKE_FLASH_SIZE - SECTOR, s_data, length, false);
    CHECK(answered(STATUS_UNSAFE));
    write_at(2 * FAKE_FLASH_SIZE, s_data, length, false);
    CHECK(answered(STATUS_UNSAFE));
    write_at(0xFFFFF000, s_data, length, false);
    CHECK(answered(STATUS_UNSAFE));
}

static void test_below_the_table_only_the_bootloader_or_the_table_whole(void)
{
    const size_t length = pattern();
    write_at(0x7000, s_data, length, false);
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "Below 0x9000, the bootloader and the partition table, a write "
                                                     "must be whole.") != NULL);
    write_at(BOOTLOADER_AT, s_data, length, false);
    CHECK(answered(STATUS_UNSAFE));
    write_at(BOOTLOADER_AT + SECTOR, s_data, length, true);
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "Below 0x9000 a write is the bootloader, from ") != NULL);
    /* A bootloader running into the table, and one right up to it. */
    static uint8_t bootloader[TABLE_END];
    memset(bootloader, 0x5A, sizeof(bootloader));
    write_at(BOOTLOADER_AT, bootloader, TABLE_END - BOOTLOADER_AT, true);
    /* Past a smaller platform's write limit, refused by its size first. */
    CHECK(answered(TABLE_END - BOOTLOADER_AT > WRITE_LIMIT ? STATUS_MALFORMED : STATUS_UNSAFE));
    if (TABLE_AT - BOOTLOADER_AT <= WRITE_LIMIT) {
        write_at(BOOTLOADER_AT, bootloader, TABLE_AT - BOOTLOADER_AT, true);
        CHECK(answered("200") && memcmp(fake_flash + BOOTLOADER_AT, bootloader, TABLE_AT - BOOTLOADER_AT) == 0);
    }
    write_at(TABLE_AT, fake_flash + TABLE_AT, SECTOR, false);
    CHECK(answered(STATUS_UNSAFE));
    write_at(TABLE_AT, fake_flash + TABLE_AT, SECTOR, true);
    CHECK(answered("200") && strstr(said(), "written: 0 of 1 sectors") != NULL);
    /* Neither makes the helper the next start: what starts next starts on it. */
    CHECK(fake.before_writes == 0);
}

static void test_the_tables_first_entry_is_written_last(void)
{
    static uint8_t table[SECTOR];
    memset(table, 0xFF, sizeof(table));
    for (int i = 0; i < 0x60; i++) {
        table[i] = (uint8_t)i;
    }
    write_at(TABLE_AT, table, sizeof(table), true);
    CHECK(answered("200") && memcmp(fake_flash + TABLE_AT, table, SECTOR) == 0);
    CHECK(fake.write_count == 2);
    CHECK(fake.writes[0].at == TABLE_AT + TABLE_ENTRY_SIZE && fake.writes[0].length == SECTOR - TABLE_ENTRY_SIZE);
    CHECK(fake.writes[1].at == TABLE_AT && fake.writes[1].length == TABLE_ENTRY_SIZE);
    CHECK(fake_logged("I erased 0x8000\n"));
    /* Above the table, nothing is held back and no erase is said. */
    fake.write_count = 0;
    const size_t length = pattern();
    write_at(0x100000, s_data, length, false);
    CHECK(fake.write_count == 2 && fake.writes[0].at == 0x100000 && fake.writes[0].length == SECTOR);
    CHECK(!fake_logged("erased 0x100000"));
}

static void test_a_whole_write_not_read_back_puts_the_old_bytes_back(void)
{
    const uint32_t at = 0x3FF000;
    memset(fake_flash + at, 0x11, SECTOR); /* the identity there before */
    pattern();
    fake.spoil_at = at + 5;
    fake.spoil_writes = 1;
    write_at(at, s_data, SECTOR, true);
    CHECK(answered(STATUS_FAILED) && strcmp(said(), "0x3ff000 did not read back as written; the old bytes are back.\n")
                                         == 0);
    uint8_t old[SECTOR];
    memset(old, 0x11, sizeof(old));
    CHECK(memcmp(fake_flash + at, old, SECTOR) == 0);
    /* The old bytes spoilt as well. */
    fake.spoil_writes = 2;
    write_at(at, s_data, SECTOR, true);
    CHECK(answered(STATUS_FAILED) && strstr(said(), "; the old bytes could not be put back.") != NULL);
    /* Not whole: it is written again. */
    fake.spoil_at = 0x100000 + 5;
    fake.spoil_writes = 1;
    write_at(0x100000, s_data, SECTOR, false);
    CHECK(answered(STATUS_FAILED) && strcmp(said(), "0x100000 did not read back as written; write it again.\n") == 0);
    write_at(0x100000, s_data, SECTOR, false);
    CHECK(answered("200") && strstr(said(), "written: 1 of 1 sectors") != NULL);
}

static void test_a_write_not_begun_where_the_helper_cannot_be_made_the_next_start(void)
{
    const size_t length = pattern();
    fake.pin_fails = true;
    write_at(0x100000, s_data, length, false);
    CHECK(answered(STATUS_FAILED) &&
          strcmp(said(), "Could not make this helper the next start. Nothing was written.\n") == 0);
    CHECK(clear(0x100000, 2 * SECTOR));
}

static void test_a_body_cut_off_writes_nothing(void)
{
    const size_t length = pattern();
    char query[200], sha[65];
    snprintf(sha, sizeof(sha), "%s", sha_of(s_data, length)); /* before table_sha, which reuses its buffer */
    snprintf(query, sizeof(query), "at=0x100000&sha256=%s&table=%s", sha, table_sha());
    memset(&s_req, 0, sizeof(s_req));
    s_req.query = query;
    s_req.body = s_data;
    s_req.length = length;
    s_req.comes = length / 2;
    write_handler(&s_req);
    CHECK(answered(STATUS_CUT_OFF) && strcmp(said(), "The write was cut off. Nothing was written.\n") == 0);
    CHECK(clear(0x100000, 2 * SECTOR));
    /* Two quiet receive timeouts are waited through; a third in a row ends it. */
    memset(&s_req, 0, sizeof(s_req));
    s_req.query = query, s_req.body = s_data, s_req.length = length, s_req.comes = length;
    s_req.timeouts = UPLOAD_QUIET_TIMEOUTS - 1;
    write_handler(&s_req);
    CHECK(s_req.status[0] == 0 && strstr(said(), "written: 2 of 2") != NULL);
    erase_at(0x100000, 2 * SECTOR);
    memset(&s_req, 0, sizeof(s_req));
    s_req.query = query, s_req.body = s_data, s_req.length = length, s_req.comes = length;
    s_req.timeouts = UPLOAD_QUIET_TIMEOUTS;
    write_handler(&s_req);
    CHECK(answered(STATUS_CUT_OFF) && clear(0x100000, 2 * SECTOR));
}

static void test_the_runs_record_past_its_image_needs_no_pin(void)
{
    pattern();
    const uint32_t record = fake.own_end + 2 * SECTOR;
    write_at(record, s_data, SECTOR, false);
    CHECK(answered("200") && fake.before_writes == 0);
    erase_at(record, SECTOR);
    CHECK(answered("200") && fake.before_writes == 0 && clear(record, SECTOR));
    /* With no region of its own, it is pinned for. */
    fake.tail = false;
    write_at(record, s_data, SECTOR, false);
    CHECK(answered("200") && fake.before_writes == 1);
    /* Past the slot's end is not its own. */
    fake.tail = true;
    fake.slot_end = record + SECTOR;
    write_at(record, s_data, 2 * SECTOR, false);
    CHECK(answered("200") && fake.before_writes == 2);
}

/* ---- erasing ---- */

static void test_an_erase_clears_a_range_and_checks_it(void)
{
    const size_t length = pattern();
    write_at(0x100000, s_data, length, false);
    fake.before_writes = 0;
    erase_at(0x100000, 2 * SECTOR);
    CHECK(answered("200") && strcmp(said(), "erased: 2 of 2 sectors\n") == 0 && clear(0x100000, 2 * SECTOR));
    CHECK(fake.before_writes == 1 && fake.wrote >= 2);
    erase_at(0x100000, 2 * SECTOR);
    CHECK(answered("200") && strcmp(said(), "erased: 0 of 2 sectors\n") == 0);
}

static void test_an_erase_is_refused_below_the_table_and_off_sectors(void)
{
    erase_at(0x7000, SECTOR);
    CHECK(answered(STATUS_UNSAFE) && strcmp(said(), "An erase is whole sectors from 0x9000 on. Nothing was erased.\n")
                                         == 0);
    erase_at(0x100000, 0x800);
    CHECK(answered(STATUS_UNSAFE));
    erase_at(0x100000, 0);
    CHECK(answered(STATUS_UNSAFE));
    erase_at(fake.own_start, SECTOR);
    CHECK(answered(STATUS_UNSAFE));
    get(erase_handler, "at=0x100000&table=0");
    CHECK(answered(STATUS_MALFORMED) && strcmp(said(), "An erase is at=, len= and table=. Nothing was erased.\n") == 0);
    char query[200];
    snprintf(query, sizeof(query), "at=0x100000&len=0x1000&table=%064d", 0);
    get(erase_handler, query);
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "The partition table is") != NULL);
}

static void test_an_erase_that_fails_says_where(void)
{
    memset(fake_flash + 0x100000, 0, 2 * SECTOR);
    fake.erase_fails_at = 0x101000;
    erase_at(0x100000, 2 * SECTOR);
    CHECK(answered(STATUS_FAILED) && strcmp(said(), "0x101000 did not erase; erase it again.\n") == 0);
    fake.pin_fails = true;
    erase_at(0x100000, 2 * SECTOR);
    CHECK(answered(STATUS_FAILED) &&
          strcmp(said(), "Could not make this helper the next start. Nothing was erased.\n") == 0);
}

/* ---- what a platform sets ---- */

/* The core's own SHA-256, against FIPS 180-4's examples, and fed in pieces
 * as the flash is read. */
static void test_the_cores_own_sha256_is_fips_180_4s(void)
{
    const struct {
        const char *text, *digest;
    } known[] = {
        {"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"},
        {"abc", "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"},
        {"abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq",
         "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1"},
    };
    for (size_t i = 0; i < sizeof(known) / sizeof(known[0]); i++) {
        own_sha256_ctx ctx;
        unsigned char digest[32];
        char text[65];
        own_sha256_start(&ctx);
        own_sha256_update(&ctx, known[i].text, strlen(known[i].text));
        own_sha256_finish(&ctx, digest);
        hex(digest, sizeof(digest), text);
        CHECK(strcmp(text, known[i].digest) == 0);
    }
    static uint8_t data[3000];
    for (size_t i = 0; i < sizeof(data); i++) {
        data[i] = (uint8_t)(i * 31);
    }
    unsigned char whole[32], pieces[32];
    core_sha256(data, sizeof(data), whole);
    own_sha256_ctx ctx;
    own_sha256_start(&ctx);
    for (size_t at = 0; at < sizeof(data); at += 700) {
        own_sha256_update(&ctx, data + at, sizeof(data) - at < 700 ? sizeof(data) - at : 700);
    }
    own_sha256_finish(&ctx, pieces);
    CHECK(memcmp(whole, pieces, sizeof(whole)) == 0);
}

/* The page is served only where the platform builds it, and the station's
 * watch runs on the stack the platform gives it. */
static void test_what_the_platform_leaves_out_or_sizes_is_as_it_says(void)
{
    bool page = false;
    for (size_t i = 0; i < core_route_count; i++) {
        page = page || strcmp(core_routes[i].uri, "/") == 0;
    }
    CHECK(page == (HELPER_PAGE != 0));
    core_start();
    CHECK(fake.task_count >= 1 && strcmp(fake.tasks[fake.task_count - 1], "sta_watch") == 0 &&
          fake.task_stacks[fake.task_count - 1] == WATCH_STACK);
    char expected[32];
    snprintf(expected, sizeof(expected), "\nwrite limit: %d\n", WRITE_LIMIT);
    get(info_handler, NULL);
    CHECK(strstr(said(), expected) != NULL);
    write_at(0x100000, s_data, WRITE_LIMIT + 1, false);
    CHECK(answered(STATUS_MALFORMED));
    pattern();
    write_at(0x100000, s_data, WRITE_LIMIT, false);
    CHECK(answered("200") && memcmp(fake_flash + 0x100000, s_data, WRITE_LIMIT) == 0);
}

/* The made-up flash is as large as the build makes it (FAKE_FLASH_SIZE): its
 * last sector read, and none past it. */
static void test_the_flash_is_the_size_it_is_built_with(void)
{
    uint32_t size = 0;
    CHECK(plat_flash_size(&size) && size == FAKE_FLASH_SIZE);
    char query[48];
    snprintf(query, sizeof(query), "at=0x%x&len=0x1000", FAKE_FLASH_SIZE - SECTOR);
    get(flash_sha256_handler, query);
    CHECK(answered("200"));
    snprintf(query, sizeof(query), "at=0x%x&len=0x1000", FAKE_FLASH_SIZE);
    get(flash_sha256_handler, query);
    CHECK(answered(STATUS_OUTSIDE));
}

/* ---- restarting ---- */

static void test_a_restart_into_this_helper_again_is_refused(void)
{
    core_start();
    fake.next = false;
    get(restart_handler, NULL);
    CHECK(answered(STATUS_UNSAFE) && strcmp(said(), "The next start would be this bridge again: not restarting.\n")
                                         == 0);
    fake.next = true;
    fake.task_count = 0;
    get(restart_handler, NULL);
    CHECK(answered("200") && strcmp(said(), "Restarting into ota_0 at 0x00020000.\n") == 0);
    CHECK(fake.task_count == 1 && strcmp(fake.tasks[0], "restart") == 0);
    CHECK(fake_logged("I Restarting into ota_0 at 0x00020000.\n\n"));
}

/* again=1: as switching the device off and on would, this helper starting
 * again, its Wi-Fi sector kept as a power cut keeps it, so it rejoins the
 * network with it; into another firmware, the sector cleared first, as on
 * any restart away from the helper. */
static void test_a_restart_asked_again_goes_ahead_into_this_helper(void)
{
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    memcpy(fake_flash + fake.own_end, sector, SECTOR);
    core_start();
    fake.next = false;
    fake.task_count = 0;
    get(restart_handler, "again=0");
    CHECK(answered(STATUS_UNSAFE) && fake.task_count == 0);
    get(restart_handler, "again=1");
#if !HELPER_RESTART_AGAIN
    /* Left out of the build: refused as plain POST /restart is, nothing cleared. */
    CHECK(answered(STATUS_UNSAFE) && fake.task_count == 0 && !clear(fake.own_end, SECTOR));
    return;
#endif
    CHECK(answered("200") && strcmp(said(), "Restarting, as switching the device off and on would.\n") == 0);
    CHECK(fake.task_count == 1 && strcmp(fake.tasks[0], "restart") == 0 && fake.task_stacks[0] == RESTART_STACK);
    CHECK(memcmp(fake_flash + fake.own_end, sector, SECTOR) == 0 && !fake_logged("Wi-Fi details cleared"));
    /* Its sector failing to erase is no matter where it is kept. */
    fake.task_count = 0;
    fake.erase_fails_at = fake.own_end;
    get(restart_handler, "again=1");
    CHECK(answered("200") && fake.task_count == 1 && memcmp(fake_flash + fake.own_end, sector, SECTOR) == 0);
    /* Into another firmware, as a power cut would start it: cleared first. */
    fake.erase_fails_at = 0;
    fake.next = true;
    fake.task_count = 0;
    get(restart_handler, "again=1");
    CHECK(answered("200") && fake.task_count == 1);
    CHECK(clear(fake.own_end, SECTOR) && fake_logged("I Wi-Fi details cleared at 0x2b0000\n"));
    fake.task_count = 0;
    fake.erase_fails_at = fake.own_end;
    memcpy(fake_flash + fake.own_end, sector, SECTOR);
    get(restart_handler, "again=1");
    CHECK(answered(STATUS_FAILED) && strcmp(said(), "The Wi-Fi details did not clear: not restarting.\n") == 0);
    CHECK(fake.task_count == 0);
}

/* into=, a link of this helper's own: the one it runs from on these
 * platforms, which it starts where nothing else would; its Wi-Fi sector kept,
 * as the restart is not away from the helper. */
static void test_a_restart_into_its_own_link_keeps_the_wifi_sector(void)
{
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    memcpy(fake_flash + fake.own_end, sector, SECTOR);
    core_start();
    fake.next = false;
    fake.task_count = 0;
    get(restart_handler, "into=0x210000");
#if !HELPER_RESTART_AGAIN
    /* Left out of the build: refused as plain POST /restart is, nothing cleared. */
    CHECK(answered(STATUS_UNSAFE) && fake.task_count == 0 && !clear(fake.own_end, SECTOR));
    return;
#endif
    CHECK(answered("200") && strcmp(said(), "Restarting into this helper at 0x00210000.\n") == 0);
    CHECK(fake.task_count == 1 && strcmp(fake.tasks[0], "restart") == 0);
    CHECK(memcmp(fake_flash + fake.own_end, sector, SECTOR) == 0 && !fake_logged("Wi-Fi details cleared"));
    /* Its sector failing to erase is no matter, as with again=1. */
    fake.task_count = 0;
    fake.erase_fails_at = fake.own_end;
    get(restart_handler, "into=2162688");
    CHECK(answered("200") && fake.task_count == 1);
}

/* Refused, nothing cleared or begun: an address that is no link of its own,
 * one that is not a number, where another firmware starts next, and on a
 * table other than the one it started on. */
static void test_a_restart_into_anything_else_is_refused(void)
{
#if !HELPER_RESTART_AGAIN
    return; /* left out of the build (test_a_restart_into_its_own_link_keeps_the_wifi_sector) */
#endif
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    memcpy(fake_flash + fake.own_end, sector, SECTOR);
    core_start();
    fake.next = false;
    fake.task_count = 0;
    get(restart_handler, "into=0x20000");
    CHECK(answered(STATUS_UNSAFE) &&
          strcmp(said(), "This helper starts only at 0x00210000, where it runs: not restarting.\n") == 0);
    get(restart_handler, "into=ota_0");
    CHECK(answered(STATUS_MALFORMED));
    get(restart_handler, "into=");
    CHECK(answered(STATUS_MALFORMED));
    fake.next = true;
    get(restart_handler, "into=0x210000");
    CHECK(answered(STATUS_UNSAFE) &&
          strcmp(said(), "The next start is ota_0 at 0x00020000, not this helper: not restarting.\n") == 0);
    fake.next = false;
    fake_flash[fake.table_at + 0x40] ^= 0xFF;
    get(restart_handler, "into=0x210000");
    CHECK(answered(STATUS_UNSAFE) && strstr(said(), "The partition table is another than this helper started on") == said());
    CHECK(fake.task_count == 0 && memcmp(fake_flash + fake.own_end, sector, SECTOR) == 0);
}

static void test_a_restart_on_a_new_table_goes_ahead(void)
{
    core_start();
    fake.next = false;
    fake_flash[fake.table_at + 0x40] ^= 0xFF;
    get(restart_handler, NULL);
    CHECK(answered("200") && strcmp(said(), "Restarting on the new partition table.\n") == 0);
}

static void test_a_restart_clears_the_wifi_sector_first(void)
{
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    memcpy(fake_flash + fake.own_end, sector, SECTOR);
    core_start();
    fake.erase_fails_at = fake.own_end;
    get(restart_handler, NULL);
    CHECK(answered(STATUS_FAILED) && strcmp(said(), "The Wi-Fi details did not clear: not restarting.\n") == 0);
    CHECK(fake_logged("W Wi-Fi details at 0x2b0000 did not clear\n"));
    fake.erase_fails_at = 0;
    fake.tasks_fail = true;
    get(restart_handler, NULL);
    CHECK(answered(STATUS_UNAVAILABLE) && strcmp(said(), "Could not begin the restart: not restarting.\n") == 0);
    CHECK(clear(fake.own_end, SECTOR) && fake_logged("I Wi-Fi details cleared at 0x2b0000\n"));
}

/* ---- the Wi-Fi sector ---- */

static void test_the_wifi_sector_a_move_sends_is_joined(void)
{
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    memcpy(fake_flash + fake.own_end, sector, SECTOR);
    core_start();
    const wifi_details_t home = details("Home-2G", "a made-up password");
    CHECK(fake.started && fake.started_home && memcmp(&fake.home, &home, sizeof(home)) == 0);
    CHECK(fake_logged("I joining the home network; own network only if that fails\n"));
    CHECK(fake.task_count == 1 && strcmp(fake.tasks[0], "sta_watch") == 0);
    /* The copy read is cleared, and the password never logged. */
    for (size_t i = 0; i < sizeof(s_read); i++) {
        CHECK(s_read[i] == 0);
        if (s_read[i] != 0) {
            break;
        }
    }
    CHECK(!fake_logged("a made-up password"));
}

static void test_a_wifi_sector_fills_its_fields(void)
{
    const char *names[] = {"wifi-open.bin", "wifi-full.bin"};
    const wifi_details_t expected[] = {
        details("Cafe", ""),
        details("abcdefghijklmnopqrstuvwxyz012345",
                "0123456789012345678901234567890123456789012345678901234567890123"),
    };
    for (size_t i = 0; i < 2; i++) {
        reset();
        uint8_t sector[SECTOR];
        CHECK(load_sector(names[i], sector));
        memcpy(fake_flash + fake.own_end, sector, SECTOR);
        core_start();
        CHECK(fake.started_home && memcmp(&fake.home, &expected[i], sizeof(expected[i])) == 0);
    }
}

static void test_a_wifi_sector_that_does_not_check_is_none(void)
{
    uint8_t sector[SECTOR];
    CHECK(load_sector("wifi-home.bin", sector));
    sector[WIFI_SSID_AT] ^= 1;
    memcpy(fake_flash + fake.own_end, sector, SECTOR);
    fake.has_stock = true;
    fake.stock = details("Stock-net", "the stock password");
    core_start();
    CHECK(fake.started_home && memcmp(&fake.home, &fake.stock, sizeof(fake.stock)) == 0);
    /* Neither: its own network, named for the device's MAC. */
    reset();
    core_start();
    CHECK(fake.started && !fake.started_home && fake.own);
    CHECK(fake_logged("I AP ready: autoflash-recovery-CDEF\n"));
}

/* ---- what it says ---- */

static void test_status_says_its_networks_and_the_details_given(void)
{
    fake.has_stock = true;
    fake.stock = details("Home-2G", "a made-up password");
    core_start();
    fake.ip = fake.address;
    get(status_handler, NULL);
    CHECK(answered("200") &&
          strcmp(said(), "bridge " BRIDGE_VERSION "\nhome network: joined 192.168.99.50 (wpa2)\n") == 0);
    CHECK(strcmp(s_req.type, "text/plain") == 0 && strstr(s_req.headers, "Cache-Control: no-store\n") != NULL);
    /* What the network asks, where the platform can tell, as the computer
     * reads it: else nothing after the address. */
    const struct { wifi_security_t security; const char *said; } securities[] = {
        {SECURITY_OPEN, " (open)\n"}, {SECURITY_WEP, " (wep)\n"}, {SECURITY_WPA, " (wpa)\n"},
        {SECURITY_WPA2_WPA3, " (wpa2/wpa3)\n"}, {SECURITY_WPA2_PMF, " (wpa2-pmf)\n"}, {SECURITY_WPA3, " (wpa3-only)\n"},
        {SECURITY_UNKNOWN, ".50\n"},
    };
    for (size_t i = 0; i < sizeof(securities) / sizeof(securities[0]); i++) {
        fake.security = securities[i].security;
        s_home_scanned = false; /* joined again */
        get(status_handler, NULL);
        CHECK(strstr(said(), securities[i].said) != NULL);
    }
    fake.ip = 0;
    fake.trying = true;
    get(status_handler, NULL);
    CHECK(strcmp(said(), "bridge " BRIDGE_VERSION "\nhome network: joining\n") == 0);
    fake.trying = false;
    fake.fallback = false;
    s_given = GIVEN_REFUSED;
    get(status_handler, NULL);
    CHECK(strcmp(said(), "bridge " BRIDGE_VERSION "\nhome network: not joined\n"
                         "wifi given: not joined: refused, the password may be wrong\n"
                         "fallback: none - nothing but this helper would start\n") == 0);
    /* What the network given asks, found by the try's scan, joined or not. */
    s_given_security = SECURITY_WPA3;
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nwifi given: not joined: refused, the password may be wrong (wpa3-only)\n") != NULL);
    s_given = GIVEN_WPA3_ONLY;
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nwifi given: not joined: it offers WPA3 alone, which this helper cannot join (wpa3-only)\n")
          != NULL);
    s_given = GIVEN_PMF_REQUIRED;
    s_given_security = SECURITY_WPA2_PMF;
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nwifi given: not joined: it requires protected management frames, which this helper "
                         "cannot join (wpa2-pmf)\n") != NULL);
    /* Not while they are being tried. */
    s_given = GIVEN_TRYING;
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nwifi given: trying\n") != NULL);
}

static void test_info_puts_the_cores_lines_between_the_platforms(void)
{
    fake.now_us = 75500000;
    get(info_handler, NULL);
    char expected[512];
    snprintf(expected, sizeof(expected),
             "bridge " BRIDGE_VERSION "\nchip: fake\nflash size: %d\npartition table: 0x8000\n"
             "partition table sha256: %s\nown image: 0x210000 to 0x2b0000\n"
             "write limit: %d\nrun record: 0x2b2000\nboot id: %s\nuptime: 75\n"
             "running slot: ota_1 at 0x210000, 0x1f0000 bytes\n",
             FAKE_FLASH_SIZE, table_sha(), WRITE_LIMIT, boot_id());
    CHECK(answered("200") && strcmp(said(), expected) == 0);
    /* No room past the image for the record: none. */
    fake.slot_end = fake.own_end + 2 * SECTOR + RUN_RECORD_SIZE - SECTOR;
    get(info_handler, NULL);
    snprintf(expected, sizeof(expected), "\nwrite limit: %d\nrun record: none\n", WRITE_LIMIT);
    CHECK(strstr(said(), expected) != NULL);
}

/* /info's boot id: 16 hex digits made at the first /info of a start and the
 * same at every one after, the uptime going on; another start, another. */
static void test_info_says_which_start_this_is(void)
{
    s_boot_id[0] = 0; /* a start, its id not made yet */
    fake.now_us = 3000000;
    get(info_handler, NULL);
    char line[40];
    const char *at = strstr(said(), "\nboot id: ");
    CHECK(at != NULL && strlen(at) > 27 && at[26] == '\n');
    snprintf(line, sizeof(line), "%.27s", at);
    CHECK(strspn(line + 10, "0123456789abcdef") == 16);
    CHECK(strstr(said(), "\nuptime: 3\n") != NULL);
    fake.now_us = 3600000000LL;
    get(info_handler, NULL);
    CHECK(strstr(said(), line) != NULL && strstr(said(), "\nuptime: 3600\n") != NULL);
    s_boot_id[0] = 0; /* started again */
    get(info_handler, NULL);
    CHECK(strstr(said(), "\nboot id: ") != NULL && strstr(said(), line) == NULL);
}

static void test_the_page_is_whole_with_no_details_given(void)
{
#if !HELPER_PAGE
    return; /* left out of the build: no route to it (test_what_the_platform_leaves_out_or_sizes_is_as_it_says) */
#else
    get(root_handler, NULL);
    CHECK(answered("200") && s_req.ended && strstr(said(), "<button>Join it</button></form><p><p>form</p>") != NULL);
#endif
}

static void test_the_page_says_what_starts_and_what_came_of_the_details(void)
{
#if !HELPER_PAGE
    return;
#else
    s_given = GIVEN_JOINED;
    get(root_handler, NULL);
    CHECK(answered("200") && s_req.ended && strcmp(s_req.type, "text/html") == 0);
    const char *page = said();
    CHECK(strncmp(page, INDEX_HEAD, strlen(INDEX_HEAD)) == 0 && strstr(page, "<meta charset=utf-8>") != NULL);
    CHECK(strstr(page, "<p>fallback</p>" "<h2>Your Wi-Fi</h2>") != NULL);
    CHECK(strstr(page, "<button>Join it</button></form><p>The last details given: joined.<p>form</p>") != NULL);
    /* Details that did not join, and what the network asks, in words. */
    s_given = GIVEN_WPA3_ONLY;
    s_given_security = SECURITY_WPA3;
    get(root_handler, NULL);
    CHECK(strstr(said(), "<p>The last details given: not joined: it offers WPA3 alone, which this helper cannot "
                         "join; the network asks for WPA3 alone.<p>form</p>") != NULL);
    s_given = GIVEN_REFUSED;
    s_given_security = SECURITY_WPA2_WPA3;
    get(root_handler, NULL);
    CHECK(strstr(said(), "<p>The last details given: not joined: refused, the password may be wrong; the network "
                         "asks for WPA2 or WPA3.<p>") != NULL);
    s_given = GIVEN_PMF_REQUIRED;
    s_given_security = SECURITY_WPA2_PMF;
    get(root_handler, NULL);
    CHECK(strstr(said(), "<p>The last details given: not joined: it requires protected management frames, which "
                         "this helper cannot join; the network asks for WPA2 with protected management frames "
                         "required.<p>") != NULL);
#endif
}

/* ---- POST /wifi ---- */

static int give(const char *body)
{
    return fake_ask(&s_req, wifi_handler, NULL, body, strlen(body));
}

static void test_wifi_details_given_are_taken_to_be_tried(void)
{
    give("ssid=Home-2G&password=a+made-up+password");
    CHECK(answered(STATUS_TRYING) && strncmp(said(), "Trying them for 20 s;", 21) == 0);
    const wifi_details_t home = details("Home-2G", "a made-up password");
    CHECK(s_try_given && s_given == GIVEN_TRYING && memcmp(&s_given_config, &home, sizeof(home)) == 0);
    give("ssid=Other&password=");
    CHECK(answered(STATUS_UNAVAILABLE) &&
          strcmp(said(), "Details given earlier are being tried. Nothing was tried.\n") == 0);
    CHECK(!fake_logged("made-up"));
}

static void test_wifi_details_no_network_can_have_are_refused(void)
{
    const char *refused[] = {
        "", "password=12345678", "ssid=&password=", "ssid=abcdefghijklmnopqrstuvwxyz0123456&password=",
        "ssid=Home&password=1234567", "ssid=Home&password=%00abcdefgh", "ssid=Ho%G0me", "ssid=Home%",
    };
    for (size_t i = 0; i < sizeof(refused) / sizeof(refused[0]); i++) {
        reset();
        give(refused[i]);
        CHECK(answered(STATUS_MALFORMED) && !s_try_given);
    }
    /* Longer than a form can send. */
    char long_body[400];
    memset(long_body, 'a', sizeof(long_body) - 1);
    long_body[sizeof(long_body) - 1] = 0;
    memcpy(long_body, "ssid=", 5);
    give(long_body);
    CHECK(answered(STATUS_MALFORMED) &&
          strcmp(said(), "Wi-Fi details are ssid= and password=, form-encoded.\n") == 0);
    /* A password longer than its field once decoded, cut short as read. */
    char body[GIVEN_BODY_MOST + 1] = "ssid=a&password=";
    memset(body + strlen(body), 'p', GIVEN_BODY_MOST - strlen(body));
    body[GIVEN_BODY_MOST] = 0;
    give(body);
    CHECK(answered(STATUS_MALFORMED));
}

static void test_wifi_details_are_utf8_and_an_open_network_has_no_password(void)
{
    give("ssid=Caf%C3%A9+Wi-Fi");
    const wifi_details_t open = details("Caf\xC3\xA9 Wi-Fi", "");
    CHECK(answered(STATUS_TRYING) && memcmp(&s_given_config, &open, sizeof(open)) == 0);
    reset();
    give("SSID=Home&Password=12345678");
    CHECK(answered(STATUS_TRYING)); /* the names whatever their case, as ESP-IDF's server took them */
}

static void test_wifi_details_cut_off_are_not_tried(void)
{
    const char *body = "ssid=Home-2G&password=a+made-up+password";
    memset(&s_req, 0, sizeof(s_req));
    s_req.body = (const uint8_t *)body;
    s_req.length = strlen(body);
    s_req.comes = 10;
    wifi_handler(&s_req);
    CHECK(answered(STATUS_CUT_OFF) && !s_try_given);
}

/* ---- the station watched ---- */

/* Where this helper cannot join every kind of network, what each start of the
 * station to join of itself adds (cannot_join): one scan, answered from the
 * survey made as the station was set to join (fake.surveys_first), its try
 * going on. */
#define CHECKED (JOINS_EVERY_KIND ? 0 : 1)

static void router_off_at_10_s_back_at_100(void)
{
    fake.router_up = !(fake.now_us >= 10000000 && fake.now_us < 100000000);
}

static void test_the_home_network_lost_raises_its_own_then_is_tried_again(void)
{
    fake.has_stock = true;
    fake.stock = details("Home-2G", "a made-up password");
    core_start();
    fake_run_watch(9000000, NULL);
    CHECK(fake.ip == fake.address && fake.owns == 0);
    fake_run_watch(240000000, router_off_at_10_s_back_at_100);
    CHECK(fake_logged("W no address on the home network; raising the bridge's own\n"));
    CHECK(fake_logged("I nobody on the bridge's own network; trying the home network again\n"));
    CHECK(fake_logged("I back on the home network; the bridge's own is down\n"));
    CHECK(fake.owns == 1 && fake.homes == 1 && fake.ip == fake.address);
    CHECK(fake.surveys == 2 * CHECKED); /* at start-up and on the retry, one each */
}

/* Joining at start-up, the network is surveyed once, where the platform
 * surveys at all: the core's scan answered from that survey, the station's try
 * neither stopped nor begun again. */
static void test_the_home_network_at_start_up_is_surveyed_once(void)
{
    fake.has_stock = true;
    fake.stock = details("Home-2G", "a made-up password");
    core_start();
    fake_run_watch(9000000, NULL);
    CHECK(fake.ip == fake.address && fake.owns == 0 && fake.homes == 0);
    CHECK(fake.scans == CHECKED && fake.surveys == CHECKED);
}

static void test_the_home_network_is_not_tried_while_someone_is_on_its_own(void)
{
    fake.has_stock = true;
    fake.stock = details("Home-2G", "a made-up password");
    fake.router_up = false;
    core_start();
    fake.own_joined = 1;
    fake_run_watch(600000000, NULL);
    CHECK(fake.owns == 1 && fake.homes == 0);
}

static void give_at_5_s(void)
{
    if (!s_given_yet && fake.now_us >= 5000000) {
        s_given_yet = true;
        static struct hp_req req;
        fake_ask(&req, wifi_handler, NULL, s_give, strlen(s_give));
    }
}

static void test_details_given_that_do_not_join_say_why(void)
{
    const struct { const char *body, *said; } tries[] = {
        {"ssid=Nowhere&password=", "wifi given: not joined: no network of that name\n"},
        {"ssid=Home-2G&password=not+the+password",
         "wifi given: not joined: refused, the password may be wrong (wpa2)\n"},
    };
    for (size_t i = 0; i < 2; i++) {
        reset();
        core_start();
        s_give = tries[i].body;
        fake_run_watch(40000000, give_at_5_s);
        get(status_handler, NULL);
        CHECK(strstr(said(), tries[i].said) != NULL);
        CHECK(fake.scans == 1 + CHECKED); /* what the network asks found by a scan, the try stopped */
        CHECK(fake.owns == 1 && fake.own); /* its own network again */
        CHECK(fake_logged("I trying the Wi-Fi details given\n"));
        CHECK(fake_logged("; the bridge's own again\n") && !fake_logged("password"));
    }
}

/* On the home network, details given that do not join go straight back to it:
 * the bridge's own network not raised and dropped at once on the way. */
static void test_details_given_that_do_not_join_on_the_home_network_go_back_to_it(void)
{
    fake.has_stock = true;
    fake.stock = details("Home-2G", "a made-up password");
    core_start();
    s_give = "ssid=Nowhere&password=";
    fake_run_watch(40000000, give_at_5_s);
    get(status_handler, NULL);
    CHECK(strstr(said(), "wifi given: not joined: no network of that name\n") != NULL);
    CHECK(fake.owns == 0 && fake.homes == 2 && fake.ip == fake.address);
    CHECK(fake_logged("; the home network again\n") && !fake_logged("AP ready"));
}

static void heard_at_30_s(void)
{
    give_at_5_s();
    if (!s_heard_yet && fake.now_us >= 30000000) {
        s_heard_yet = true;
        core_connection_opened();
    }
}

static void test_details_given_that_join_are_kept_once_heard_there(void)
{
    core_start();
    s_give = "ssid=Home-2G&password=a+made-up+password";
    fake_run_watch(300000000, heard_at_30_s);
    get(status_handler, NULL);
    CHECK(strcmp(said(), "bridge " BRIDGE_VERSION "\nhome network: joined 192.168.99.50 (wpa2)\n"
                         "wifi given: joined (wpa2)\n") == 0);
    /* What it asks scanned for once, as it joined: /status keeps it. */
    CHECK(s_have_home && fake.owns == 0 && fake.scans == 1 + CHECKED && fake.surveys == CHECKED &&
          fake.homes == 1 && fake_logged("I joined with the Wi-Fi details given\n"));
}

/* A network that offers WPA3 alone: said for what it is, joined or not; and
 * where this helper's own Wi-Fi cannot join one (HELPER_JOINS_WPA3 0), that
 * is the reason a try did not join, whatever the station said. */
static void test_details_given_say_what_the_network_asks(void)
{
    fake.security = SECURITY_WPA3;
    core_start();
    s_give = "ssid=Home-2G&password=not+the+password";
    fake_run_watch(40000000, give_at_5_s);
    get(status_handler, NULL);
#if HELPER_JOINS_WPA3
    CHECK(strstr(said(), "\nwifi given: not joined: refused, the password may be wrong (wpa3-only)\n") != NULL);
#else
    CHECK(strstr(said(), "\nwifi given: not joined: it offers WPA3 alone, which this helper cannot join "
                         "(wpa3-only)\n") != NULL);
#endif
    /* Joined, with WPA3 alone, where this helper joins it. */
    reset();
    fake.security = SECURITY_WPA3;
    core_start();
    s_give = "ssid=Home-2G&password=a+made-up+password";
    fake_run_watch(300000000, heard_at_30_s);
    get(status_handler, NULL);
#if HELPER_JOINS_WPA3
    CHECK(strstr(said(), "\nhome network: joined 192.168.99.50 (wpa3-only)\nwifi given: joined (wpa3-only)\n") != NULL);
#else
    CHECK(strstr(said(), "\nhome network: not joined\nwifi given: not joined: it offers WPA3 alone, which this "
                         "helper cannot join (wpa3-only)\n") != NULL);
#endif
    /* Mixed: never the reason. */
    reset();
    fake.security = SECURITY_WPA2_WPA3;
    core_start();
    s_give = "ssid=Home-2G&password=not+the+password";
    fake_run_watch(40000000, give_at_5_s);
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nwifi given: not joined: refused, the password may be wrong (wpa2/wpa3)\n") != NULL);
}

static void test_details_given_that_join_unheard_are_taken_back(void)
{
    core_start();
    s_give = "ssid=Home-2G&password=a+made-up+password";
    fake_run_watch(120000000, give_at_5_s);
    get(status_handler, NULL);
    CHECK(strstr(said(), "wifi given: not joined: it joined, but nothing reached it there, as on a guest network "
                         "(wpa2)\n") != NULL);
    CHECK(!s_have_home && fake.owns == 1 && fake.own);
    CHECK(fake_logged("W nothing reached the bridge with the Wi-Fi details given; the bridge's own again\n"));
}

/* A network in transition mode - one access point offering WPA2 or WPA3, or
 * one WPA2 and another WPA3 alone, of the one name - is WPA2 or WPA3, never
 * WPA3 alone: the firmware the run goes to joins it with WPA2.  What every
 * access point asks, the least of them, never what the link negotiated. */
static void test_a_network_in_transition_mode_is_never_wpa3_alone(void)
{
    const wifi_security_t one_mixed[] = {SECURITY_WPA2_WPA3}, wpa2_and_wpa3[] = {SECURITY_WPA3, SECURITY_WPA2};
    const wifi_security_t wpa3_alone[] = {SECURITY_WPA3, SECURITY_UNKNOWN, SECURITY_WPA3};
    const wifi_security_t open_and_wpa3[] = {SECURITY_WPA3, SECURITY_OPEN}, none[] = {SECURITY_UNKNOWN};
    CHECK(least_security(one_mixed, 1) == SECURITY_WPA2_WPA3);
    CHECK(least_security(wpa2_and_wpa3, 2) == SECURITY_WPA2_WPA3);
    CHECK(least_security(wpa3_alone, 3) == SECURITY_WPA3);
    CHECK(least_security(open_and_wpa3, 2) == SECURITY_OPEN);
    CHECK(least_security(none, 1) == SECURITY_UNKNOWN && least_security(none, 0) == SECURITY_UNKNOWN);
    /* Protected management frames required ask more than transition mode,
     * less than WPA3 alone, and make no transition mode beside WPA2: by
     * security_rank, never the kinds' values. */
    const wifi_security_t wpa2_and_pmf[] = {SECURITY_WPA2_PMF, SECURITY_WPA2};
    const wifi_security_t pmf_and_wpa3[] = {SECURITY_WPA3, SECURITY_WPA2_PMF};
    const wifi_security_t mixed_and_pmf[] = {SECURITY_WPA2_PMF, SECURITY_WPA2_WPA3};
    const wifi_security_t wpa2_pmf_and_wpa3[] = {SECURITY_WPA2_PMF, SECURITY_WPA3, SECURITY_WPA2};
    const wifi_security_t unknown_and_pmf[] = {SECURITY_UNKNOWN, SECURITY_WPA2_PMF};
    CHECK(least_security(wpa2_and_pmf, 2) == SECURITY_WPA2);
    CHECK(least_security(pmf_and_wpa3, 2) == SECURITY_WPA2_PMF);
    CHECK(least_security(mixed_and_pmf, 2) == SECURITY_WPA2_WPA3);
    CHECK(least_security(wpa2_pmf_and_wpa3, 3) == SECURITY_WPA2_WPA3);
    CHECK(least_security(unknown_and_pmf, 2) == SECURITY_WPA2_PMF);
    const wifi_security_t beyond[] = {(wifi_security_t)(SECURITY_WPA2_PMF + 1), SECURITY_WPA2};
    CHECK(least_security(beyond, 2) == SECURITY_WPA2); /* a value no kind has: not known */
    CHECK(core_security_text(beyond[0]) == NULL && core_security_text(SECURITY_UNKNOWN) == NULL);
    CHECK(core_security_text((wifi_security_t)-1) == NULL);
    /* Joined, by a scan for the home network's name, the link kept up. */
    fake.has_stock = true;
    fake.stock = details("Home-2G", "a made-up password");
    fake.security = SECURITY_WPA3;
    fake.others[0] = SECURITY_WPA2;
    fake.other_count = 1;
    core_start();
    fake.ip = fake.address;
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nhome network: joined 192.168.99.50 (wpa2/wpa3)\n") != NULL);
    CHECK(fake.scans == 1 && fake.ip == fake.address);
    get(status_handler, NULL);
    CHECK(fake.scans == 1); /* kept for this join */
    /* Every access point WPA3 alone: so said, once joined again. */
    fake.others[0] = SECURITY_WPA3;
    join_home(&s_sta_config);
    fake.ip = fake.address;
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nhome network: joined 192.168.99.50 (wpa3-only)\n") != NULL && fake.scans == 2);
    /* Details given that do not join, scanned for alike. */
    reset();
    fake.security = SECURITY_WPA2_WPA3;
    core_start();
    s_give = "ssid=Home-2G&password=not+the+password";
    fake_run_watch(40000000, give_at_5_s);
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nwifi given: not joined: refused, the password may be wrong (wpa2/wpa3)\n") != NULL);
}

/* An RSN element's body, into `out`: version `version`, CCMP for the group and
 * pairwise, then `count` key managements (each 00-0F-AC's suite of that type,
 * or 00-50-F2's where above 0xff), then the capabilities `caps` where it is
 * not negative.  Its length. */
static size_t rsn_body(uint8_t *out, int version, int caps, int count, ...)
{
    static const uint8_t ccmp[] = {0x00, 0x0f, 0xac, 4};
    size_t n = 0;
    out[n++] = (uint8_t)version;
    out[n++] = 0;
    memcpy(out + n, ccmp, 4);
    n += 4;
    out[n++] = 1;
    out[n++] = 0;
    memcpy(out + n, ccmp, 4);
    n += 4;
    out[n++] = (uint8_t)count;
    out[n++] = 0;
    va_list akms;
    va_start(akms, count);
    for (int i = 0; i < count; i++) {
        const int type = va_arg(akms, int);
        memcpy(out + n, type > 0xff ? "\x00\x50\xf2" : "\x00\x0f\xac", 3);
        out[n + 3] = (uint8_t)type;
        n += 4;
    }
    va_end(akms);
    if (caps >= 0) {
        out[n++] = (uint8_t)caps;
        out[n++] = (uint8_t)(caps >> 8);
    }
    return n;
}

#define MFPC 0x80
#define MFPR 0x40

static void test_an_rsn_element_says_what_a_network_asks(void)
{
    uint8_t b[64];
    /* PSK; with protected management frames capable, required, or required
     * alone (MFPR without MFPC counts as required). */
    CHECK(core_rsn_security(b, rsn_body(b, 1, 0, 1, 2)) == SECURITY_WPA2);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC, 1, 2)) == SECURITY_WPA2);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 1, 2)) == SECURITY_WPA2_PMF);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPR, 1, 2)) == SECURITY_WPA2_PMF);
    /* PSK and SAE: transition mode, unless management frames are required,
     * when a station joins by PSK with them. */
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC, 2, 2, 8)) == SECURITY_WPA2_WPA3);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 2, 2, 8)) == SECURITY_WPA2_PMF);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC, 2, 2, 24)) == SECURITY_WPA2_WPA3);
    /* SAE alone, whatever the capabilities; SAE-EXT-KEY; SAE with FT beside. */
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 1, 8)) == SECURITY_WPA3);
    CHECK(core_rsn_security(b, rsn_body(b, 1, 0, 1, 8)) == SECURITY_WPA3);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 1, 24)) == SECURITY_WPA3);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 2, 8, 9)) == SECURITY_WPA3);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 2, 24, 25)) == SECURITY_WPA3);
    /* PSK with its FT and SHA-256 forms beside it: PSK. */
    CHECK(core_rsn_security(b, rsn_body(b, 1, 0, 3, 2, 4, 6)) == SECURITY_WPA2);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 2, 6, 2)) == SECURITY_WPA2_PMF);
    /* PSK's FT or SHA-256 form alone, management frames required: that
     * decides it. */
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 1, 6)) == SECURITY_WPA2_PMF);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPR, 1, 4)) == SECURITY_WPA2_PMF);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 2, 4, 6)) == SECURITY_WPA2_PMF);
    /* FT or SHA-256 alone without, 802.1X, OWE, none, or PSK under another
     * OUI: not known. */
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC, 1, 6)) == SECURITY_UNKNOWN);
    CHECK(core_rsn_security(b, rsn_body(b, 1, 0, 1, 4)) == SECURITY_UNKNOWN);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 2, 1, 5)) == SECURITY_UNKNOWN);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 1, 9)) == SECURITY_UNKNOWN);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 1, 25)) == SECURITY_UNKNOWN);
    CHECK(core_rsn_security(b, rsn_body(b, 1, 0, 1, 1)) == SECURITY_UNKNOWN);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 1, 18)) == SECURITY_UNKNOWN);
    CHECK(core_rsn_security(b, rsn_body(b, 1, 0, 0)) == SECURITY_UNKNOWN);
    CHECK(core_rsn_security(b, rsn_body(b, 1, 0, 1, 0x102)) == SECURITY_UNKNOWN);
    /* Another version. */
    CHECK(core_rsn_security(b, rsn_body(b, 2, 0, 1, 2)) == SECURITY_UNKNOWN);
    /* Cut anywhere before its key managements end: not known. */
    const size_t akms_end = rsn_body(b, 1, -1, 2, 8, 2);
    for (size_t cut = 0; cut < akms_end; cut++) {
        CHECK(core_rsn_security(b, cut) == SECURITY_UNKNOWN);
    }
    /* No capabilities, or one byte of them: as none required. */
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 2, 8, 2) - 2) == SECURITY_WPA2_WPA3);
    CHECK(core_rsn_security(b, rsn_body(b, 1, MFPC | MFPR, 1, 2) - 1) == SECURITY_WPA2);
    /* More pairwise ciphers, and what follows the capabilities, as read. */
    const uint8_t two_pairwise[] = {1, 0, 0, 0x0f, 0xac, 4, 2, 0, 0, 0x0f, 0xac, 4, 0, 0x0f, 0xac, 2,
                                    1, 0, 0, 0x0f, 0xac, 2, 0xc0, 0, 0, 0, 0, 0x0f, 0xac, 6};
    CHECK(core_rsn_security(two_pairwise, sizeof(two_pairwise)) == SECURITY_WPA2_PMF);
}

static void test_an_element_is_found_only_whole(void)
{
    const uint8_t elements[] = {0, 4, 'H', 'o', 'm', 'e', 221, 0, 7, 1, 0xaa, 7, 1, 0xbb, 48, 3, 1, 0, 9};
    size_t size = 99;
    const uint8_t *found = core_element(elements, sizeof(elements), 48, &size);
    CHECK(found == elements + 16 && size == 3);
    CHECK(core_element(elements, sizeof(elements), 221, &size) == elements + 8 && size == 0);
    CHECK(core_element(elements, sizeof(elements), 7, &size) == elements + 10 && size == 1); /* the first */
    CHECK(core_element(elements, sizeof(elements), 50, &size) == NULL);
    /* Cut inside the last, or inside an element before the one looked for. */
    CHECK(core_element(elements, sizeof(elements) - 1, 48, &size) == NULL);
    CHECK(core_element(elements, 5, 221, &size) == NULL);
    CHECK(core_element(elements, 0, 0, &size) == NULL && core_element(elements, 1, 0, &size) == NULL);
}

/* When the helper's own network was first raised again (plat_wifi_own), by
 * the clock's next tick. */
static int64_t s_own_again_us;

static void give_at_5_s_and_time_its_own(void)
{
    give_at_5_s();
    if (fake.owns > 0 && s_own_again_us == 0) {
        s_own_again_us = fake.now_us;
    }
}

/* Details given for a network this helper cannot join (HELPER_JOINS_WPA3 or
 * HELPER_JOINS_PMF 0) are said within a scan, its own network back at once,
 * not after the try's whole GIVEN_TRY_MS; one it can is tried as ever, and so
 * is one whose scan tells nothing. */
static void test_details_given_for_a_network_this_helper_cannot_join_are_said_at_once(void)
{
    const struct { wifi_security_t security; const char *said, *logged; } kinds[] = {
        {SECURITY_WPA3, "\nwifi given: not joined: it offers WPA3 alone, which this helper cannot join (wpa3-only)\n",
         "W the network given asks wpa3-only, which this helper cannot join: not tried\n"},
        {SECURITY_WPA2_PMF, "\nwifi given: not joined: it requires protected management frames, which this helper "
         "cannot join (wpa2-pmf)\n", "W the network given asks wpa2-pmf, which this helper cannot join: not tried\n"},
    };
    for (size_t i = 0; i < sizeof(kinds) / sizeof(kinds[0]); i++) {
        reset();
        s_own_again_us = 0;
        fake.security = kinds[i].security;
        core_start();
        s_give = "ssid=Home-2G&password=a+made-up+password";
        fake_run_watch(60000000, give_at_5_s_and_time_its_own);
        get(status_handler, NULL);
        if (unjoinable(kinds[i].security) == GIVEN_NONE) {
            CHECK(strstr(said(), "\nwifi given: joined (") != NULL && fake.scans == 1 && fake.owns == 0);
            continue;
        }
        CHECK(strstr(said(), kinds[i].said) != NULL);
        CHECK(s_own_again_us > 0 && s_own_again_us <= 10000000); /* given at 5 s */
        CHECK(fake.scans == 1 && fake.homes == 1 && fake.owns == 1 && fake.ip == 0);
        CHECK(fake_logged(kinds[i].logged) && !fake_logged("made-up"));
    }
    /* A scan that tells nothing: tried, the whole time. */
    reset();
    s_own_again_us = 0;
    fake.security = SECURITY_UNKNOWN;
    core_start();
    s_give = "ssid=Home-2G&password=not+the+password";
    fake_run_watch(60000000, give_at_5_s_and_time_its_own);
    get(status_handler, NULL);
    CHECK(strstr(said(), "\nwifi given: not joined: refused, the password may be wrong\n") != NULL);
    CHECK(s_own_again_us >= 5000000 + GIVEN_AFTER_MS * 1000 + GIVEN_TRY_MS * 1000);
    CHECK(fake.scans == 1 + CHECKED);
}

static void wpa2_too_at_250_s(void)
{
    if (fake.now_us >= 250000000) {
        fake.security = SECURITY_WPA2_WPA3;
    }
}

/* A home network this helper cannot join raises its own network at start-up
 * at once, not after STA_WINDOW_MS; each retry from its own is one scan,
 * which still finds a router since set to what the helper joins. */
static void test_a_home_network_this_helper_cannot_join_raises_its_own_at_once(void)
{
    const struct { wifi_security_t security; const char *text; } kinds[] = {
        {SECURITY_WPA3, "wpa3-only"}, {SECURITY_WPA2_PMF, "wpa2-pmf"}};
    for (size_t i = 0; i < sizeof(kinds) / sizeof(kinds[0]); i++) {
        reset();
        fake.has_stock = true;
        fake.stock = details("Home-2G", "a made-up password");
        fake.security = kinds[i].security;
        core_start();
        fake_run_watch(400000000, wpa2_too_at_250_s);
        if (unjoinable(kinds[i].security) == GIVEN_NONE) {
            CHECK(fake.ip == fake.address && fake.owns == 0 && fake.scans == 0 && fake.homes == 0);
            continue;
        }
        char line[160];
        snprintf(line, sizeof(line), "W the home network asks %s, which this helper cannot join; raising the "
                 "bridge's own\n", kinds[i].text);
        CHECK(fake_logged(line));
        snprintf(line, sizeof(line), "W the home network still asks %s, which this helper cannot join; the "
                 "bridge's own again\n", kinds[i].text);
        CHECK(fake_logged(line));
        CHECK(fake_logged("I back on the home network; the bridge's own is down\n"));
        /* Raised at start-up and after the first retry, each one scan; the
         * second retry, the router changed, joined. */
        CHECK(fake.owns == 2 && fake.scans == 3 && fake.surveys == 3 && fake.homes == 2 && fake.ip == fake.address);
        CHECK(!fake_logged("W no address on the home network"));
    }
}

/* /status cut short where it would not fit its room, never past it. */
static void test_status_longer_than_its_room_is_cut_short(void)
{
    fake.fallback = false;
    s_given = GIVEN_UNHEARD;
    s_given_security = SECURITY_WPA2_WPA3;
    static char body[512]; /* room for all the summing could reach past 48 */
    memset(body, 'x', sizeof(body));
    status_text(body, 48);
    CHECK(strlen(body) == 47 && strncmp(body, "bridge " BRIDGE_VERSION "\nhome network: not joined\n", 30) == 0);
    for (size_t i = 48; i < sizeof(body); i++) {
        CHECK(body[i] == 'x'); /* nothing past its room */
    }
    /* Room for all of it: whole. */
    char whole[320];
    status_text(whole, sizeof(whole));
    CHECK(strstr(whole, "as on a guest network (wpa2/wpa3)\nfallback: none - nothing but this helper would start\n")
          != NULL);
}

/* A restart whose query does not fit is refused, never taken for a plain
 * restart: into= may be in what was cut. */
static void test_a_restart_whose_query_is_cut_short_is_refused(void)
{
#if !HELPER_RESTART_AGAIN
    return; /* left out of the build (test_a_restart_into_its_own_link_keeps_the_wifi_sector) */
#endif
    core_start();
    fake.next = true;
    fake.task_count = 0;
    get(restart_handler, "pad=0123456789012345678901234567890123456789&into=0x210000");
    CHECK(answered(STATUS_MALFORMED) && fake.task_count == 0);
}

/* A range read whose query does not fit is refused, never the whole flash. */
static void test_a_range_whose_query_is_cut_short_is_refused(void)
{
    get(flash_handler, "pad=0123456789012345678901234567890123456789012345678901234567890123456789012345678901234567"
                       "89&at=0&len=4");
    CHECK(answered(STATUS_MALFORMED) && s_req.answer_length < 100);
}

/* ESP-IDF's restart into a link (layout_start_into): the core's one link,
 * and refused where the boot selection names its other slot, holding a copy
 * of this helper, which a restart would start instead. */
static void test_esp_idfs_restart_into_a_link_is_refused_where_its_copy_starts_next(void)
{
    char why[160] = "";
    CHECK(layout_start_into(fake.own_start, false, NULL, 0, why, sizeof(why)));
    CHECK(!layout_start_into(fake.own_start, false, "ota_0", 0x10000, why, sizeof(why)) &&
          strcmp(why, "The next start is ota_0 at 0x00010000, a copy of this helper: not restarting.\n") == 0);
    CHECK(!layout_start_into(0x20000, false, NULL, 0, why, sizeof(why)) &&
          strstr(why, "This helper starts only at 0x00210000") == why);
    CHECK(!layout_start_into(fake.own_start, true, NULL, 0, why, sizeof(why)) &&
          strstr(why, "The partition table is another") == why);
}

/* ---- the stock Wi-Fi of Sonoff's ais firmware ---- */

/* A pair record made by tools/espressif/ais_records.py, from the fixtures:
 * its size, 0 where it is not there. */
static size_t load_pair(const char *name, uint8_t record[AIS_PAIR_MOST + 1])
{
    char path[512];
    snprintf(path, sizeof(path), "%s/%s", s_fixtures, name);
    FILE *file = fopen(path, "rb");
    if (file == NULL) {
        return 0;
    }
    size_t read = fread(record, 1, AIS_PAIR_MOST + 1, file);
    fclose(file);
    return read;
}

/* Each layout's record gives the network it holds, with no NUL needed in
 * details where a field is full. */
static void test_an_ais_pair_record_of_each_layout_gives_its_wifi(void)
{
    const char *names[] = {"pair-1.bin", "pair-1-short.bin", "pair-2.bin", "pair-1-full.bin", "pair-2-full.bin",
                           "pair-1-short-full.bin", "pair-2-open.bin"};
    const wifi_details_t expected[] = {
        details("Home-2G", "a made-up password"),
        details("Home-2G", "a made-up password"),
        details("Home-2G", "a made-up password"),
        details("abcdefghijklmnopqrstuvwxyz012345", "0123456789012345678901234567890123456789012345678901234567890123"),
        details("abcdefghijklmnopqrstuvwxyz012345", "0123456789012345678901234567890123456789012345678901234567890123"),
        details("abcdefghijklmnopqrstuvwxyz012345", "01234567890123456789012345678901"),
        details("Cafe", ""),
    };
    for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++) {
        uint8_t record[AIS_PAIR_MOST + 1];
        size_t size = load_pair(names[i], record);
        wifi_details_t found;
        memset(&found, 0xA5, sizeof(found));
        CHECK(size > 0 && layout_ais_pair_wifi(record, size, &found) &&
              memcmp(&found, &expected[i], sizeof(found)) == 0);
    }
}

/* The stock Wi-Fi from either place (nvs.net80211's blobs, the pair record)
 * fills the details alike: NUL-padded, a 64-character password whole with no
 * NUL; a name empty or too long, or a password too long, leaves them as they
 * were. */
static void test_the_stock_wifi_fills_the_details_as_every_family(void)
{
    const char *password = "0123456789012345678901234567890123456789012345678901234567890123";
    const wifi_details_t untouched = details("Stock-net", "the stock password");
    wifi_details_t found;
    memset(&found, 0xA5, sizeof(found));
    CHECK(core_wifi_details(&found, "Home-2G", 7, password, 64));
    const wifi_details_t whole = details("Home-2G", password);
    CHECK(memcmp(&found, &whole, sizeof(found)) == 0);
    memset(&found, 0xA5, sizeof(found));
    CHECK(core_wifi_details(&found, "Cafe", 4, "", 0));
    const wifi_details_t open = details("Cafe", "");
    CHECK(memcmp(&found, &open, sizeof(found)) == 0);
    found = untouched;
    CHECK(!core_wifi_details(&found, "", 0, "a password", 10));
    CHECK(!core_wifi_details(&found, "abcdefghijklmnopqrstuvwxyz0123456", 33, "a password", 10));
    CHECK(!core_wifi_details(&found, "Home-2G", 7, "01234567890123456789012345678901234567890123456789012345678901234", 65));
    CHECK(memcmp(&found, &untouched, sizeof(found)) == 0);
}

/* Anything but a record of a layout known, its version and size, naming a
 * network whose fields fit, gives nothing and leaves the details as they
 * were. */
static void test_an_ais_pair_record_that_does_not_check_gives_nothing(void)
{
    uint8_t one[AIS_PAIR_MOST + 1], two[AIS_PAIR_MOST + 1], short_one[AIS_PAIR_MOST + 1];
    const size_t one_size = load_pair("pair-1-full.bin", one), two_size = load_pair("pair-2-full.bin", two);
    const size_t short_size = load_pair("pair-1-short-full.bin", short_one);
    CHECK(one_size == 142 && two_size == AIS_PAIR_MOST && short_size == 110);
    const wifi_details_t untouched = details("Stock-net", "the stock password");
    wifi_details_t found = untouched;
    uint8_t record[AIS_PAIR_MOST + 1];

    CHECK(!layout_ais_pair_wifi(two, 0, &found) && !layout_ais_pair_wifi(two, 3, &found));
    CHECK(!layout_ais_pair_wifi(two, two_size - 1, &found));
    memcpy(record, two, two_size);
    record[two_size] = 0;
    CHECK(!layout_ais_pair_wifi(record, two_size + 1, &found));
    memcpy(record, two, two_size);
    record[0] ^= 1; /* the magic */
    CHECK(!layout_ais_pair_wifi(record, two_size, &found));
    memcpy(record, two, two_size);
    record[2] = 1; /* version 1 at version 2's size */
    CHECK(!layout_ais_pair_wifi(record, two_size, &found));
    memcpy(record, one, one_size);
    record[2] = 3; /* a version not known */
    CHECK(!layout_ais_pair_wifi(record, one_size, &found));
    memcpy(record, two, two_size);
    memset(record + 71, 0, 33); /* no network named: not paired */
    CHECK(!layout_ais_pair_wifi(record, two_size, &found));
    memcpy(record, two, two_size);
    record[71 + 32] = 'x'; /* an SSID of 33 bytes */
    CHECK(!layout_ais_pair_wifi(record, two_size, &found));
    memcpy(record, one, one_size);
    record[71 + 64] = 'x'; /* a password of 65 bytes */
    CHECK(!layout_ais_pair_wifi(record, one_size, &found));
    memcpy(record, short_one, short_size);
    record[71 + 32] = 'x'; /* a password of 33 bytes, in the shorter version 1 */
    CHECK(!layout_ais_pair_wifi(record, short_size, &found));
    memcpy(record, short_one, short_size);
    record[2] = 2; /* version 2 at the shorter version 1's size */
    CHECK(!layout_ais_pair_wifi(record, short_size, &found));
    CHECK(memcmp(&found, &untouched, sizeof(found)) == 0);
}

/* ---- the run ---- */

static const struct test TESTS[] = {
    TEST(test_a_query_is_read_as_esp_idfs_server_reads_it),
    TEST(test_numbers_are_decimal_or_hex),
    TEST(test_a_digest_is_64_hex_digits_lower_cased),
    TEST(test_a_form_value_is_decoded),
    TEST(test_a_range_is_read_as_the_flash_holds_it),
    TEST(test_a_range_outside_the_flash_or_badly_formed_is_refused),
    TEST(test_a_range_is_hashed_on_the_device),
    TEST(test_a_write_is_written_once_and_read_back),
    TEST(test_a_write_names_its_bytes_sha256),
    TEST(test_a_write_for_another_table_is_refused),
    TEST(test_a_write_over_its_own_image_is_refused),
    TEST(test_a_write_is_1_to_the_limit_bytes),
    TEST(test_a_write_is_whole_sectors_inside_the_flash),
    TEST(test_below_the_table_only_the_bootloader_or_the_table_whole),
    TEST(test_the_tables_first_entry_is_written_last),
    TEST(test_a_whole_write_not_read_back_puts_the_old_bytes_back),
    TEST(test_a_write_not_begun_where_the_helper_cannot_be_made_the_next_start),
    TEST(test_a_body_cut_off_writes_nothing),
    TEST(test_the_runs_record_past_its_image_needs_no_pin),
    TEST(test_an_erase_clears_a_range_and_checks_it),
    TEST(test_an_erase_is_refused_below_the_table_and_off_sectors),
    TEST(test_an_erase_that_fails_says_where),
    TEST(test_a_restart_into_this_helper_again_is_refused),
    TEST(test_the_cores_own_sha256_is_fips_180_4s),
    TEST(test_what_the_platform_leaves_out_or_sizes_is_as_it_says),
    TEST(test_the_flash_is_the_size_it_is_built_with),
    TEST(test_a_restart_asked_again_goes_ahead_into_this_helper),
    TEST(test_a_restart_into_its_own_link_keeps_the_wifi_sector),
    TEST(test_a_restart_into_anything_else_is_refused),
    TEST(test_a_restart_on_a_new_table_goes_ahead),
    TEST(test_a_restart_clears_the_wifi_sector_first),
    TEST(test_the_wifi_sector_a_move_sends_is_joined),
    TEST(test_a_wifi_sector_fills_its_fields),
    TEST(test_a_wifi_sector_that_does_not_check_is_none),
    TEST(test_status_says_its_networks_and_the_details_given),
    TEST(test_info_puts_the_cores_lines_between_the_platforms),
    TEST(test_info_says_which_start_this_is),
    TEST(test_the_page_is_whole_with_no_details_given),
    TEST(test_the_page_says_what_starts_and_what_came_of_the_details),
    TEST(test_wifi_details_given_are_taken_to_be_tried),
    TEST(test_wifi_details_no_network_can_have_are_refused),
    TEST(test_wifi_details_are_utf8_and_an_open_network_has_no_password),
    TEST(test_wifi_details_cut_off_are_not_tried),
    TEST(test_the_home_network_lost_raises_its_own_then_is_tried_again),
    TEST(test_the_home_network_at_start_up_is_surveyed_once),
    TEST(test_the_home_network_is_not_tried_while_someone_is_on_its_own),
    TEST(test_details_given_that_do_not_join_say_why),
    TEST(test_details_given_that_do_not_join_on_the_home_network_go_back_to_it),
    TEST(test_details_given_that_join_are_kept_once_heard_there),
    TEST(test_details_given_that_join_unheard_are_taken_back),
    TEST(test_details_given_say_what_the_network_asks),
    TEST(test_a_network_in_transition_mode_is_never_wpa3_alone),
    TEST(test_an_rsn_element_says_what_a_network_asks),
    TEST(test_an_element_is_found_only_whole),
    TEST(test_details_given_for_a_network_this_helper_cannot_join_are_said_at_once),
    TEST(test_a_home_network_this_helper_cannot_join_raises_its_own_at_once),
    TEST(test_status_longer_than_its_room_is_cut_short),
    TEST(test_a_restart_whose_query_is_cut_short_is_refused),
    TEST(test_a_range_whose_query_is_cut_short_is_refused),
    TEST(test_esp_idfs_restart_into_a_link_is_refused_where_its_copy_starts_next),
    TEST(test_an_ais_pair_record_of_each_layout_gives_its_wifi),
    TEST(test_an_ais_pair_record_that_does_not_check_gives_nothing),
    TEST(test_the_stock_wifi_fills_the_details_as_every_family),
};

int main(int argc, char **argv)
{
    return run_tests(TESTS, sizeof(TESTS) / sizeof(TESTS[0]), argc, argv);
}
