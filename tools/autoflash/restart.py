"""Restarting a device that still answers but has stopped getting anywhere,
as switching it off and on would, so a run need not ask anyone to.

Each firmware a run leaves a device on part way has a way, asked of whatever
answers at its address (detect.identify):

- Tasmota, its startup firmware (Tasmota's safeboot) and the interim one
  included: the command Restart 1;
- the mover, from 1.2.0: POST /restart (devices/mover_routes.h);
- OpenBeken, the interim and the readout firmware included: reboot.

- the installer, the helper (5.0.0 on): POST /restart?again=1, a restart as
  switching the device off and on would make, never the helper leaving for
  what the run wrote: nothing of the run's record is written. An earlier
  bridge restarts only into Sonoff's firmware, which leaves a conversion part
  way, so it is restarted only where that is meant (routes/source.py,
  readout_espressif.py).

Not Sonoff's own firmware, which has no such command over the cloud or the
local network (docs/espressif-research.md, "No restart command"), nor this
project's ESPHome.

Each raises errors.Locked at once where the device refuses for want of its web
password (Tasmota's, OpenBeken's): a restart or a wait brings none.

A restart is told by the device's boot where its firmware says which it is
on - Tasmota's and the helper's alike (restart_by_boot, until_restarted, as
Booted.wait_for_reboot tells one: Tasmota's boot count, the helper's boot id)
and OpenBeken's uptime (openbeken.restart) - as one back within seconds can
answer at every look, and looks lost to a Wi-Fi blip are no restart; the
mover, an earlier release's, which does not say, and a helper built before
its boot id, by their going (until_gone) and answering again, as is a
Tasmota or helper whose boot could not be read before the ask (read_boot):
asked all the same, as a restart taken wrongly for one only sends a step
again to a device that answers.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from typing import Callable

from tools.autoflash import detect, errors, helper_protocol, openbeken, output
from tools.autoflash.device import Boot, Booted, Device, DeviceError, Gone, NeedsPassword, answering_within

TASMOTA = {"tasmota", "hub", "startup"}
OPENBEKEN = {"openbeken", "interim", "readout"}
MOVER = {"mover"}
HELPER = {"installer"}
# How long a device restarted is given to answer again.
BACK_WAIT = 120.0
# How long a device asked to restart is given to go: it answers first, and
# restarts some seconds after (seen in the emulator: Tasmota back 11-15 s
# after it was asked; not timed on a real device). The trade-off: one that
# has not gone by then is let go at 30 s, a restart starting later never
# waited for; one look it missed in that time keeps the whole wait for it
# back.
GONE_WITHIN = 30.0
# Reads of a Tasmota's or the helper's boot before it is asked to restart,
# BOOT_READ_AGAIN_AFTER seconds apart: a read lost to the network is read
# again, as its restart is told by its going without one (read_boot).
BOOT_READS = 3
BOOT_READ_AGAIN_AFTER = 2.0
# The boot Installer says of a firmware this tool knows answering where the
# helper was: what a power cut starts has started, so the helper's restart has
# come.
ANOTHER_FIRMWARE = "another firmware"


def ask(host: str, running: str, device: Device | None = None) -> bool:
    """Ask the `running` firmware at `host` to restart: whether it said it
    would. A Tasmota through `device` where given (with its password, and
    following it to another address)."""
    if running in TASMOTA:
        try:
            said = (device or Device(host, timeout=10)).command("Restart 1", timeout=10)
        except (DeviceError, OSError):
            return False
        return isinstance(said, dict) and "Restart" in said
    if running in MOVER:
        request = urllib.request.Request(f"http://{host}/restart", data=b"", method="POST",
                                         headers={"User-Agent": "Autoflash/1"})
        try:
            with urllib.request.urlopen(request, timeout=10) as reply:
                return reply.status == 200
        except (urllib.error.URLError, OSError):
            return False   # a mover before 1.2.0 has no restart
    if running in HELPER:
        helper = helper_protocol.Helper(host, timeout=10)
        try:
            if not helper.writes():
                return False   # an earlier bridge, which would restart into Sonoff's firmware
        except (helper_protocol.HelperError, helper_protocol.Refused):
            return False
        try:
            helper.restart_again()
        except helper_protocol.NoAnswer:
            return True   # its answer lost as it restarts, maybe: looked for as any other
        except (helper_protocol.HelperError, helper_protocol.Refused):
            return False
        return True
    return False


# What identify says of a Tasmota or an OpenBeken that wants its web password:
# restarted once given it. ESPHome has no restart here, its web login or not.
LOCKED = {running for running, secret in detect.LOCKED_SECRETS.items() if secret != errors.ESPHOME_WEB_LOGIN}


def restarting(running: str) -> str:
    """What the screen says as the `running` firmware is asked to restart."""
    return f"    Restarting the device ({detect.NAMES.get(running, running)})..."


def restart(host: str, password: str | None = None) -> bool:
    """The device at `host` restarted, answering again: whether it was. False
    at once where what answers there has no way to be restarted; errors.Locked
    at once where it has, but wants its web password, `password` not being it
    - nothing restarts it without."""
    running = detect.identify(host, password=password)
    if running in LOCKED:
        raise detect.refusal(running, host, password=password)
    if running in OPENBEKEN:
        output.say(restarting(running))
        return openbeken.restart(host, wait=BACK_WAIT)
    if running in TASMOTA:
        # Its web password only where it asks for one, as identify gives it:
        # a Tasmota without is sent none.
        device = Device(host, timeout=10)
        if password and device.wants_password() is True:
            device = Device(host, timeout=10, password=password)
        return restart_tasmota(device, running) is True
    if running in HELPER:
        return restart_by_boot(Installer(host, timeout=10), lambda: ask(host, running), restarting(running),
                               not_asked="    The helper did not restart: it refused, or is an earlier bridge.") is True
    if running not in MOVER or not ask(host, running):
        return False
    output.say(restarting(running))
    if not until_gone(lambda: detect.identify(host, timeout=2.0) is not None):
        output.log_only(f"    It still answered {GONE_WITHIN:.0f}s after it said it would restart.")
        return False
    return answering_within(lambda: detect.identify(host) is not None, BACK_WAIT) is not None


class Installer(helper_protocol.Helper):
    """The helper, as its restart is waited for: told by its boot id
    (Helper.boot), or by a firmware this tool knows (detect.identify)
    answering where the helper does not, as what a power cut would start may
    be another firmware - on an ESP8266, Sonoff's, until the helper has
    written anything (plat_page_fallback in layout_esp8266.c; seen in the
    ESP8266 emulator), which has no web server where the helper's was.

    Another firmware counts only once seen at two looks in a row: at one,
    the helper's Wi-Fi may be down for that look while another device holds
    its address, a lease having changed. The firmware a power cut starts
    stays up (Sonoff's, on an ESP8266), so the cost is one look. Nor does
    anything answering at all count, a 4xx at /info included: only a
    firmware detect.identify knows, as another device on the address may
    answer anything."""

    _another = False   # the last look found another firmware

    def look(self, timeout: float | None = None) -> Boot:
        """One look: the helper's boot (Helper.boot), or ANOTHER_FIRMWARE where
        a firmware this tool knows answers in its place. Raises as
        Helper.boot where neither."""
        try:
            return super().boot(timeout)
        except (helper_protocol.NoAnswer, helper_protocol.NotHelper):
            if detect.identify(self.host, timeout=2.0) not in (None, "installer"):
                return ANOTHER_FIRMWARE, None
            raise

    def boot(self, timeout: float | None = None) -> Boot:
        """As look, but another firmware only at the second look in a row
        that finds it: at the first, DeviceError, an answer that says no
        boot (as Booted.wait_for_reboot takes it)."""
        once, self._another = self._another, False
        found = self.look(timeout)
        if found[0] != ANOTHER_FIRMWARE:
            return found
        self._another = True
        if not once:
            raise DeviceError(f"what answers at {self.host} did not say twice alike: another firmware in the "
                              "helper's place, at one look")
        return found

    def started(self) -> Boot:
        """The helper's own boot, before it is asked to restart: another
        firmware answering then is no helper's boot (DeviceError)."""
        found = self.look()
        if found[0] == ANOTHER_FIRMWARE:
            raise DeviceError(f"the helper at {self.host} did not answer with its boot: another firmware did")
        return found

    def reachable(self, timeout: float = 3.0) -> bool:
        """Whether the helper answered at its address (look), or a firmware
        in its place at the second look in a row that finds it, as boot
        counts it: the wait for it back after it went (until_restarted)
        holds to the same rule. Each look the helper misses asks
        detect.identify too, up to about 2 s more, so the looks come less
        often while it is gone."""
        try:
            found = self.look(timeout)
        except (DeviceError, OSError) as exc:
            # The helper failing answers; no helper, and no firmware this
            # tool knows (NotHelper: a 4xx, say), does not.
            self._another = False
            return isinstance(exc, DeviceError) and not isinstance(exc, helper_protocol.NotHelper)
        if found[0] != ANOTHER_FIRMWARE:
            self._another = False
            return True
        once, self._another = self._another, True
        return once


def restart_tasmota(device: Device, running: str = "tasmota", wait: float | None = None,
                    saying: str = "") -> bool | None:
    """Tasmota (or its safeboot) on `device` restarted, answering again within
    `wait` seconds (BACK_WAIT), wherever it is then: whether it was - None
    where it was never asked, Restart 1 unanswered or refused (said in
    run.log). Its restart is told by its boot (restart_by_boot), which one
    back within seconds cannot hide. `saying`: what the screen says of it."""
    # Restarted with SCAN_AT_START on (routes/espressif/tasmota.py), Tasmota
    # joins only a network its start-up scan finds, and no scan is made here
    # first: one whose network has been hidden since is lost at its next
    # power cut, whatever this does; the tool turns the option on only where
    # the network shows (scan_at_start); and a scan would add up to SCAN_WAIT
    # to every restart.
    return restart_by_boot(
        device, lambda: ask(device.host, running, device), saying or restarting(running),
        not_asked="    Tasmota did not say it would restart: Restart 1 was refused, or its answer was lost, in "
                  "which case it may restart all the same.",
        back=BACK_WAIT if wait is None else wait)


def restart_by_boot(device: Booted, asks: Callable[[], bool], saying: str, not_asked: str,
                    back: float = BACK_WAIT, boot: Boot | None = None) -> bool | None:
    """A Tasmota or the helper on `device` asked to restart (`asks`: whether
    it said it would) and answering again within `back` seconds, told by its
    boot (until_restarted), or by its going where its boot could not be read
    first (read_boot): whether it was - None where it was never asked,
    `not_asked` then in run.log. `saying`: what the screen says once it is
    asked; an empty `saying` or `not_asked` is not shown. `boot`: as
    read_boot read it already, read here where not given."""
    boot = read_boot(device) if boot is None else boot
    asked = time.monotonic()   # before the ask: it can restart as it answers
    if not asks():
        if not_asked:
            output.log_only(not_asked)
        return None
    if saying:
        output.say(saying)
    return until_restarted(device, boot, back=back, since=asked)


def read_boot(device: Booted, reads: int = BOOT_READS) -> Boot:
    """Which boot the Tasmota or the helper on `device` is on, read before it
    is asked to restart (Booted.started), up to `reads` times: (None, None)
    where no read came back (said in run.log), as where it answered saying
    neither - a helper built before its boot id. Its restart is then told by
    its going (until_restarted), a blip as long taken for one: asking for a
    power cycle instead is the last resort."""
    for attempt in range(reads):
        if attempt:
            time.sleep(BOOT_READ_AGAIN_AFTER)
        try:
            return device.started()
        except (DeviceError, OSError):
            pass
    output.log_only("    Its boot was not read: its restart is told by its going and answering again.")
    return None, None


def until_restarted(device: Booted, boot: Boot, within: float = GONE_WITHIN,
                    back: float | None = BACK_WAIT, since: float | None = None) -> bool:
    """Wait for a Tasmota or the helper asked to restart to answer again, within `within`
    seconds to go and `back` to answer, wherever it is then: whether it did.
    Where `boot` says which boot it was on, only another boot counts
    (Booted.wait_for_reboot) - one back within seconds answers at every look,
    and two looks lost on the same boot are a Wi-Fi blip, not a restart - and
    one that answered every look on that boot for `within` seconds never
    went: given up then, not waited for the `back` too. Where it does not
    (None, None: it said neither, or its boot could not be read), its going
    (until_gone, or an uptime shorter than the wait) and answering again
    (reachable): with nothing to tell its boot by, GONE_AFTER looks lost in
    a row are taken for a restart, a blip that long too. With `back` None,
    only until it has gone or answers on another boot: for a caller that
    waits for it back on its own terms (restart_after_upload), which a blip
    taken for a restart costs no more than a look. Raises NeedsPassword
    where it answers asking for a password: waiting brings none. `since`:
    when it was asked (a time.monotonic() read before the command, whose
    answer can take seconds); the wait's start where not given."""
    if back is not None and boot != (None, None):
        try:
            device.wait_for_reboot(timeout=within + back, settle=0, started_at=boot[0], before=boot[1],
                                   within=within, since=since)
            return True
        except NeedsPassword:
            raise   # back, asking for a password: said, not waited out
        except DeviceError as exc:
            output.log_only(f"    It was not seen back on another boot: {exc}.")
            return False
    since = time.monotonic() if since is None else since

    def restarted() -> bool:
        try:
            return device.boot_changed(since, *boot, timeout=2.0)
        except NeedsPassword:
            raise
        except (DeviceError, OSError):
            return False   # going as it was asked: its looks say
    if not until_gone(lambda: device.reachable(timeout=2.0), within, restarted):
        output.log_only(f"    It still answered {within:.0f}s after it said it would restart.")
        return False
    if back is None:
        return True
    try:
        device.wait_reachable(timeout=back)
    except DeviceError:
        return False
    return True


def until_gone(answers: Callable[[], bool], within: float = GONE_WITHIN,
               restarted: Callable[[], bool] | None = None) -> bool:
    """Wait for a device asked to restart to stop answering (`answers`, asked
    every second): whether it went within `within` seconds, missing GONE_AFTER
    looks in a row (Gone), or, with `restarted`, answered having restarted
    already. It answers before it restarts, so until it has gone, its old
    start answering is no sign of the new one. Its limit: where nothing else
    says the device restarted - the mover and a helper before its boot id say
    nothing of their boot, nor a Tasmota or helper whose boot was not read -
    one cut off by a Wi-Fi blip as long is taken for gone too."""
    deadline = time.monotonic() + within
    gone = Gone()
    while True:
        answered = answers()
        if gone.seen(answered) or (answered and restarted is not None and restarted()):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(1.0)
