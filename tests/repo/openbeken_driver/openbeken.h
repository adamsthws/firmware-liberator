/*
 * What of OpenBeken and its SDK the driver uses (tools/beken/openbeken/), made
 * up for tests/repo/test_openbeken_first_start.py: its settings, its flash and
 * nothing that runs. Every header the driver includes from there is this one.
 */
#pragma once

#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* pins and channels (new_pins.h) */
#define PLATFORM_GPIO_MAX 29
#define CHANNEL_MAX 64
enum { IOR_None, IOR_Relay, IOR_Button, IOR_Button_n, IOR_Button_ToggleAll, IOR_LED, IOR_LED_n, IOR_LED_WIFI,
       IOR_LED_WIFI_n, IOR_DigitalInput, IOR_BL0937_SEL, IOR_BL0937_CF, IOR_BL0937_CF1 };
enum { ChType_Default, ChType_Toggle };
enum { CFG_OBK_VOLTAGE, CFG_OBK_CURRENT, CFG_OBK_POWER, CFG_OBK_POWER_MAX };

/* its settings (mainConfig_t), as they are saved, in an order of their own */
typedef struct {
    char ident[4];
    char ssid[64], pass[64], short_name[32], long_name[64], mqtt_host[64], startup[64], web_password[33];
    struct {
        uint8_t roles[PLATFORM_GPIO_MAX], channels[PLATFORM_GPIO_MAX], channelTypes[CHANNEL_MAX];
    } pins;
    short start_values[CHANNEL_MAX];
    float calibration[4];
} mainConfig_t;
extern mainConfig_t g_cfg;
extern int g_cfg_pendingChanges;
extern int bSafeMode;

void CFG_SetDefaultConfig(void);
void CFG_Save_IfThereArePendingChanges(void);
void CFG_Save_SetupTimer(void);
const char *CFG_GetWiFiSSID(void);
int CFG_SetWiFiSSID(const char *s);
int CFG_SetWiFiPass(const char *s);
void CFG_SetShortDeviceName(const char *s);
void CFG_SetDeviceName(const char *s);
void CFG_SetChannelStartupValue(int channel, short value);
short CFG_GetChannelStartupValue(int channel);
void CFG_SetPowerMeasurementCalibrationFloat(int index, float value);
float CFG_GetPowerMeasurementCalibrationFloat(int index, float otherwise);
void PIN_SetPinRoleForPinIndex(int pin, int role);
void PIN_SetPinChannelForPinIndex(int pin, int channel);
int CHANNEL_GetType(int channel);
void CHANNEL_SetType(int channel, int type);
int CHANNEL_Get(int channel);

/* its log and commands */
#define LOG_FEATURE_CFG 0
#define ADDLOG_INFO(feature, ...) (fprintf(stderr, __VA_ARGS__), fputc('\n', stderr))
#define ADDLOG_WARN ADDLOG_INFO
#define ADDLOG_ERROR ADDLOG_INFO
typedef enum { CMD_RES_OK, CMD_RES_ERROR, CMD_RES_BAD_ARGUMENT, CMD_RES_NOT_ENOUGH_ARGUMENTS } commandResult_t;
typedef commandResult_t (*commandHandler_t)(const void *context, const char *cmd, const char *args, int flags);
void CMD_RegisterCommand(const char *name, commandHandler_t handler, void *context);

/* the flash, and the chip */
typedef enum { BK_PARTITION_OTA } bk_partition_t;
typedef struct { uint32_t partition_start_addr, partition_length; } bk_logic_partition_t;
bk_logic_partition_t *bk_flash_get_info(bk_partition_t partition);
int bk_flash_abs_addr_write(unsigned int at, const unsigned char *data, unsigned int size, unsigned char erase);
#define START_ADR_OF_BK_PARTITION_OTA (bk_flash_get_info(BK_PARTITION_OTA)->partition_start_addr)
void OTA_RequestDownloadFromHTTP(const char *url);
void WiFI_GetMacAddress(char *mac);
void HAL_DisableEnhancedFastConnect(void);
#define REG_GPIO_CFG_BASE_ADDR 0
#define GCFG_OUTPUT_BIT 2
#define REG_WRITE(at, value) ((void)(at), (void)(value))
typedef int beken_timer_t;
#define kNoErr 0
int rtos_init_timer(beken_timer_t *timer, uint32_t ms, void (*call)(void *), void *arg);
int rtos_start_timer(beken_timer_t *timer);
uint32_t rtos_get_time(void);
