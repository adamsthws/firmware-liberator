// The conversion tool's OpenBeken driver, for an eWeLink device on a Beken chip
// that keeps its stock rt_ota bootloader.
//
// When such a device is converted to OpenBeken over the air, its Wi-Fi SSID and
// password are still sitting in the stock EasyFlash V4 (EF40) key-value store,
// which the conversion does not touch (it lives well above the app partition
// the OTA replaces). This module reads them on first boot and hands them to
// OpenBeken's own config, so the converted device rejoins the user's network
// with no typing and no second device.
//
// It deliberately goes through CFG_SetWiFiSSID() / CFG_SetWiFiPass() rather than
// writing the config blob itself: those setters own mainConfig_t's layout and
// checksum, so this keeps working across OpenBeken releases that change the
// config structure. The only external shapes it depends on are the stock EF40
// node format (frozen in the stock firmware) and the BK7231/BK7238 flash-read
// primitive.
//
// Reversible by design: it reads the stock store, never writes it.
//
// The store's reader is ef40.h, the one the device's ESPHome is built with too
// (devices/shared-esphome/). What is one device's own - where its download slot
// sits, its wiring, its meter's calibration, its kind - is in its table
// (drv_autoflash.h), in devices/<device>/, built in beside this.
//
// Started once from platform init: Autoflash_Init().

#include "../new_common.h"
#include "../new_cfg.h"
#include "../new_pins.h"
#include "../logging/logging.h"
#include "../cmnds/cmd_public.h"
#include "../hal/hal_ota.h"
#include "../hal/hal_wifi.h"
#include "../../beken378/driver/gpio/gpio.h"
#include "../../beken378/driver/include/arm_arch.h"
#include "BkDriverFlash.h"
#include "autoflash_relay.h"
#include "drv_autoflash.h"
#include "ef40.h"

// Raw flash read, BK7231/BK7238 HAL (hal/bk7231/hal_flashConfig_bk7231.c).
extern int beken_hal_flash_read(const unsigned int addr, void *dst, const unsigned int size);
extern int hal_flash_lock(void);
extern int hal_flash_unlock(void);

// The device this build is for (drv_autoflash.h).
static const autoflash_device_t *const device = &autoflash_device;

static int store_flash(uint32_t at, void *data, uint32_t length) {
	return beken_hal_flash_read(at, data, length) == 0;
}

int Autoflash_ReadStockBlob(const char *key, uint8_t *out, int outMax) {
	return ef40_find(store_flash, key, out, (uint32_t)outMax);
}

// The text of `key` in the stock store: its length, or -1 when there is none
// or it is too long to be one of these.
static int read_stock_text(const char *key, char *out, int outMax) {
	int n = Autoflash_ReadStockBlob(key, (uint8_t *)out, outMax - 1);
	if (n > outMax - 1) n = -1;
	out[n < 0 ? 0 : n] = 0;
	return n;
}

// The Wi-Fi of the stock store, given to OpenBeken: 1 where the store has one.
static int autoflash_import_wifi(void) {
	char ssid[128];
	char pass[128];

	if (read_stock_text("wifi-ssid", ssid, sizeof(ssid)) <= 0) {
		ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: no stock wifi-ssid in EF40 (unprovisioned?)");
		return 0;
	}
	read_stock_text("wifi-pass", pass, sizeof(pass));   // none, an open network: SSID without a pass is valid

	// Changed, its fast connect forgets the network it joined last, as from OpenBeken's own page.
	if (CFG_SetWiFiSSID(ssid) | CFG_SetWiFiPass(pass))
		HAL_DisableEnhancedFastConnect();
	ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: imported stock Wi-Fi SSID '%s' (%d-char pass)",
				ssid, (int)strlen(pass));
	return 1;
}

