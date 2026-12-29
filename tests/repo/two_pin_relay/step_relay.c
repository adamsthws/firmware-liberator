/*
 * The steps OpenBeken's driver works a relay two pins drive in
 * (tools/beken/openbeken/autoflash_relay.h), run on made-up calls for
 * tests/repo/test_two_pin_relay.py:
 *
 *     step_relay < CALLS
 *
 * CALLS are lines of a call each: its time (ms), and whether the relay is
 * wanted on.  For each, a line: the pull-in pin's level and the hold pin's.
 * First of all a line of how often it is called and the least a step lasts.
 */
#include <stdio.h>

#include "autoflash_relay.h"

int main(void)
{
    static autoflash_relay_t relay;
    unsigned now;
    int wanted;
    printf("%d %d\n", AUTOFLASH_RELAY_STEP_MS, AUTOFLASH_RELAY_STEP_LEAST_MS);
    while (scanf("%u %d", &now, &wanted) == 2) {
        const autoflash_relay_pins_t pins = autoflash_relay_step(&relay, wanted, now);
        printf("%d %d\n", pins.pull_in, pins.hold);
    }
    return 0;
}
