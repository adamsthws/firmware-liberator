// The Sonoff Orb Socket, WS01TPF-E (BK7238), for the conversion tool's
// OpenBeken driver (tools/beken/openbeken/drv_autoflash.c): where its stock
// store and download slot sit, its wiring and its meter's calibration. It is
// the S61's table with its names changed, held to it by
// tests/repo/test_firmware_pins.py: a fix to one is made to both.

#include "../new_common.h"
#include "../new_cfg.h"
#include "../new_pins.h"
#include "../logging/logging.h"
#include "drv_autoflash.h"

// Its energy meter is a BL0937 (pulse CF/CF1), on the S61's pins and read by
// the S61's driver (devices/sonoff-ws01tpf-e/research.md). The stock factory
// calibration lives in EF40 `elecCalibCoef` (80 B): a u32 magic, a flag byte,
// then three 24-byte records in the order current, voltage, power, each
// starting with three int32 a, b, c. Reverse-engineered from the stock
// firmware's bl0937b driver (devices/sonoff-s61/research.md): it first forms the
// HLW8012-datasheet nominal value from the pulse frequency f (Hz),
//
//     I_nom = f * 1.1 * 1000 / 94638          (1 mOhm shunt)
//     V_nom = f * 1.1 * 2040 / 15397          (2040:1 divider)
//     P_nom = f * 1.21 * 2040 * 1000 / 1721506
//
// then applies the factory trim  x = a*x^2/1e7 + b*x/1e6 + c/1e6  (the same
// CoolKit quadratic as the S60). OpenBeken's BL0937 driver also measures f
// (it counts falling edges per second) and scales it as real = f * cal, so for
// the linear trim every S61 seen uses (a = c = 0) the OpenBeken calibration is
// simply  cal = K_nom * b / 1e6.  A non-zero a or c has no OpenBeken
// equivalent; b is then still used, and the log says so.
#define WS01_K_CURRENT (1.1 * 1000.0 / 94638.0)
#define WS01_K_VOLTAGE (1.1 * 2040.0 / 15397.0)
#define WS01_K_POWER   (1.21 * 2040.0 * 1000.0 / 1721506.0)
#define WS01_RATED_POWER_W 3840.0f   // 16 A device, as Sonoff rates it (the OpenBeken default PowerMax is 3680)

typedef struct { int32_t a, b, c; } ws01_cal_rec_t;

static int ws01_read_stock_calibration(ws01_cal_rec_t rec[3]) {
	uint8_t coef[80];
	int n = Autoflash_ReadStockBlob("elecCalibCoef", coef, sizeof(coef));
	if (n < 8 + 3 * 24)
		return 0;
	for (int i = 0; i < 3; i++)
		memcpy(&rec[i], coef + 8 + 24 * i, sizeof(ws01_cal_rec_t));
	return 1;
}

static float ws01_cal(const char *what, double k, const ws01_cal_rec_t *r, int say) {
	if (say && (r->a || r->c))
		ADDLOG_WARN(LOG_FEATURE_CFG, "AutoflashImport: %s trim is quadratic (a=%d c=%d); using the linear term only",
					what, (int)r->a, (int)r->c);
	return (float)(k * (double)r->b / 1e6);
}

// The stock store's calibration as OpenBeken's current, voltage and power
// settings: 1 when it holds a valid one, else 0 (and why, when `say`).
static int ws01_stock_calibration(float cal[3], int say) {
	ws01_cal_rec_t rec[3];
	if (!ws01_read_stock_calibration(rec)) {
		if (say)
			ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: no stock elecCalibCoef; OpenBeken's BL0937 defaults stay");
		return 0;
	}
	if (rec[0].b <= 0 || rec[1].b <= 0 || rec[2].b <= 0) {
		if (say)
			ADDLOG_WARN(LOG_FEATURE_CFG, "AutoflashImport: stock calibration looks invalid (b=%d/%d/%d); not applied",
						(int)rec[0].b, (int)rec[1].b, (int)rec[2].b);
		return 0;
	}
	cal[0] = ws01_cal("current", WS01_K_CURRENT, &rec[0], say);
	cal[1] = ws01_cal("voltage", WS01_K_VOLTAGE, &rec[1], say);
	cal[2] = ws01_cal("power", WS01_K_POWER, &rec[2], say);
	if (say)
		ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: stock BL0937 factory trim b=%d/%d/%d (I/V/P)",
					(int)rec[0].b, (int)rec[1].b, (int)rec[2].b);
	return 1;
}

static const int ws01_cal_settings[3] = {CFG_OBK_CURRENT, CFG_OBK_VOLTAGE, CFG_OBK_POWER};

// Carry the factory meter calibration into OpenBeken (first boot only).
static int ws01_apply_stock_calibration(void) {
	float cal[3];
	if (!ws01_stock_calibration(cal, 1))
		return 0;
	for (int i = 0; i < 3; i++)
		CFG_SetPowerMeasurementCalibrationFloat(ws01_cal_settings[i], cal[i]);
	CFG_SetPowerMeasurementCalibrationFloat(CFG_OBK_POWER_MAX, WS01_RATED_POWER_W);
	ADDLOG_INFO(LOG_FEATURE_CFG, "AutoflashImport: OpenBeken cal I=%.6f V=%.6f P=%.6f, PowerMax %d W",
				cal[0], cal[1], cal[2], (int)WS01_RATED_POWER_W);
	return 1;
}

// Whether OpenBeken's calibration is the one the first boot sets from the
// stock store, worked out again the same way (AutoflashCalibration).
static int ws01_calibration_is_stock(void) {
	float cal[3];
	if (!ws01_stock_calibration(cal, 0))
		return -1;
	for (int i = 0; i < 3; i++)
		if (CFG_GetPowerMeasurementCalibrationFloat(ws01_cal_settings[i], 0.0f) != cal[i])
			return 0;
	return 1;
}

// Its wiring, read from Sonoff's own firmware for it, 1.0.4, and each pin
// confirmed by running that firmware in the emulator
// (devices/sonoff-ws01tpf-e/research.md): the S61's, pin for pin. Nobody has
// checked them on a real one.
static const autoflash_pin_t ws01_pins[] = {
	{26, IOR_Relay, 1},
	{9, IOR_Button_ToggleAll, 1},
	{0, IOR_LED_n, 1},
	{1, IOR_LED_WIFI_n, 2},
	{8, IOR_BL0937_CF, 0},
	{6, IOR_BL0937_CF1, 0},
	{24, IOR_BL0937_SEL, 0},
};

const autoflash_device_t autoflash_device = {
	.kind = "sonoff-ws01tpf-e",
	.stock_model = "SN-BK7238-WS01-01",
	.name = "WS01",
	.store_start = 0x3e0000,
	.store_end = 0x3ec000,
	.download_slot = 0x286000,
	.pins = ws01_pins,
	.pin_count = sizeof(ws01_pins) / sizeof(ws01_pins[0]),
	.pins_described = "Rel P26, Btn P9, LED P0, WifiLED P1, BL0937 CF P8 CF1 P6 SEL P24",
	.relay_channel = 1,
	.apply_calibration = ws01_apply_stock_calibration,
	.calibration_is_stock = ws01_calibration_is_stock,
};
