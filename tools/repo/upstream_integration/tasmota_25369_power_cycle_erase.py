"""On an ESP8266, Tasmota's quick-power-cycle reset, 8 s after a counted
boot, spoilt an update that had just finished: the device did not start
again.

Meanwhile every upload of an update to Tasmota on an ESP8266 waits for an
uptime past that reset (until_update_safe)."""

PULL = 25369
WHERE = ("tools/espressif/esp8266_tasmota.py", "tools/autoflash/routes/esp8266/tasmota.py",
         "tools/autoflash/routes/esp8266/sonoff.py")
THEN = ("Weigh dropping the wait before an upload (`until_update_safe`, `SAFE_WITHIN`, `update_wait`, "
        "`UPDATE_EARLIEST_UPTIMESEC`) where the Tasmota sent to has the fix: one this tool installed at the "
        "pinned release. A device converted by an earlier release, or with a Tasmota of its owner's, still has "
        "the bug. Correct the last sentence of its row in `docs/upstream-contributions.md`.")
