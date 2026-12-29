// What drv_autoflash.c needs to know of the device it runs on: one table per
// device, in the device's own file (devices/<device>/drv_autoflash_<device>.c), which
// a build of OpenBeken carries beside the driver.
#ifndef __DRV_AUTOFLASH_H__
#define __DRV_AUTOFLASH_H__

#include "../new_common.h"

// A pin's role, and its channel: 0 leaves the pin's channel as it is.
typedef struct {
	int pin;
	int role;
	int channel;
} autoflash_pin_t;

// The two pins of a relay whose coil two drive (autoflash_relay.h), both high
// when on.
typedef struct {
	int pull_in;
	int hold;
} autoflash_two_pin_relay_t;

typedef struct {
	const char *kind;          // the tool's key for it (tools/autoflash/kinds.py), for AutoflashKind
	const char *stock_model;   // what its stock firmware calls itself, as kinds.py's stock_model has it
	const char *name;          // as the log names it
	uint32_t download_slot;    // where the stock bootloader looks for an update, as the 4 MB table lays it out
	// Its wiring, applied on first boot, as the log describes it; and the
	// relay's channel, which restores its last state across power loss.
	const autoflash_pin_t *pins;
	int pin_count;
	const char *pins_described;
	int relay_channel;
	// The relay's two pins, where two drive its coil: the driver drives both
	// itself, so neither is in `pins`. NULL where one pin with the relay's role
	// does.
	const autoflash_two_pin_relay_t *two_pin_relay;
	// Its meter's factory calibration, from the stock store into OpenBeken's
	// config (first boot only): 1 when applied.
	int (*apply_calibration)(void);
	// Whether OpenBeken's meter calibration is what apply_calibration takes
	// from the stock store now, for AutoflashCalibration: 1 it is, 0 it is
	// not, -1 the store has none. NULL for a device with no meter.
	int (*calibration_is_stock)(void);
	// Set for the readout's build alone: every start is on settings made anew,
	// and those are never saved, so any of an earlier stay on OpenBeken neither
	// act nor change. Where there are none, OpenBeken itself saves empty ones
	// before the driver starts, which its next build takes for new.
	int leaves_no_settings;
} autoflash_device_t;

// The device this build is for, the one table its device's file defines. To
// choose among several at run time - by the stock store's model, against
// stock_model - each device's file would name its own and the driver would
// take one from a list of them; the table itself stays as it is.
extern const autoflash_device_t autoflash_device;

// The value of `key` as the stock firmware finds it in its store (ef40.h), raw
// (a binary value may hold zeros), as much as fits: its whole length, or -1
// when there is none.
int Autoflash_ReadStockBlob(const char *key, uint8_t *out, int outMax);

#endif