// The run's record (tools/autoflash/run_record.py): the tool's installer keeps
// it in the download slot's last two sectors, which no update writes over. One
// of a run to OpenBeken says that Sonoff's firmware ran after any OpenBeken
// before this one: only that firmware sends the installer. That holds for this
// OpenBeken's first start alone, so the record is then marked, in the sector's
// last bytes, past all the record's own.
#define RECORD_SECTOR 0x1000
#define RECORD_PLACES 2
#define RECORD_HEADER 16
// Its fields are in order of their names, so the firmware's is near its start.
#define RECORD_LOOKED_AT 256
static const char record_magic[] = "AFRUNREC";
static const char record_to_openbeken[] = "\"firmware\":\"openbeken\"";
static const char record_taken[] = "OBK";

static uint32_t autoflash_record_at(int place) {
	const bk_logic_partition_t *slot = bk_flash_get_info(BK_PARTITION_OTA);
	return slot->partition_start_addr + slot->partition_length - (RECORD_PLACES - place) * RECORD_SECTOR;
}

// Whether the sector at `at` holds a record of a run to OpenBeken, not marked yet.
static int autoflash_record_to_take(uint32_t at) {
	char head[RECORD_LOOKED_AT + 1];
	char mark[sizeof(record_taken)];
	if (!store_flash(at, head, RECORD_LOOKED_AT) || !store_flash(at + RECORD_SECTOR - sizeof(mark), mark, sizeof(mark)))
		return 0;
	head[RECORD_LOOKED_AT] = 0;
	return memcmp(head, record_magic, strlen(record_magic)) == 0 && strstr(head + RECORD_HEADER, record_to_openbeken)
		&& memcmp(mark, record_taken, sizeof(mark)) != 0;
}

static int autoflash_came_from_sonoff(void) {
	return autoflash_record_to_take(autoflash_record_at(0)) || autoflash_record_to_take(autoflash_record_at(1));
}

static void autoflash_take_record(void) {
	for (int place = 0; place < RECORD_PLACES; place++) {
		const uint32_t at = autoflash_record_at(place);
		if (!autoflash_record_to_take(at))
			continue;
		hal_flash_lock();
		bk_flash_abs_addr_write(at + RECORD_SECTOR - sizeof(record_taken), (const uint8_t *)record_taken,
								sizeof(record_taken), 0);
		hal_flash_unlock();
	}
}

// The device's name, short and full: as every firmware the conversion installs
// for good names it, the firmware and the last three bytes of its MAC, in lower
// case as ESPHome has to be (openbeken-abcdef). Both names are its hostname too
// (mDNS the short one, DHCP the long), so they are its own.
static void autoflash_set_names(void) {
	unsigned char mac[6];
	char name[32];
	WiFI_GetMacAddress((char *)mac);
	snprintf(name, sizeof(name), "openbeken-%02x%02x%02x", mac[3], mac[4], mac[5]);
	CFG_SetShortDeviceName(name);
	CFG_SetDeviceName(name);
}

// The pins of a relay two pins drive kept from OpenBeken: neither has a role,
// and the relay's channel is a toggle, which OpenBeken's page, its POWER
// command and Home Assistant's discovery take for a relay where no pin has the
// role. An earlier build gave the pull-in pin the relay's role, held on, as the
// published template does, and its owner may give either one again: OpenBeken
// would then drive the pin beside the driver, a Wi-Fi LED's at every quick tick.
static void autoflash_keep_pins(void) {
	const int pins[] = {device->two_pin_relay->pull_in, device->two_pin_relay->hold};
	int changed = 0;
	for (int i = 0; i < 2; i++) {
		if (g_cfg.pins.roles[pins[i]] != IOR_None) {
			PIN_SetPinRoleForPinIndex(pins[i], IOR_None);
			changed = 1;
		}
	}
	if (CHANNEL_GetType(device->relay_channel) != ChType_Toggle) {
		CHANNEL_SetType(device->relay_channel, ChType_Toggle);
		changed = 1;
	}
	if (changed) {
		CFG_Save_SetupTimer();
		ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashRelay: P%d and P%d are the driver's, channel %d a toggle",
					pins[0], pins[1], device->relay_channel);
	}
}

