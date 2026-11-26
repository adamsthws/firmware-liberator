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
// The EF40 reader (the KV40 node format, its CRC, the windowed scan, the
// wifi-ssid/wifi-pass keys) is eWeLink's on any Beken device, from the same
// firmware tree; the rest is the tool's. What is one device's own - where its
// store and download slot sit, its wiring, its meter's calibration, its kind -
// is in its table (drv_autoflash.h), in devices/<device>/, built in beside this.
//
// Started once from platform init: Autoflash_Init().

#include "../new_common.h"
#include "../new_cfg.h"
#include "../new_pins.h"
#include "../logging/logging.h"
#include "../cmnds/cmd_public.h"
#include "../hal/hal_ota.h"
#include "../hal/hal_wifi.h"
#include "BkDriverFlash.h"
#include "drv_autoflash.h"

// Raw flash read, BK7231/BK7238 HAL (hal/bk7231/hal_flashConfig_bk7231.c).
extern int beken_hal_flash_read(const unsigned int addr, void *dst, const unsigned int size);

// The device this build is for (drv_autoflash.h).
static const autoflash_device_t *const device = &autoflash_device;

// EF40 "app" key-value store: scanned between the table's store_start and
// store_end for the keys we want. Values are stored verbatim (plaintext) on a
// provisioned device; tools/beken/ef40.py reads the same format.
#define EF40_SCAN_CHUNK     0x1000      // 4 KiB read window
#define EF40_SCAN_OVERLAP   0x80        // keep a node from straddling two windows
#define EF40_MAX_VALUE      128

// One node: "KV40" | len u32 | crc32 u32 | name_len u8 + 0xff*3 | value_len u32
//           | name | value | trailer. crc32 (zlib/reflected, poly 0xEDB88320)
// covers the bytes from the name_len field through the end of the value.
#define KV40_HDR            20
#define KV40_OFS_NAMELEN    12
#define KV40_OFS_VALUELEN   16

// zlib's CRC-32, a nibble at a time: `crc` carried from one piece to the
// next, 0xffffffff to begin with, inverted at the end.
static uint32_t crc32_update(uint32_t crc, const uint8_t *p, int len) {
	static const uint32_t nibble[16] = {
		0x00000000, 0x1DB71064, 0x3B6E20C8, 0x26D930AC, 0x76DC4190, 0x6B6B51F4, 0x4DB26158, 0x5005713C,
		0xEDB88320, 0xF00F9344, 0xD6D6A3E8, 0xCB61B38C, 0x9B64C2B0, 0x86D3D2D4, 0xA00AE278, 0xBDBDF21C,
	};
	for (int i = 0; i < len; i++) {
		crc ^= p[i];
		crc = (crc >> 4) ^ nibble[crc & 15];
		crc = (crc >> 4) ^ nibble[crc & 15];
	}
	return crc;
}

static uint32_t ef40_crc32(const uint8_t *p, int len) {
	return ~crc32_update(0xffffffff, p, len);
}

// Find the last valid value for `key` in `buf` (a window of the store). Returns
// the value length (<= outMax-1, NUL-terminated into out) or -1 if not present.
static int ef40_find_in_window(const uint8_t *buf, int buflen,
							   const char *key, char *out, int outMax) {
	int keyLen = (int)strlen(key);
	int found = -1;
	for (int i = 0; i + KV40_HDR <= buflen - 4; i++) {
		if (buf[i] != 'K' || buf[i+1] != 'V' || buf[i+2] != '4' || buf[i+3] != '0')
			continue;
		int nameLen = buf[i + KV40_OFS_NAMELEN];
		uint32_t valueLen;
		memcpy(&valueLen, buf + i + KV40_OFS_VALUELEN, 4);
		if (nameLen != keyLen || valueLen == 0 || valueLen >= EF40_MAX_VALUE)
			continue;
		int nameOfs = i + KV40_HDR;
		int valueOfs = nameOfs + nameLen;
		if (valueOfs + (int)valueLen > buflen)
			continue;                         // straddles the window; next window has it
		if (memcmp(buf + nameOfs, key, keyLen) != 0)
			continue;
		uint32_t stored;
		memcpy(&stored, buf + i + 8, 4);
		if (ef40_crc32(buf + i + KV40_OFS_NAMELEN,
					   (valueOfs + valueLen) - (i + KV40_OFS_NAMELEN)) != stored)
			continue;
		int n = (int)valueLen;
		if (n > outMax - 1) n = outMax - 1;
		memcpy(out, buf + valueOfs, n);
		out[n] = 0;
		found = n;                            // keep scanning: last write wins
	}
	return found;
}

