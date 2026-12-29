// A relay whose coil two pins drive, one that pulls it in and one that holds
// it, worked in the steps of Sonoff's own outlet driver (the device's page says
// how they were found): the pull-in pin; a step later the hold pin too; a step
// after that the hold pin alone, for as long as the relay is on; and both off
// at once. drv_autoflash.c calls it on a timer and puts the pins as it says.
// Nothing of OpenBeken's is in it, so tests/repo/two_pin_relay/ runs it on any
// computer.
#ifndef __AUTOFLASH_RELAY_H__
#define __AUTOFLASH_RELAY_H__

#include <stdint.h>

// How often Sonoff's driver takes a step, and so how often this is called.
#define AUTOFLASH_RELAY_STEP_MS 30
// The least a step lasts. Held up by something else, the timer's calls then
// come all together: taken as steps, they would end a pull-in before the relay
// had moved (some 10 ms), and leave it off with the hold pin on.
#define AUTOFLASH_RELAY_STEP_LEAST_MS 20

typedef struct {
	int on;           // as the pins were last put
	int step;         // 1: pulled in; 2: held too; 0: none under way
	uint32_t since;   // when that step began (ms)
} autoflash_relay_t;

typedef struct {
	int pull_in;
	int hold;
} autoflash_relay_pins_t;

// The levels both pins are to have now, at `now` (ms), the relay `wanted` on or
// off. A step under way is finished before `wanted` is looked at again, so the
// pull-in pin is on for two steps and no longer, whatever is asked meanwhile.
static inline autoflash_relay_pins_t autoflash_relay_step(autoflash_relay_t *relay, int wanted, uint32_t now) {
	if (relay->step) {
		if (now - relay->since >= AUTOFLASH_RELAY_STEP_LEAST_MS) {
			relay->step = relay->step == 1 ? 2 : 0;
			relay->since = now;
		}
	} else if (!wanted != !relay->on) {
		relay->on = !!wanted;
		relay->step = relay->on;
		relay->since = now;
	}
	autoflash_relay_pins_t pins = {relay->step != 0, relay->on && relay->step != 1};
	return pins;
}

#endif
