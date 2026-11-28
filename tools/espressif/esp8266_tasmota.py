"""What a conversion step that has Tasmota update itself on an ESP8266
must respect: option A's lite to full, and the way back through Tasmota's own
update.

Tasmota's update stages the new image in the flash below its settings, up
to the last of them, and the sector its quick-power-cycle counter uses is
inside that area: Tasmota's own flash map (tasmota_support/settings.ino,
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
UPDATE_EARLIEST_UPTIMESEC = 30


def update_wait(uptimesec: float) -> float:
    """The seconds still to wait before a Tasmota update may start, its
    UptimeSec as Tasmota reports it being `uptimesec`: 0 once its
    quick-power-cycle erase, which lies where the update is staged, has
    passed."""
    return max(0.0, UPDATE_EARLIEST_UPTIMESEC - uptimesec)