// `pin` made a plain output, high or low, by the one write of its register:
// whatever a role had made of it (a PWM's output, an input), it is again what
// the driver has it, with no other level between.
static void autoflash_put_pin(int pin, int high) {
	REG_WRITE(REG_GPIO_CFG_BASE_ADDR + pin * 4, high ? GCFG_OUTPUT_BIT : 0);
}

// One call of the relay's timer (autoflash_relay.h). The relay follows its
// channel, however OpenBeken switches that: its page, its button, MQTT, its
// startup command, the state it restores as it starts. Both pins are kept and
// put at every call, not only as a step changes, so that nothing done to them
// since the last can leave the pull-in pin on. In safe mode, where OpenBeken
// drives no relay, both are low, until it is left.
static void autoflash_work_relay(void *arg) {
	static autoflash_relay_t relay;
	const int wanted = !bSafeMode && CHANNEL_Get(device->relay_channel) > 0;
	const autoflash_relay_pins_t put = autoflash_relay_step(&relay, wanted, rtos_get_time());
	autoflash_keep_pins();
	autoflash_put_pin(device->two_pin_relay->pull_in, put.pull_in);
	autoflash_put_pin(device->two_pin_relay->hold, put.hold);
}

// A relay two pins drive taken from OpenBeken before it sets its pins up, and
// worked from then on: at every start, not the first alone.
static void autoflash_start_relay(void) {
	static beken_timer_t timer;
	if (device->two_pin_relay == NULL)
		return;
	autoflash_keep_pins();
	if (rtos_init_timer(&timer, AUTOFLASH_RELAY_STEP_MS, autoflash_work_relay, NULL) != kNoErr
		|| rtos_start_timer(&timer) != kNoErr)
		ADDLOG_ERROR(LOG_FEATURE_CFG, "AutoflashRelay: no timer, so the relay stays off");
}

// Whether OpenBeken's settings are ones a readout made: up to release 3.3.0 its
// OpenBeken (drv_autoflash_readout.c) left them behind, with the Wi-Fi and the
// names but no pins. It gave channel 0, its table's relay channel, the start
// value every relay's channel is given: no device's table does, nor OpenBeken.
#define READOUT_CHANNEL 0
static int autoflash_left_by_a_readout(void) {
	if (CFG_GetChannelStartupValue(READOUT_CHANNEL) != -1)
		return 0;
	for (int pin = 0; pin < PLATFORM_GPIO_MAX; pin++) {
		if (g_cfg.pins.roles[pin] != IOR_None)
			return 0;
	}
	return 1;
}

// The device's wiring, from its table. Applied on first boot so the converted
// device switches, meters and lights up straight away; the relay remembers its
// last state across power loss, as the tool sets on every device.
static void Autoflash_ApplyPinTemplate(void) {
	for (int i = 0; i < device->pin_count; i++) {
		const autoflash_pin_t *pin = &device->pins[i];
		PIN_SetPinRoleForPinIndex(pin->pin, pin->role);
		if (pin->channel)
			PIN_SetPinChannelForPinIndex(pin->pin, pin->channel);
	}
	CFG_SetChannelStartupValue(READOUT_CHANNEL, 0);          // no more a readout's
	CFG_SetChannelStartupValue(device->relay_channel, -1);   // -1: restore the last relay state
	ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: applied the %s pin template (%s); relay restores its last state",
				device->name, device->pins_described);
}

