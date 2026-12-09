"""What a conversion step that has Tasmota update itself on an ESP8266
must respect: option A's lite to full, and the way back through Tasmota's own
update.

Tasmota's update stages the new image in the flash between the app it runs
and its settings - `Upgrade` from the settings down, an upload to its web
page from the app's end up (upload_room) - and the sector its
quick-power-cycle counter uses is inside that area: Tasmota's own flash map (tasmota_support/settings.ino,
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


# Tasmota's web upload on a 1 MB ESP8266, which L2 sends the installer and W2
# the full build through: Update.begin((getFreeSketchSpace() - 0x1000) &
# ~0xFFF) (tasmota/tasmota_xdrv_driver/xdrv_01_9_webserver.ino line 3681 in
# 16.0.0), so Arduino's Updater (core 2.7.4's Updater.cpp lines 120-143,
# Esp.cpp line 616) stages it from a sector past the running app's end,
# rounded up to a sector (UPLOAD_ROUND), up to _FS_start (UPLOAD_END), and
# refuses an upload longer than that ("Not enough space"). The 1 MB link
# has no file system: _FS_start is its settings' sector. `Upgrade` stages
# top-down instead, ending at UPLOAD_END. docs/espressif-research.md, "Room
# for an upload to Tasmota (ESP8266)".
UPLOAD_END = 0xFB000
UPLOAD_GAP = 0x1000
UPLOAD_ROUND = 0x1000


def upload_span(app_size: int, upload_size: int) -> tuple[int, int]:
    """Where an upload of `upload_size` bytes to the web page of a Tasmota
    whose image (eboot's sector, then the app) is `app_size` bytes is
    staged, (start, end): from UPLOAD_GAP past the app's end, rounded up to
    UPLOAD_ROUND, over the sectors it takes. Tasmota refuses it where `end`
    is past UPLOAD_END (upload_room)."""
    start = -(-app_size // UPLOAD_ROUND) * UPLOAD_ROUND + UPLOAD_GAP
    return start, start + -(-upload_size // UPLOAD_ROUND) * UPLOAD_ROUND


def upload_room(app_size: int) -> int:
    """The most bytes an upload to the web page of a Tasmota whose image
    (eboot's sector, then the app) is `app_size` bytes may be, staged where
    upload_span says: negative where the app leaves none."""
    return UPLOAD_END - upload_span(app_size, 0)[0]