// Read the EF40 app store in overlapping windows and return the newest value for
// `key`. Returns length or -1. Scanning windows keeps RAM use to one chunk.
static int ef40_read_key(const char *key, char *out, int outMax) {
	static uint8_t win[EF40_SCAN_CHUNK];
	int best = -1;
	char tmp[EF40_MAX_VALUE];
	for (uint32_t addr = device->store_start; addr < device->store_end;
		 addr += EF40_SCAN_CHUNK - EF40_SCAN_OVERLAP) {
		uint32_t want = EF40_SCAN_CHUNK;
		if (addr + want > device->store_end) want = device->store_end - addr;
		if (beken_hal_flash_read(addr, win, want) != 0)
			continue;
		int n = ef40_find_in_window(win, (int)want, key, tmp, sizeof(tmp));
		if (n >= 0) {                         // a later window holds a newer write
			best = n;
			if (n > outMax - 1) n = outMax - 1;
			memcpy(out, tmp, n);
			out[n] = 0;
		}
	}
	return best;
}

// The import itself. Safe to call repeatedly: it only acts when OpenBeken has no
// Wi-Fi SSID yet, so a provisioned device is never disturbed.
int Autoflash_ImportStockWiFi(void) {
	char ssid[EF40_MAX_VALUE];
	char pass[EF40_MAX_VALUE];

	if (CFG_GetWiFiSSID()[0] != 0) {
		ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: Wi-Fi already set, skipping");
		return 0;
	}
	if (ef40_read_key("wifi-ssid", ssid, sizeof(ssid)) <= 0) {
		ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: no stock wifi-ssid in EF40 (unprovisioned?)");
		return 0;
	}
	if (ef40_read_key("wifi-pass", pass, sizeof(pass)) < 0)
		pass[0] = 0;                          // open network: SSID without a pass is valid

	CFG_SetWiFiSSID(ssid);
	CFG_SetWiFiPass(pass);
	CFG_Save_SetupTimer();                    // persist shortly; Wi-Fi joins on next connect
	ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: imported stock Wi-Fi SSID '%s' (%d-char pass)",
				ssid, (int)strlen(pass));
	return 1;
}

// Read a binary EF40 value (e.g. elecCalibCoef) into out, returns its length or -1.
int Autoflash_ReadStockBlob(const char *key, uint8_t *out, int outMax) {
	static uint8_t win[EF40_SCAN_CHUNK];
	char tmp[EF40_MAX_VALUE];
	int best = -1;
	int keyLen = (int)strlen(key);
	for (uint32_t addr = device->store_start; addr < device->store_end;
		 addr += EF40_SCAN_CHUNK - EF40_SCAN_OVERLAP) {
		uint32_t want = EF40_SCAN_CHUNK;
		if (addr + want > device->store_end) want = device->store_end - addr;
		if (beken_hal_flash_read(addr, win, want) != 0)
			continue;
		// inline scan that keeps the raw value length (ef40_find_in_window
		// NUL-terminates, which is wrong for binary blobs with embedded zeros)
		for (int i = 0; i + KV40_HDR <= (int)want - 4; i++) {
			if (win[i] != 'K' || win[i+1] != 'V' || win[i+2] != '4' || win[i+3] != '0')
				continue;
			int nameLen = win[i + KV40_OFS_NAMELEN];
			uint32_t valueLen;
			memcpy(&valueLen, win + i + KV40_OFS_VALUELEN, 4);
			if (nameLen != keyLen || valueLen == 0 || valueLen >= EF40_MAX_VALUE)
				continue;
			int nameOfs = i + KV40_HDR, valueOfs = nameOfs + nameLen;
			if (valueOfs + (int)valueLen > (int)want)
				continue;
			if (memcmp(win + nameOfs, key, keyLen) != 0)
				continue;
			uint32_t stored;
			memcpy(&stored, win + i + 8, 4);
			if (ef40_crc32(win + i + KV40_OFS_NAMELEN,
						   (valueOfs + valueLen) - (i + KV40_OFS_NAMELEN)) != stored)
				continue;
			int n = (int)valueLen;
			if (n > outMax) n = outMax;
			memcpy(out, win + valueOfs, n);
			best = n;
			(void)tmp;
		}
	}
	return best;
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
	CFG_SetChannelStartupValue(device->relay_channel, -1);   // -1: restore the last relay state
	autoflash_set_names();
	ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: applied the %s pin template (%s); relay restores its last state",
				device->name, device->pins_described);
}

// First boot after conversion: creds, then - only when they were just imported,
// so a user's later changes are never overwritten - the meter calibration and
// the device's wiring.
static int Autoflash_FirstBoot(void) {
	int imported = Autoflash_ImportStockWiFi();
	if (imported > 0) {
		device->apply_calibration();
		Autoflash_ApplyPinTemplate();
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
	Autoflash_FirstBoot();
}