// Each start, before OpenBeken uses its settings; each part acts once:
// - settings with no Wi-Fi are new: the stock store's Wi-Fi, the device's names,
//   the meter's calibration and the wiring;
// - settings a readout made: the calibration and the wiring they lack;
// - settings of an earlier stay, Sonoff's firmware having run since: the store's
//   Wi-Fi, the one that firmware was on, and nothing else.
// Any other start - restarted, updated, moved here from ESPHome - changes none.
static int Autoflash_FirstBoot(void) {
	const int fresh = CFG_GetWiFiSSID()[0] == 0;
	const int from_sonoff = !device->leaves_no_settings && autoflash_came_from_sonoff();
	int imported = 0;

	if (fresh || from_sonoff)
		imported = autoflash_import_wifi();
	else
		ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: Wi-Fi already set, skipping");
	if (fresh && imported)
		autoflash_set_names();
	if ((fresh && imported) || autoflash_left_by_a_readout()) {
		device->apply_calibration();
		Autoflash_ApplyPinTemplate();
		CFG_Save_SetupTimer();
	}
	if (from_sonoff) {
		// Saved first: a power cut in between only has the store read again.
		CFG_Save_IfThereArePendingChanges();
		autoflash_take_record();
	}
	return imported;
}

static commandResult_t Cmd_AutoflashImport(const void *context, const char *cmd,
										   const char *args, int cmdFlags) {
	return Autoflash_FirstBoot() >= 0 ? CMD_RES_OK : CMD_RES_ERROR;
}

// Revert to stock: stage a stock-app rt_ota RBL where the STOCK bootloader looks
// for an update, then let it apply on reboot. On a converted device the stock
// bootloader is still in place and reads the table's download slot. The SDK
// picks its partition table from the flash size at runtime; on a 4 MB chip
// that is the 4M table, whose OTA partition is the stock download slot - the
// same Beken SDK map the stock firmware was built on - so OpenBeken's ordinary
// OTA download lands in the right slot. We check that before writing anything:
// on a 2 MB table the slot would be 0x132000, inside the app, and the stock
// bootloader would never see it. The stock EasyFlash store is untouched
// throughout, so the device comes back with its own Wi-Fi, calibration and
// identity.
//     AutoflashRevertToStock http://<tool>/stock_app.rbl
static commandResult_t Cmd_AutoflashRevertToStock(const void *context, const char *cmd,
												  const char *args, int cmdFlags) {
	bk_logic_partition_t *pt = bk_flash_get_info(BK_PARTITION_OTA);
	if (args == NULL || args[0] == 0) {
		ADDLOG_ERROR(LOG_FEATURE_CFG, "AutoflashRevert: give the URL of the stock app .rbl");
		return CMD_RES_NOT_ENOUGH_ARGUMENTS;
	}
	// Two addresses must agree: the SDK partition table (what the flash size
	// selected) and START_ADR_OF_BK_PARTITION_OTA, the constant OpenBeken's own
	// OTA downloader actually writes to (hal_ota.h; the stock build says
	// 0x132000 for BK7238). A build with either wrong would put the stock image
	// where the stock bootloader never looks, so refuse rather than guess.
	if (pt == NULL || pt->partition_start_addr != device->download_slot
		|| START_ADR_OF_BK_PARTITION_OTA != device->download_slot) {
		ADDLOG_ERROR(LOG_FEATURE_CFG, "AutoflashRevert: OTA slot is 0x%x (table) / 0x%x (downloader), not the stock "
					 "download slot 0x%x - refusing",
					 pt ? (unsigned)pt->partition_start_addr : 0u, (unsigned)START_ADR_OF_BK_PARTITION_OTA,
					 (unsigned)device->download_slot);
		return CMD_RES_ERROR;
	}
	ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashRevert: staging stock firmware from %s into 0x%x (%u bytes free); "
				"the stock bootloader applies it on reboot", args,
				(unsigned)pt->partition_start_addr, (unsigned)pt->partition_length);
	OTA_RequestDownloadFromHTTP(args);
	return CMD_RES_OK;
}

