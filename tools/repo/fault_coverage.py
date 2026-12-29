"""The fault suites' situations and reasons for tools/repo/suite_coverage.py: a
situation is a kind of fault, or a way a readout ends, tried in a cell - a
conversion and a readout on each chip family's suite, as the attended
scenarios are. Their tables say which cells a situation cannot be tried in
(NOT_EVERYWHERE, NOT_IN) and which it is not yet (NOT_YET), with why. A cell
says nothing of the moments in a step a fault is tried at: those never there on a
route, as during a write it never makes, a suite leaves out itself, with why
(tools/espressif/emulator/fault_suite.py NEVER_MADE).
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from tools.repo.fault_points import CHANGED, END_CHECK_STEP, SETTINGS_FAULTS, SETTINGS_POINTS
from tools.repo.suite_coverage import Cell, Suite

TASMOTA = "an S61 runs no Tasmota"
# What only an ESP32's Tasmota has: its safeboot, and Berry.
SAFEBOOT = "only an ESP32's Tasmota has a safeboot (an S20's has none), and an S61 runs no Tasmota"
BERRY = "only an ESP32's Tasmota runs Berry (an S20's has none), and an S61 runs no Tasmota"
WRITES_THROUGH = "the helper's writes through its own network: a readout writes nothing through it"
STALE = "a stale record of a run, where a later run's helper finds it: a readout carries no run on"
SETTINGS = ("the read of Sonoff's settings a conversion carries across (sonoff_kept.py): a readout carries none, and "
            "leaves the device on Sonoff's firmware with its own")
FIRST_STAGE = "a readout of a device off Sonoff's firmware reads its first stage alone, sending it nothing"


def named(fault: str, arg: Any) -> str:
    """A fault as a situation is named by it, and by the kind of it its
    argument names where that is a word (cancel-new, none-mixed): not a length,
    a release (legacy's), or a fault's own length (double's outage-30)."""
    if not isinstance(arg, str) or arg.startswith("v"):
        return fault
    return f"{fault}-{re.sub(r'-[0-9]+$', '', arg)}"


NOT_EVERYWHERE: dict[str, tuple[tuple[str, ...], str]] = {
    **{f"none-{ending}": (("readout",), "a readout ending without the device read whole: a conversion has none")
       for ending in ("alike", "enough", "many", "mixed", "first-stage", "unattended")},
    "cancel-switch": (("conversion",), "the other firmware chosen after Ctrl-C twice: a readout chooses none"),
    "ctrlc-countdown": (("conversion",), "Ctrl-C at the countdown a Ctrl-C is asked about at: a readout asks at its "
                                         "next question, never at a stage's end, and an unattended one - the fault "
                                         "suites' - asks none; the attended suite tries a readout's "
                                         "(readout-stopped-at-question-ctrl-c)"),
    "legacy": (("conversion",), "an earlier release's unfinished run taken up: a readout is never offered back to "
                                "finish (readout.py)"),
    "blips": (("conversion",), "the helper's writes riding out the network by themselves: it writes nothing in a "
                               "readout, which only reads through it (readout_espressif, readout_esp8266)"),
    "lossy-phase": (("conversion",), "as blips"),
    "badimage-restart": (("conversion", "beken"), "the run restarting the device to send a refused image afresh, "
                                                  "past its own sends (runner.GO_BACK_LIMIT): no Espressif step is "
                                                  "sent back to (errors.GoBack) - the helper refuses a spoilt block "
                                                  "or copy of itself at once and is sent it again (S1, I1), and an "
                                                  "image Tasmota's safeboot or ESPHome's update refuses is sent "
                                                  "again within the run, the safeboot restarted first "
                                                  "(resend.until_taken: F2, L2, X3); no ESP8266 step is sent back "
                                                  "to either, its installer refusing a spoilt block at once (W1, I1, "
                                                  "R1) and Sonoff's updater an installer whose digest is not the "
                                                  "update's (B2) - and a readout's refused reader ends it on every "
                                                  "family, the device on Sonoff's firmware; the next sends it again "
                                                  "(badimage-once)"),
    **{f"ownupdate-{given_up}": (("conversion", "esp8266"),
                                 "Tasmota's own update from this computer given up, its update address left as it "
                                 "was: only an ESP8266's Tasmota is sent an image so (own_update.py) - an ESP32's "
                                 "takes one through its safeboot, and an S61 runs no Tasmota; and a readout sends a "
                                 "Tasmota nothing")
       for given_up in ("spoilt", "unreachable", "stopped")},
    **{f"end-check-{fault}": (("conversion",), "the end-of-run check of the relay: a readout makes none")
       for fault in ("outage", "deviceoff")},
    **{f"settings-{fault}": (("conversion",), SETTINGS)
       for fault in {named(*fault) for fault in SETTINGS_FAULTS} | {CHANGED}},
    "bootloop-fallback": (("conversion", "espressif"), f"Tasmota's boot loop falling back to its safeboot: {SAFEBOOT}; "
                                                       f"{FIRST_STAGE}"),
    "lostapp-factory": (("conversion", "espressif"), f"Tasmota's own safeboot: {SAFEBOOT}; {FIRST_STAGE}"),
    "lostapp-switched": (("conversion", "espressif"), "as lostapp-factory"),
    "notemplate-generic": (("conversion",), f"a Tasmota without its template, found as such (\"untemplated\"): "
                                            f"{FIRST_STAGE}"),
    "nohook-cut": (("conversion", "espressif"), f"F4's Berry driver: {BERRY}"),
    "nohook-run": (("conversion", "espressif"), "as nohook-cut"),
    "seven-times": (("conversion",), "seven power cuts erase a Tasmota's settings: a readout leaves no Tasmota"),
    "ownnet-cut": (("conversion",), WRITES_THROUGH),
    "ownnet-dropupload": (("conversion",), WRITES_THROUGH),
    "ownnet-restart": (("conversion", "espressif"), f"Tasmota's safeboot raising its own network as S1 leaves it: "
                                                    f"{SAFEBOOT}"),
    "recordfail-once": (("conversion", "espressif"), "D5's record, saying Sonoff's firmware is written over, before "
                                                     "it writes ESPHome's bootloader: a Beken route writes no "
                                                     "bootloader, the stock one installing each image; an ESP8266's "
                                                     "keeps its record at N1, before anything is written over "
                                                     "(helper_steps.keep_record), which --simulate-record-failure "
                                                     "never fails; and a readout writes none"),
    "safemode-ten": (("conversion",), f"ESPHome's safe mode, on a converted device: {FIRST_STAGE}"),
    "ownbuild-replaced": (("conversion",), "a build of its own, an ESPHome builder's, which the tool leaves be "
                                           f"unless told to replace it: {FIRST_STAGE}, whosever the build"),
    **{f"stale-{status}": (("conversion",), STALE) for status in ("complete", "running")},
    "unnamed-stop": (("conversion",), "a run naming no device (--device-mac) begun anew where a conversion left "
                                      "the installer up on its own network: a readout carries no conversion on"),
}

# A cell a situation cannot be tried in though the others it is for can, and
# why: as NOT_EVERYWHERE, for one cell alone.
NOT_IN: dict[str, dict[Cell, str]] = {
    "fallback": {("readout", "beken"): "a device's own network, raised as it loses the home one: an S61 read out "
                                       "runs Sonoff's firmware or the reading OpenBeken, neither of which raises one "
                                       "(only ESPHome does, at K2)"},
    "ownnet-given": {("readout", "beken"): "the helper's own network: an S61 is read out through the reading "
                                           "OpenBeken (readout_beken), not the helper"},
    **{situation: {("conversion", "beken"): "the helper's writes riding out the network by themselves are an "
                                            "Espressif helper's (routes/espressif, routes/esp8266), not the Beken "
                                            "installer's"} for situation in ("blips", "lossy-phase")},
    **{situation: {("conversion", "beken"): TASMOTA} for situation in ("seven-times", "notemplate-generic")},
    **{f"stale-{status}": {("conversion", "espressif"): "an ESP32's helper's record is erased as the next helper is "
                                                        "installed, or never written (run_record.py); a Beken "
                                                        "device's lasts at its download slot's end, which Sonoff's "
                                                        "updater keeps, and an ESP8266's past every link, which the "
                                                        "way back keeps (routes/esp8266/sonoff.py restore_ranges)"}
       for status in ("complete", "running")},
    f"settings-{CHANGED}": {("conversion", "beken"): "a setting changed in the app after the read, a power cut having "
                                                     "brought Sonoff's firmware back: a Beken device's installer "
                                                     "replaced that firmware, so it starts the installer again"},
    "legacy": {("conversion", "esp8266"): "an earlier release's unfinished run taken up: no release has converted "
                                          "an ESP8266, so there is no earlier run to take up"},
}

# Each cell a situation could be tried in and is not yet. Filling one takes it
# off; finding it cannot be moves it to NOT_EVERYWHERE, with why.
NOT_YET: dict[str, tuple[Cell, ...]] = {
    "legacy": (("conversion", "beken"),),
    # The network gone inside an ESP8266's end-of-run check: in its emulator a
    # joined device never joins again (its suite's NOT_YET, fw-liberator-f41).
    "end-check-outage": (("conversion", "esp8266"),),
    # The device off inside the others' check, whose outages try its wait:
    # fw-liberator-er0.
    "end-check-deviceoff": (("conversion", "espressif"), ("conversion", "beken")),
    # A readout reaches the reader on its own network as a conversion does
    # (readout_espressif.find_bridge), and gives it the Wi-Fi there alike.
    "ownnet-given": (("readout", "espressif"), ("readout", "esp8266")),
    # The Beken helper raises its own network at N1 too (ownnet-given), and
    # writes N2 to N4 through it where no Wi-Fi is given.
    "ownnet-cut": (("conversion", "beken"), ("conversion", "esp8266")),
    "ownnet-dropupload": (("conversion", "beken"), ("conversion", "esp8266")),
    # The shared fault families not yet run on the ESP8266: fw-liberator-yvi.
    # Its routes find a Tasmota without its template as an ESP32's do
    # (routes/esp8266's "untemplated" source), so that one's too.
    **{situation: (("conversion", "esp8266"),)
       for situation in ("blips", "lossy-phase", "seven-times", "safemode-ten", "ownbuild-replaced",
                         "notemplate-generic")},
    # ESPHome raising its own network at I2, seen on the emulated ESP8266 since
    # (the attended s20-to-esphome-own-network): fw-liberator-yvi.
    "fallback": (("conversion", "esp8266"),
                 # and in its readout, as the other faults there (fw-liberator-5z2)
                 ("readout", "esp8266")),
    # An ESP8266's record outlasts the way back (restore_ranges keeps it), so a
    # later run's installer finds it, as a Beken device's: fw-liberator-yvi.
    **{f"stale-{status}": (("conversion", "esp8266"),) for status in ("complete", "running")},
    # A run naming no device where the installer is up on its own network: only
    # the ESP8266 suite keeps a start that leaves it so (stopped-user2), the
    # others' to come: fw-liberator-q46.
    "unnamed-stop": (("conversion", "espressif"), ("conversion", "beken")),
    # Faults inside an ESP8266's readout, and its endings: fw-liberator-5z2.
    **{situation: (("readout", "esp8266"),)
       for situation in ("badimage-once", "cancel-continue", "cancel-new", "corrupt-once", "crash", "ctrlc-apart",
                         "ctrlc-once", "deviceoff", "diskfull-once", "double-deviceoff", "double-outage",
                         "hangup-continue", "outage", "pcoff", "readdress-new", "second-run", "sleep",
                         "token-login", "weak", "none-alike", "none-enough", "none-first-stage", "none-many",
                         "none-mixed")},
}


def situation(scenario: dict[str, Any]) -> str:
    """What a scenario tries: its fault (named). One inside the end-of-run check
    is a situation of its own (end-check-outage): tried at the steps, it says
    nothing of the check's wait; and so is one at the read of Sonoff's settings
    (settings-outage), or a setting changed after it (settings-changed)."""
    if scenario.get("step") == END_CHECK_STEP:
        return f"end-check-{scenario['fault']}"
    if scenario.get("at") in SETTINGS_POINTS:
        return f"settings-{scenario.get('then') or named(scenario['fault'], scenario['arg'])}"
    return named(scenario["fault"], scenario["arg"])


def cell(family: str, scenario: dict[str, Any]) -> Cell:
    return ("readout" if "readout" in scenario["route"].split(">", 1)[-1] else "conversion", family)


def suites() -> dict[str, Iterable[dict[str, Any]]]:
    """Every scenario of each family's suite, as its `list` gives them."""
    from tools.beken.emulator import fault_suite as beken
    from tools.espressif.emulator import fault_suite as espressif
    from tools.espressif.emulator.esp8266 import fault_suite as esp8266
    return {"espressif": espressif.scenarios(), "beken": beken.scenarios(), "esp8266": esp8266.scenarios()}


def covered(found: dict[str, Iterable[dict[str, Any]]]) -> dict[str, set[Cell]]:
    """The cells each situation is tried in."""
    cells: dict[str, set[Cell]] = {}
    for family, scenarios in found.items():
        for scenario in scenarios:
            cells.setdefault(situation(scenario), set()).add(cell(family, scenario))
    return cells


def tried() -> dict[str, set[Cell]]:
    return covered(suites())


SUITE = Suite("fault suites", tried, NOT_EVERYWHERE, NOT_IN, NOT_YET)
