/*
 * One start of an OpenBeken with the conversion tool's driver, on the end of a
 * device's flash in a file, from FLASH_AT, for
 * tests/repo/test_openbeken_first_start.py:
 *
 *     start_driver FLASH WRITES [NAME=VALUE...]
 *
 * It loads its settings, starts the driver, and saves what is to be saved as
 * OpenBeken does; its owner then changes the settings NAMEd (settings below;
 * pinN=ROLE and startN=VALUE too), saved as well. The power goes at the flash
 * write after WRITES of them, half way through it; -1, never. Prints the
 * settings it ran on, whether its fast connect forgot the network it joined last,
 * and how many flash writes it made.
 */
#include <stdlib.h>

#include "openbeken.h"

/* The installer's record, the factory record, OpenBeken's settings, Sonoff's stores. */
#define FLASH_AT 0x3DE000
#define SETTINGS_AT (0x3E1000 - FLASH_AT)
#define SECTOR 0x1000

void Autoflash_Init(void);

mainConfig_t g_cfg;
int g_cfg_pendingChanges, bSafeMode;
static uint8_t flash[0x400000 - FLASH_AT];
static const char *flash_file;
static int save_asked, writes, writes_left, fast_connect_forgotten;

static void keep_flash(void) {
    FILE *out = fopen(flash_file, "wb");
    if (!out || fwrite(flash, 1, sizeof(flash), out) != sizeof(flash) || fclose(out)) exit(3);
}

/* A write as the flash takes it: bits only go to 0. The one the power goes at: half of it. */
static void flash_write(uint32_t at, const void *data, uint32_t size) {
    const int last = writes_left == 0;
    for (uint32_t i = 0; i < (last ? size / 2 : size); i++) flash[at + i] &= ((const uint8_t *) data)[i];
    writes++;
    if (last) {
        keep_flash();
        exit(0);
    }
    writes_left--;
}

int beken_hal_flash_read(const unsigned int at, void *data, const unsigned int size) {
    if (at < FLASH_AT || at - FLASH_AT + size > sizeof(flash)) exit(4);
    memcpy(data, flash + (at - FLASH_AT), size);
    return 0;
}
int bk_flash_abs_addr_write(unsigned int at, const unsigned char *data, unsigned int size, unsigned char erase) {
    if (erase || at < FLASH_AT || at - FLASH_AT + size > sizeof(flash)) exit(4);
    flash_write(at - FLASH_AT, data, size);
    return 0;
}
int hal_flash_lock(void) { return 0; }
int hal_flash_unlock(void) { return 0; }
bk_logic_partition_t *bk_flash_get_info(bk_partition_t partition) {
    static bk_logic_partition_t slot = {0x286000, 0x15A000};
    return partition == BK_PARTITION_OTA ? &slot : NULL;
}

static int text(char *to, size_t size, const char *from) {
    if (!strncmp(to, from, size)) return 0;
    snprintf(to, size, "%s", from);
    g_cfg_pendingChanges++;
    return 1;
}
#define TEXT(field, s) text(g_cfg.field, sizeof(g_cfg.field), s)
#define NUMBER(field, value) do { if (g_cfg.field != (value)) { g_cfg.field = (value); g_cfg_pendingChanges++; } } while (0)

void CFG_SetDefaultConfig(void) {
    memset(&g_cfg, 0, sizeof(g_cfg));
    memcpy(g_cfg.ident, "CFG", 4);
    strcpy(g_cfg.short_name, "obk56ABCDEF");
    strcpy(g_cfg.long_name, "OpenBK7238_56ABCDEF");
    g_cfg_pendingChanges++;
}
/* Its settings end with their own mark, in place of a checksum. */
static const uint32_t whole = 0x600DC0DE;
void CFG_Save_IfThereArePendingChanges(void) {
    if (g_cfg_pendingChanges > 0) {
        uint8_t saved[sizeof(g_cfg) + sizeof(whole)];
        memcpy(saved, &g_cfg, sizeof(g_cfg));
        memcpy(saved + sizeof(g_cfg), &whole, sizeof(whole));
        memset(flash + SETTINGS_AT, 0xFF, SECTOR);
        flash_write(SETTINGS_AT, saved, sizeof(saved));
        g_cfg_pendingChanges = 0;
    }
}
void CFG_Save_SetupTimer(void) { save_asked = 1; }
const char *CFG_GetWiFiSSID(void) { return g_cfg.ssid; }
int CFG_SetWiFiSSID(const char *s) { return TEXT(ssid, s); }
int CFG_SetWiFiPass(const char *s) { return TEXT(pass, s); }
void CFG_SetShortDeviceName(const char *s) { TEXT(short_name, s); }
void CFG_SetDeviceName(const char *s) { TEXT(long_name, s); }
void CFG_SetChannelStartupValue(int channel, short value) { NUMBER(start_values[channel], value); }
short CFG_GetChannelStartupValue(int channel) { return g_cfg.start_values[channel]; }
void CFG_SetPowerMeasurementCalibrationFloat(int index, float value) { NUMBER(calibration[index], value); }
float CFG_GetPowerMeasurementCalibrationFloat(int index, float otherwise) {
    return g_cfg.calibration[index] != 0 ? g_cfg.calibration[index] : otherwise;
}
void PIN_SetPinRoleForPinIndex(int pin, int role) { NUMBER(pins.roles[pin], role); }
void PIN_SetPinChannelForPinIndex(int pin, int channel) { NUMBER(pins.channels[pin], channel); }
int CHANNEL_GetType(int channel) { return g_cfg.pins.channelTypes[channel]; }
void CHANNEL_SetType(int channel, int type) { NUMBER(pins.channelTypes[channel], type); }
int CHANNEL_Get(int channel) { (void) channel; return 0; }