// What kind of device this OpenBeken is on, for the conversion tool, which
// cannot tell by its name (every firmware it installs is named the same
// way, and a user may rename it): OK for the table's kind, an error for
// any other. An OpenBeken the tool did not install does not know the
// command at all. Changes nothing.
//     AutoflashKind <kind>
static commandResult_t Cmd_AutoflashKind(const void *context, const char *cmd,
										 const char *args, int cmdFlags) {
	if (args == NULL || args[0] == 0) {
		return CMD_RES_NOT_ENOUGH_ARGUMENTS;
	}
	return strcmp(args, device->kind) == 0 ? CMD_RES_OK : CMD_RES_BAD_ARGUMENT;
}

// Where the meter's calibration came from, for the conversion tool, which
// says in its report whether the factory one was kept: OK for `stock` when
// OpenBeken's calibration is the one the first boot takes from the stock
// store, for `missing` when the store has none, an error otherwise - and for
// either on a device with no meter. Read afresh each time, so it holds after a
// restart, and says so once the device's owner calibrates it themselves.
// Changes nothing.
//     AutoflashCalibration stock
//     AutoflashCalibration missing
static commandResult_t Cmd_AutoflashCalibration(const void *context, const char *cmd,
												const char *args, int cmdFlags) {
	if (args == NULL || args[0] == 0) {
		return CMD_RES_NOT_ENOUGH_ARGUMENTS;
	}
	int wanted = strcmp(args, "stock") == 0 ? 1 : strcmp(args, "missing") == 0 ? -1 : 0;
	if (!wanted) {
		return CMD_RES_BAD_ARGUMENT;
	}
	if (device->calibration_is_stock == NULL) {
		return CMD_RES_ERROR;
	}
	return device->calibration_is_stock() == wanted ? CMD_RES_OK : CMD_RES_ERROR;
}

// One entry point, called once from Main_Init (user_main.c) right after
// CFG_InitAndLoad() so imported creds are in place before the Wi-Fi connect.
// Registers the commands too; the import is a safe no-op once Wi-Fi is set.
void Autoflash_Init(void) {
	//cmddetail:{"name":"AutoflashImportWiFi","args":"",
	//cmddetail:"descr":"Import Wi-Fi SSID/pass, and on a first import the meter calibration and wiring, from the stock EF40 store.",
	//cmddetail:"fn":"Cmd_AutoflashImport","file":"driver/drv_autoflash.c","requires":""}
	CMD_RegisterCommand("AutoflashImportWiFi", Cmd_AutoflashImport, NULL);
	//cmddetail:{"name":"AutoflashRevertToStock","args":"[URL of stock app .rbl]",
	//cmddetail:"descr":"Stage a stock app RBL in the stock bootloader's download slot and reboot into it.",
	//cmddetail:"fn":"Cmd_AutoflashRevertToStock","file":"driver/drv_autoflash.c","requires":""}
	CMD_RegisterCommand("AutoflashRevertToStock", Cmd_AutoflashRevertToStock, NULL);
	//cmddetail:{"name":"AutoflashKind","args":"[kind]",
	//cmddetail:"descr":"OK when this OpenBeken is on the given kind of device, for the conversion tool.",
	//cmddetail:"fn":"Cmd_AutoflashKind","file":"driver/drv_autoflash.c","requires":""}
	CMD_RegisterCommand("AutoflashKind", Cmd_AutoflashKind, NULL);
	//cmddetail:{"name":"AutoflashCalibration","args":"[stock|missing]",
	//cmddetail:"descr":"OK when the meter's calibration is the stock store's (stock), or the store has none (missing), for the conversion tool.",
	//cmddetail:"fn":"Cmd_AutoflashCalibration","file":"driver/drv_autoflash.c","requires":""}
	CMD_RegisterCommand("AutoflashCalibration", Cmd_AutoflashCalibration, NULL);
	if (device->leaves_no_settings) {
		// OpenBeken saves its settings only while this count is above 0.
		CFG_SetDefaultConfig();
		g_cfg_pendingChanges = -0x40000000;
	}
	Autoflash_FirstBoot();
	autoflash_start_relay();
}
