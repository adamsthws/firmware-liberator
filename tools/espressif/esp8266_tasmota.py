"""What a conversion step that has Tasmota update itself on an ESP8266
must respect: option A's lite to full, and the way back through Tasmota's own
update.

Tasmota's update from a URL (`Upgrade`) stages the new image in the flash
between the app it runs and its settings, from the settings down
(upgrade_span), and the sector its quick-power-cycle counter uses is always
inside that: Tasmota's own flash map (tasmota_support/settings.ino,
"Next 32k is overwritten by OTA") puts it at SETTINGS_LOCATION - CFG_ROTATES,
0xF3000 on 1 MB. A boot it counts writes there as it starts, and at
POWER_CYCLE_TIME seconds of uptime UpdateQuickPowerCycle(false) erases the
sector. Once an update has succeeded, Tasmota restarts into eboot's copy
some 4 s later (restart_flag = 5). An update whose staging has passed
0xF3000 when the erase comes, before that restart, loses that sector of its
image, and eboot copies the damage over the app
(docs/espressif-research.md). Neither 16.0.0 nor the development branch
waits for it.
"""

from __future__ import annotations

# Tasmota's POWER_CYCLE_TIME, the uptime in seconds at which it erases the
# counter's sector: tasmota/include/tasmota.h line 216 (16.0.0, and
# development at 66adc85b), "if (POWER_CYCLE_TIME == TasmotaGlobal.uptime)
# UpdateQuickPowerCycle(false)" in tasmota_support/support_tasmota.ino
# (line 1136 in 16.0.0), UpdateQuickPowerCycle at settings.ino line 240.
TASMOTA_POWER_CYCLE_TIME = 8
# The UptimeSec Tasmota reports (its STATUS and STATE answers) from which an
# update may start. That is not the counter the erase waits on: once NTP
# has set the clock it is utc_time - restart_time (UpTime(),
# tasmota_support/support_rtc.ino lines 231-237 and 439 in 16.0.0), wall
# time, while TasmotaGlobal.uptime counts its once-a-second ticks, and
# SetNextTimeInterval drops the ticks a busy loop missed (tasmota.ino line
# 866). So UptimeSec can run ahead of the erase by however many ticks were
# lost, which the source does not bound. 30 s is the wait of the run whose
# update came through whole (docs/espressif-research.md): it holds unless
# more than 21 ticks are lost before the erase, at boot, when the loop is
# not yet busy.
#
# The route turns the erase off besides (SetOption65 in lite's settings
# record, tasmota_settings.no_power_cycle_reset), which removes the race at
# its cause; the wait stays as the safety net for a lite that did not start
# on that record - one whose settings the person changed, or that took
# another's from the flash - and costs a run some 20 s at most.
# Until arendst/Tasmota#25369 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25369_power_cycle_erase.py
UPDATE_EARLIEST_UPTIMESEC = 30


def update_wait(uptimesec: float) -> float:
    """The seconds still to wait before a Tasmota update may start, its
    UptimeSec as Tasmota reports it being `uptimesec`: 0 once its
    quick-power-cycle erase, which lies where the update is staged, has
    passed."""
    return max(0.0, UPDATE_EARLIEST_UPTIMESEC - uptimesec)


# Tasmota's update from a URL on a 1 MB ESP8266, which L2 sends the installer
# and W2 the full build through: Arduino's Updater (core 2.7.4's Updater.cpp
# lines 120-143) stages an image of the size the server gives so that it
# ends at _FS_start, and refuses one that would start before the running
# app's end, each rounded up to a sector; ESP8266HTTPUpdate refuses one longer
# than the free sketch space first (Esp.cpp line 616), the same room. The 1 MB
# link has no file system: _FS_start is its settings' sector. An upload to its
# web page is staged from the app's end up instead, and refused a sector
# sooner. docs/espressif-research.md, "Room for an update of Tasmota (ESP8266)".
UPGRADE_END = 0xFB000
UPGRADE_ROUND = 0x1000


def rounded(size: int) -> int:
    return -(-size // UPGRADE_ROUND) * UPGRADE_ROUND


def upgrade_span(size: int) -> tuple[int, int]:
    """Where an update of `size` bytes that Tasmota fetches from a URL is
    staged, (start, end): the sectors it takes, up to UPGRADE_END, whatever
    the size of the app that runs."""
    return UPGRADE_END - rounded(size), UPGRADE_END


def upgrade_room(app_size: int) -> int:
    """The most bytes such an update may be on a Tasmota whose image (eboot's
    sector, then the app) is `app_size` bytes, none of it staged over the app
    that runs: negative where the app leaves none."""
    return UPGRADE_END - rounded(app_size)