void CMD_RegisterCommand(const char *name, commandHandler_t handler, void *context) {
    (void) name; (void) handler; (void) context;
}
void OTA_RequestDownloadFromHTTP(const char *url) { (void) url; }
void WiFI_GetMacAddress(char *mac) { memcpy(mac, "\x12\x34\x56\xab\xcd\xef", 6); }
void HAL_DisableEnhancedFastConnect(void) { fast_connect_forgotten = 1; }
int rtos_init_timer(beken_timer_t *timer, uint32_t ms, void (*call)(void *), void *arg) {
    (void) timer; (void) ms; (void) call; (void) arg;
    return kNoErr;
}
int rtos_start_timer(beken_timer_t *timer) { (void) timer; return kNoErr; }
uint32_t rtos_get_time(void) { return 0; }

/* The settings an owner may change and a test reads, by name. */
static const struct { const char *name; char *at; size_t size; } settings[] = {
#define SETTING(field) {#field, g_cfg.field, sizeof(g_cfg.field)}
    SETTING(ssid), SETTING(pass), SETTING(short_name), SETTING(long_name), SETTING(mqtt_host), SETTING(startup),
    SETTING(web_password),
};
#define SETTINGS (sizeof(settings) / sizeof(settings[0]))

static void change(const char *asked) {
    const char *value = strchr(asked, '=');
    int number;
    if (!value) exit(2);
    value++;
    if (sscanf(asked, "pin%d=", &number) == 1) { NUMBER(pins.roles[number], atoi(value)); return; }
    if (sscanf(asked, "start%d=", &number) == 1) { NUMBER(start_values[number], atoi(value)); return; }
    for (size_t i = 0; i < SETTINGS; i++)
        if (!strncmp(asked, settings[i].name, strlen(settings[i].name)) && asked[strlen(settings[i].name)] == '=') {
            text(settings[i].at, settings[i].size, value);
            return;
        }
    exit(2);
}

int main(int argc, char **argv) {
    uint32_t mark;
    if (argc < 3) return 2;
    flash_file = argv[1];
    writes_left = atoi(argv[2]);
    FILE *in = fopen(flash_file, "rb");
    if (!in || fread(flash, 1, sizeof(flash), in) != sizeof(flash) || fclose(in)) return 3;

    /* As OpenBeken starts: Main_Init_Before_Delay (user_main.c). */
    memcpy(&g_cfg, flash + SETTINGS_AT, sizeof(g_cfg));
    memcpy(&mark, flash + SETTINGS_AT + sizeof(g_cfg), sizeof(mark));
    if (memcmp(g_cfg.ident, "CFG", 4) || mark != whole) CFG_SetDefaultConfig();
    CFG_Save_IfThereArePendingChanges();
    Autoflash_Init();
    /* Some seconds on: its save timer, then its owner's changes, saved so too. */
    if (save_asked) CFG_Save_IfThereArePendingChanges();
    for (int i = 3; i < argc; i++) change(argv[i]);
    if (argc > 3) CFG_Save_IfThereArePendingChanges();

    for (size_t i = 0; i < SETTINGS; i++) printf("%s=%s\n", settings[i].name, settings[i].at);
    for (int pin = 0; pin < PLATFORM_GPIO_MAX; pin++)
        if (g_cfg.pins.roles[pin]) printf("pin%d=%d\n", pin, g_cfg.pins.roles[pin]);
    for (int channel = 0; channel < CHANNEL_MAX; channel++)
        if (g_cfg.start_values[channel]) printf("start%d=%d\n", channel, g_cfg.start_values[channel]);
    for (int i = 0; i < 4; i++) printf("calibration%d=%.6f\n", i, g_cfg.calibration[i]);
    printf("fast_connect_forgotten=%d\nwrites=%d\n", fast_connect_forgotten, writes);
    keep_flash();
    return 0;
}
