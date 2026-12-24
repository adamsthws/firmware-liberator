"""An image given to a Tasmota on an ESP8266 as its own update from a URL,
fetched from this computer: L2's installer (sonoff.py) and W2's full build
(tasmota.py), sent again until it is taken (resend.until_taken).

Never through its upload page, which checks nothing of what it is sent on
this chip: an image spoilt on its way was taken, eboot copied it over
Tasmota, and the device then needed a serial cable
(docs/espressif-research.md, "What Tasmota checks of an update (ESP8266)").
Fetching from a URL, Arduino's updater checks the image against the MD5 the
server gives with it (MD5_HEADER) before eboot's copy is set: one spoilt or
cut short is dropped, Tasmota running on as it was. That check is what
keeps the device safe. What this module reads off its own server only
chooses what is said, and how soon the image is sent again. Where the
device cannot reach this computer the run stops: there is no falling back
to the page.

Two things Tasmota does of itself shape the rest:

- **It asks again.** An update that failed is tried up to 9 times, later as
  <url>.gz, or as a -minimal build where it found no room. One transfer is
  served to a send, and anything asked for after it is not found: that it
  asked again is how a refusal is told, as what Tasmota says of an update is
  only its last failure.
- **It reads its OtaUrl afresh for each try.** The person's own address put
  back while it still tries would have it fetch and install that build, with
  no MD5 (seen in the emulator). So OtaUrl is put back only on a Tasmota
  that has restarted since it was last told to update (give_back), whatever
  stopped the run, Ctrl-C included.
"""

from __future__ import annotations

import contextlib
import dataclasses
import datetime as dt
import hashlib
import re
import secrets
import threading
import time
from typing import Any, Callable, Iterator, TYPE_CHECKING, TypeVar

from tools.autoflash import device as tasmota_device, errors, firewall, handover, interrupt, join, output
from tools.autoflash.errors import Abort
from tools.autoflash.routes import resend
from tools.autoflash.routes.espressif import images as espressif_images, tasmota as espressif_tasmota
from tools.checks.waits import wait_until
from tools.espressif import esp8266_tasmota
from tools.ewelink import ota_push

if TYPE_CHECKING:
    from tools.autoflash.context import Context
    from tools.autoflash.state import RunState

T = TypeVar("T")

# The header Arduino's ESP8266HTTPUpdate takes an update's MD5 from; in lower
# case, as cores before 2.7 compare it as text.
MD5_HEADER = "x-MD5"
# The first folder of every address this module gives Tasmota, by which one a
# killed run left there is known (ours), never kept as the person's.
FOLDER = "autoflash"
OURS = re.compile(rf"^http://[^/]+/{FOLDER}/[0-9a-f]+/")
# Where the run keeps the OtaUrl it found, from before it is changed until it
# is put back: "" too, a build's own that names none (None: nothing kept).
KEPT_URL = "tasmota_ota_url"
# What `OtaUrl` takes for the address the firmware was built with.
DEFAULT_URL = "1"
# In the name Tasmota asks for in place of an update it has no room for.
MINIMAL = "-minimal"
# What it adds to a .bin's name from its sixth try at an update on.
LATER = ".gz"

# The run's record of the updates it had Tasmota make, for its report
# (report_data.esp8266_update): the step, one of STEPS, and how many sends
# Tasmota refused and how many it never came for (COUNTS).
UPDATES = "esp8266_update"
STEPS = ("L2", "W2")
COUNTS = ("refused", "never_fetched")

# How long Tasmota may take to ask for the image once told to: its own tries,
# each waiting for a connection, end within 94 s where nothing is at the
# address (seen in the emulator).
FETCH_WITHIN = 100.0
# How long it may take over each piece, or go without closing the connection
# once it has it all: past the 24 s in all it waits for more itself.
STALL = 30.0
# How long after a transfer it is watched for asking again, which says it
# did not take it: within 5 s, seen in the emulator.
ASKS_AGAIN_WITHIN = 10.0
# After a transfer cut part way Tasmota waits for the rest, answering
# nothing: 24 s by its own clock, but 6 to 8 minutes in the emulator, whose
# clock runs slow meanwhile. How long it is waited for while it takes a
# connection and does not answer; and where it takes none, as one off or out
# of the Wi-Fi, how long.
BLOCKED_WITHIN = 600.0
GONE_WITHIN = 300.0
# Between asks of a Tasmota that does not answer: few, as one asked several
# times a second crashed in the emulator. And of one known to be answering again.
ASK_EVERY = 10.0
ASK_AGAIN_EVERY = 3.0
# How often this computer's own server is looked at.
LOOK_EVERY = 0.25
# How long OtaUrl's putting back may take as the run stops: a restart, and
# the 10 s Tasmota then takes to count its boot.
GIVE_BACK_WITHIN = 50.0
# How long Tasmota, restarted, may take to answer again.
BACK_WITHIN = 300.0


# Until arendst/Tasmota#25369 is in the pinned tasmota: tools/repo/upstream_integration/tasmota_25369_power_cycle_erase.py
# How long until_update_safe waits at most: Tasmota, answering, says an
# uptime past the erase within UPDATE_EARLIEST_UPTIMESEC of the first ask;
# one that says none, or starts again and again, would be waited for forever.
SAFE_WITHIN = 4 * esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC


def uptime_of(ctx: Context) -> int | None:
    """The uptime Tasmota says, None where it says none or does not answer;
    NeedsPassword where it wants its web password."""
    try:
        return ctx.device.uptime_seconds()
    except tasmota_device.NeedsPassword:
        raise
    except (tasmota_device.DeviceError, OSError):
        return None


def until_update_safe(ctx: Context) -> None:
    """Until Tasmota's quick-power-cycle erase, inside where its update is
    staged, has passed, by the uptime it says (esp8266_tasmota.update_wait;
    none said, the whole wait). Every update of a Tasmota that may have just
    started waits for it: one staged over that sector before the erase
    comes is copied over the app with the sector erased, its MD5 checked
    before. Not said within SAFE_WITHIN, the run
    stops, nothing sent."""
    waited = 0.0
    while (left := esp8266_tasmota.update_wait(uptime_of(ctx) or 0)) > 0:
        if waited >= SAFE_WITHIN:
            raise Abort(f"Tasmota did not answer with an uptime past {esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC}s "
                        f"within {SAFE_WITHIN / 60:.0f} minutes, which an update of it waits for: nothing was sent "
                        "to it, and running this tool again sends it again")
        output.say(f"    Waiting {left:.0f}s first: Tasmota clears a sector its update is staged over "
                   f"{esp8266_tasmota.TASMOTA_POWER_CYCLE_TIME}s after it starts.")
        time.sleep(left)
        waited += left


def taker(ctx: Context, name: str, what: str, left: str) -> resend.Taker:
    """Tasmota, `name` ("Tasmota", "Tasmota lite"), as resend.until_taken
    sends `what` to it, saying `left` as the run stops: restarted
    (espressif_tasmota.restart_after_upload) after an update it refused or
    that was cut, which ends its own tries at it and clears the MD5 it was
    given, and answering again (answering_again), the next send waiting for
    its quick-power-cycle erase, as every send does (until_update_safe).
    Safe: Arduino's updater stages an update above the running app and sets
    eboot's copy only once a whole one is taken, so the device, restarted or
    switched off and on, starts the same Tasmota.

    The restart itself waits for no erase, nor needs to: it stages nothing,
    and the erase spoils only an update staged past it. Nor does it come
    soon enough after a start to count as a quick one: it follows a send,
    which waited for an uptime past the erase (until_update_safe), and the
    look after it, by when Tasmota has cleared its count of quick restarts
    (BOOT_LOOP_TIME, 10 s)."""
    return resend.Taker(name, what, left, restart=lambda: espressif_tasmota.restart_after_upload(ctx),
                        back=lambda: answering_again(ctx))


def answering_again(ctx: Context) -> bool:
    """Whether Tasmota, restarted, answers again within BACK_WITHIN."""
    def back(_host: str) -> bool:
        try:
            return ctx.device.uptime_seconds() is not None
        except tasmota_device.NeedsPassword:
            raise   # back, asking for a password: said, not waited out
        except (tasmota_device.DeviceError, OSError):
            return False
    try:
        join.wait_for(ctx, back, "Tasmota", timeout=BACK_WITHIN)
    except errors.Locked:
        raise   # back, asking for a password: said, not taken for silence
    except Abort:
        return False
    return True


def command(ctx: Context, text: str, what: str) -> Any:
    """Tasmota's answer to `text`; Abort, saying `what` it was for, where it
    does not answer: the step is safe to do again. NeedsPassword where it
    wants its web password, which the run asks for."""
    try:
        return ctx.device.command(text, timeout=espressif_tasmota.SLOW_COMMAND)
    except tasmota_device.NeedsPassword:
        raise
    except (tasmota_device.DeviceError, OSError) as exc:
        raise Abort(f"Tasmota has not answered on your Wi-Fi to the command {what} ({exc}); it is safe to do this "
                    "step again") from exc


# Where Tasmota says its free sketch space in KB (Status 4, StatusMEM):
# ESP.getFreeSketchSpace() / 1024, from the app's end rounded up to a sector
# to esp8266_tasmota.UPGRADE_END, so a whole number of KB (seen: 352 on the
# pinned 16.0.0, 280 on tasmota-sensors).
FREE = ("StatusMEM", "Free")


def room(ctx: Context) -> int | None:
    """The most bytes Tasmota takes as an update from a URL, the free sketch
    space it says (Status 4, FREE; esp8266_tasmota.upgrade_room's, from the
    app's size); None where it says none."""
    section, key = FREE
    try:
        return int(ctx.device.command("Status 4")[section][key]) * 1024
    except tasmota_device.NeedsPassword:
        raise
    except (tasmota_device.DeviceError, OSError, KeyError, TypeError, ValueError):
        return None


def until_unblocked(ctx: Context, name: str, asked_again: Callable[[], bool] = lambda: False) -> None:
    """Until Tasmota (`name`), its transfer cut, answers, as it does once it
    asks for the image again (`asked_again`): until then it waits for the
    rest of it, and a restart it is asked for goes unanswered, as if it were
    off."""
    asked_at = -ASK_EVERY

    def heard(waited: float) -> bool | None:
        nonlocal asked_at
        # Asking for the image again, it serves its page between tries: asked sooner.
        if waited - asked_at >= (ASK_AGAIN_EVERY if asked_again() else ASK_EVERY):
            if uptime_of(ctx) is not None:
                return True
            asked_at = waited
        # A connection it took, and has not answered, says it is there.
        return False if waited >= GONE_WITHIN and not tasmota_device.held_requests(ctx.device.host) else None
    with output.working(f"Waiting for {name}, which still waits for the rest of the cut transfer...",
                        wait="cut-transfer"):
        wait_until(heard, BLOCKED_WITHIN, LOOK_EVERY)


# -- the update address ----------------------------------------------------------


def said_url(ctx: Context) -> str:
    """The OtaUrl Tasmota says; Abort where it says none."""
    said = command(ctx, "OtaUrl", "asking its update address")
    url = said.get("OtaUrl") if isinstance(said, dict) else None
    if not isinstance(url, str):
        raise Abort(f"Tasmota did not answer with its update address, OtaUrl ({said}), which this step changes for a "
                    "moment. Nothing was sent to it")
    return url


def keep_url(ctx: Context, sent_to: resend.Taker) -> None:
    """The OtaUrl Tasmota has, kept (KEPT_URL) before it is changed. One of
    this tool's own, which a run killed part way left there, is not the
    person's: what that run kept stands - this one carried on, or an earlier
    run of the device, where this was begun anew - or the address the firmware
    was built with where none is known. That Tasmota may be trying the
    killed run's update still, so it is restarted first, as before any
    putting back."""
    url = said_url(ctx)
    if not OURS.match(url):
        ctx.state.set_input(KEPT_URL, url)
        return
    output.say(f"    {sent_to.name} has an update address an earlier run left: restarting it first.")
    if not (sent_to.restart() and sent_to.back()):
        raise Abort(f"{sent_to.name} did not answer again after it was asked to restart, and may still be trying an "
                    "earlier run's update. Nothing was sent to it: switch the device off and on, then run this again")
    if ctx.state.input(KEPT_URL) is None:
        from tools.autoflash.routes import source   # it reads the routes, which build on this module
        earlier = (state.input(KEPT_URL) for state in source.device_runs(ctx))
        ctx.state.set_input(KEPT_URL, next((kept for kept in earlier if kept is not None), DEFAULT_URL))


def forget_url(ctx: Context) -> None:
    """What keep_url kept dropped: Tasmota gone, its settings with it."""
    ctx.state.set_input(KEPT_URL, None)


def put_back(ctx: Context) -> bool:
    """The OtaUrl keep_url kept given back to Tasmota and read back, and then
    dropped: whether it was, or there was none to give back. Only ever on a
    Tasmota restarted since it was last told to update (give_back sees to
    it; and the full build W2 started has). An empty one no command sets:
    Tasmota is given the address it was built with, which is empty where the
    build names none, and where it is not, the person is told so."""
    kept = ctx.state.input(KEPT_URL)
    if kept is None:
        return True
    try:
        said = ctx.device.command(f"OtaUrl {kept or DEFAULT_URL}", timeout=espressif_tasmota.SLOW_COMMAND)
    except (tasmota_device.DeviceError, OSError):
        return False
    url = said.get("OtaUrl") if isinstance(said, dict) else None
    if not isinstance(url, str) or OURS.match(url) or (kept not in ("", DEFAULT_URL) and url != kept):
        return False
    if url and not kept:
        output.private(url, "ota-url")   # as give_back's
        output.tell(f"    Tasmota's update address was empty, which it cannot be set to: it is now {url}, the one this "
                    "Tasmota was built with.")
    forget_url(ctx)
    return True


def blocked_for(state: RunState) -> float:
    """How much longer, in seconds, the Tasmota the run `state` left may
    answer nothing, waiting for the rest of an update that run was stopped
    in (BLOCKED_WITHIN, from when it stopped): for a run begun anew at once
    (source.wait_out_blocked). 0 where it left none so: it was told to
    update only between KEPT_URL's being kept and its being put back or
    dropped."""
    if state.input(KEPT_URL) is None:
        return 0.0
    try:
        stopped = dt.datetime.fromisoformat(state.data["updated_utc"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return 0.0
    return max(0.0, min(BLOCKED_WITHIN, BLOCKED_WITHIN - (time.time() - stopped)))


def boots(ctx: Context) -> tuple[int | None, int | None]:
    """How many boots Tasmota has counted, and its uptime, each None where it
    does not say (Status 1). Its restart is told by the count alone here,
    never by an uptime shorter than the time since, which one that has not
    restarted says too: its clock falls behind while an update blocks it, by
    minutes in the emulator."""
    said = ctx.device.command("Status 1", timeout=5.0)
    prm = said.get("StatusPRM") if isinstance(said, dict) else None
    if not isinstance(prm, dict):
        return None, None
    count = prm.get("BootCount")
    return count if isinstance(count, int) else None, tasmota_device.uptime_of(prm.get("Uptime"))


def restarted_since(ctx: Context, before: int | None, within: float) -> bool:
    """Whether Tasmota has counted a boot since `before` of them, restarted
    once here where it has not, within `within` seconds. False where the
    count was not known: nothing then tells it for certain."""
    asked = False

    def looked(_waited: float) -> bool | None:
        nonlocal asked
        try:
            count, uptime = boots(ctx)
            if count is not None and before is not None and count > before:
                return True
            # Up for less than Tasmota takes to count a boot, it may have
            # restarted: looked at again, not restarted twice.
            if not asked and (uptime is None or uptime >= tasmota_device.BOOT_COUNTED_AFTER):
                ctx.device.command("Restart 1", timeout=5.0)
                asked = True
        except tasmota_device.NeedsPassword:
            return False   # waiting brings none
        except (tasmota_device.DeviceError, OSError):
            pass
        return None
    return before is not None and bool(wait_until(looked, within, ASK_AGAIN_EVERY))


# -- the send ----------------------------------------------------------------------


@dataclasses.dataclass
class Update:
    """`image` as `taker` is given it at `step`, under the name `file`:
    `send` is one of resend.until_taken's. `asked`: whether Tasmota was told
    to update, and `before`, how many boots it had counted then. `request`:
    the one the last send's image went to, and `runs_on`, whether Tasmota was
    seen to run on after it."""
    ctx: Context
    step: str
    taker: resend.Taker
    file: str
    image: bytes
    no_room: Callable[[int | None], str]
    asked: bool = False
    before: int | None = None
    request: ota_push.Request | None = None
    runs_on: bool = False

    @property
    def gone(self) -> bool:
        """Whether Tasmota has the whole image and was not seen to run on: it
        may have taken it, and be gone."""
        return self.request is not None and self.request.whole and not self.runs_on

    def count(self, what: str | None = None) -> None:
        """One more send that went as `what` (COUNTS) in the run's record of
        this step (UPDATES); with none, that the step made one."""
        found = self.ctx.state.input(UPDATES) or {}
        found = found if found.get("step") == self.step else {"step": self.step, **dict.fromkeys(COUNTS, 0)}
        self.ctx.state.set_input(UPDATES, {**found, **({what: found[what] + 1} if what else {})})

    def send(self) -> None:
        """The image offered to Tasmota once, and Tasmota told to fetch it:
        returns where it has it all and did not ask again, so may have taken
        it. handover.UpdateRefused where it asked again, UpdateNotWhole where
        the transfer was cut, UpdateCut where its end is not known; Abort
        where it never came for it, or has no room."""
        ctx, what = self.ctx, self.taker.what
        listen_ip = ctx.listen_ip()
        port = firewall.choose_port(ctx, "delivery_port", firewall.DELIVERY_PORTS, what)
        firewall.ensure_firewall(ctx)
        until_update_safe(ctx)
        name = f"{FOLDER}/{secrets.token_hex(8)}/{self.file}"
        with self.serving((listen_ip, port), name) as server:
            url = f"http://{listen_ip}:{server.server_address[1]}/{name}"
            said = command(ctx, f"OtaUrl {url}", "naming where to fetch its update from")
            if not isinstance(said, dict) or said.get("OtaUrl") != url:
                raise Abort(f"{self.taker.name} did not take the address to fetch {what} from ({said}). Nothing was "
                            "sent to it")
            output.say(f"    Sending {what} to {self.taker.name}, from this computer, as its own update...")
            output.event("phase", phase="serving")
            self.told_to_update(url)
            try:
                self.judge(server, self.transfer(server))
            finally:
                output.progress_clear()

    @contextlib.contextmanager
    def serving(self, at: tuple[str, int], name: str) -> Iterator[ota_push.FirmwareServer]:
        """The image served as `name`, to the device alone and once, with the
        MD5 of the image as it should arrive; its first bytes going, and each
        share of it, told as events (by which the fault suites land a fault
        in it)."""
        def moved(gone: int, size: int) -> None:
            if not gone:
                output.event("phase", phase="fetching")
            share(gone, size)
        server = ota_push.FirmwareServer(
            at, espressif_images.as_sent(self.ctx, self.step, self.image), self.ctx.state.input("device_ip"),
            say=output.log_only, names=(name,), live=False, headers={MD5_HEADER: hashlib.md5(self.image).hexdigest()},
            mac=self.ctx.state.input("device_mac"), once=True, stall=STALL,
            moved=moved)
        share = output.MovedShare(self.file, port=server.server_address[1])
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def told_to_update(self, url: str) -> None:
        """`Upgrade 1`, whose answer names where it fetches from. One that
        names another place stops the step, which restarts Tasmota at once
        (sent). One lost says nothing: whether it comes for the image does."""
        try:
            self.before = boots(self.ctx)[0]
        except (tasmota_device.DeviceError, OSError):
            self.before = None
        self.asked = True   # before the command, whose answer may be lost
        self.count()
        try:
            said = self.ctx.device.command("Upgrade 1", timeout=espressif_tasmota.SLOW_COMMAND)
        except tasmota_device.NeedsPassword:
            raise
        except (tasmota_device.DeviceError, OSError) as exc:
            output.log_only(f"    Its answer to Upgrade 1 was lost ({exc}): looking whether it comes for it.")
            return
        if not isinstance(said, dict) or url not in str(said.get("Upgrade")):
            raise Abort(f"{self.taker.name} did not take the command to fetch {self.taker.what} from this computer "
                        f"({said}). {self.taker.left}")

    def transfer(self, server: ota_push.FirmwareServer) -> ota_push.Request:
        """The request the image was sent to, once that is over: Abort, with
        what to do (firewall.firewall_hint), where Tasmota never came."""
        def served(_waited: float) -> ota_push.Request | None:
            return next((request for request in server.requests if request.size), None)
        self.request, self.runs_on = None, False
        self.request = request = wait_until(served, FETCH_WITHIN, LOOK_EVERY)
        if request is None:
            none = f"the device fetched 0 of {len(self.image):,} bytes: "
            if any(late.status == 404 and late.path == f"/{next(iter(server.names))}{LATER}"
                   for late in server.requests):   # another device is answered 403
                self.count("never_fetched")
                raise Abort(f"{none}{self.taker.name} reached this computer only on its later tries, which ask for "
                            f"another file: its Wi-Fi may be weak. Run this again. {self.taker.left}")
            if server.requests:
                raise Abort(f"{none}what asked this computer for {self.taker.what} from its address was another "
                            f"device, or asked for another file, and was refused. {self.taker.left}")
            self.count("never_fetched")
            firewall.say_never_fetched(self.ctx)
            raise Abort(f"{none}{self.taker.name} never reached this computer to ask for {self.taker.what}. Try again "
                        f"once it can, as said above. {self.taker.left}")
        while not request.ended.wait(LOOK_EVERY):   # ends by itself, a piece taking STALL at most
            output.progress(f"{self.taker.name} is fetching {self.taker.what}: {100 * request.sent // request.size}%")
        return request

    def judge(self, server: ota_push.FirmwareServer, request: ota_push.Request) -> None:
        """What became of `request`, by what Tasmota asks for after it."""
        if request.whole and not request.closed:
            raise handover.UpdateCut(f"{self.taker.what} was sent, its end not seen",
                                     f"all of it was sent, then {self.taker.name} went silent")
        after = server.requests.index(request) + 1

        def asked_again(_waited: float) -> list[ota_push.Request] | None:
            return server.requests[after:] or None
        output.progress(f"seeing whether {self.taker.name} takes {self.taker.what}")
        again = wait_until(asked_again, ASKS_AGAIN_WITHIN, LOOK_EVERY) or []
        self.runs_on = bool(again)
        if any(MINIMAL in later.path for later in again):
            # Asked for too where the image's first bytes, changed on their way,
            # name another flash size: then it has the room.
            has = room(self.ctx)
            if has is not None and has >= len(self.image):
                self.count("refused")
                raise handover.UpdateRefused(f"{self.taker.name} refused {self.taker.what}",
                                             "it asked for its minimal build instead, though it has room")
            raise Abort(f"{self.taker.name} did not take {self.taker.what}: it asked for its minimal build instead, as "
                        f"it does where it has no room for an update. {self.taker.left}{self.no_room(has)}")
        if request.whole:
            if again:
                self.count("refused")
                raise handover.UpdateRefused(f"{self.taker.name} refused {self.taker.what}",
                                             "it had all of it, and asked for it again")
            return
        if not again:
            until_unblocked(self.ctx, self.taker.name, lambda: len(server.requests) > after)
        raise handover.UpdateNotWhole(f"{self.taker.what} was cut part way",
                                      f"{request.sent:,} of {request.size:,} bytes sent")


def sent(ctx: Context, step: str, sent_to: resend.Taker, file: str, image: bytes, started: Callable[[], T | None],
         otherwise: Callable[[], T] | None = None, no_room: Callable[[int | None], str] = lambda _room: "",
         ) -> tuple[T, int]:
    """`image` given to `sent_to` at `step` as its own update, until it is
    taken: what resend.until_taken returns, looking for what it starts as
    `started` and `otherwise` do. Too big for the room Tasmota says it has,
    it is not sent; `no_room` is what is added to that stop, given the room.
    Its OtaUrl is kept first, and stays kept once the image is taken, for
    the caller to put back (put_back) or drop (forget_url); anything else
    leaves Tasmota running, and gives it back (give_back) - but where it
    has the image and answers no more (say_url_left). A run carried on
    with one still kept was stopped as Tasmota fetched the image, so waits
    for it first (until_unblocked): asked at once, it was said not to
    answer, run after run (seen: the tool killed, then run again twice in
    vain)."""
    if ctx.state.input(KEPT_URL) is not None and uptime_of(ctx) is None:
        until_unblocked(ctx, sent_to.name)
    has = room(ctx)
    if has is not None and has < len(image):
        raise Abort(f"{sent_to.what} cannot be installed on this device as {sent_to.name}'s own update, which has too "
                    f"little room for it. Nothing was sent to it{no_room(has)}")
    keep_url(ctx, sent_to)
    update = Update(ctx, step, sent_to, file, image, no_room)

    def looked() -> T | None:
        found = started()
        update.runs_on = found is None   # Tasmota answers still
        return found
    try:
        return resend.until_taken(sent_to, update.send, looked, otherwise=otherwise)
    except BaseException:
        if update.gone and not still_there(ctx):
            say_url_left(ctx, sent_to.name)
        else:
            give_back(ctx, update)
        raise


def still_there(ctx: Context) -> bool:
    """Whether Tasmota, which may have taken an update and be gone, answers
    still, asked once: not taken after all, it has its address given back."""
    try:
        return uptime_of(ctx) is not None
    except tasmota_device.NeedsPassword:
        return True


def by_hand(kept: str) -> str:
    """How the person gives Tasmota the OtaUrl `kept` back: once it has
    restarted, never before (the module's docstring says why)."""
    if kept in ("", DEFAULT_URL):
        return f"press Restart there, then type OtaUrl {DEFAULT_URL} in its console"
    output.private(kept, "ota-url")   # shown, not logged: it may name a server, or a password, of the person's
    return f"press Restart there, then set OTA Url on its Firmware Upgrade page to {kept}"


def say_url_left(ctx: Context, name: str) -> None:
    """Said where Tasmota (`name`) has the image and did not answer
    still_there, as one ask lost looks too: words true whichever it is."""
    kept = ctx.state.input(KEPT_URL)
    was = {"": "empty", DEFAULT_URL: "the one it was built with"}.get(kept) or kept
    how = by_hand(kept)
    output.tell(f"    If the device still runs {name}, its update address, which was {was}, is yet to be put back: "
                f"run this again to go on, which does that, or, to stay on {name}, once its page answers, {how}.")


def give_back(ctx: Context, update: Update) -> None:
    """As the run stops, the OtaUrl Tasmota had given back to it, once it has
    restarted since it was last told to update (the module's docstring says
    why never before): restarted here where resend.until_taken has not.
    Within GIVE_BACK_WITHIN, a Ctrl-C meanwhile waiting for it; where it
    cannot be, the person is told what it was and where it goes, and the run
    keeps it for next time (keep_url)."""
    kept = ctx.state.input(KEPT_URL)
    with interrupt.deferred(), output.working(f"Putting {update.taker.name}'s update address back...",
                                              wait="ota-url"):
        if (not update.asked or restarted_since(ctx, update.before, GIVE_BACK_WITHIN)) and put_back(ctx):
            return
    # Not "switch it off and on": a Tasmota that still waits for the rest of a
    # cut transfer answers by itself within a minute.
    output.tell(f"    {update.taker.name}'s update address could not be put back yet. Running this again puts it back. "
                f"To do it yourself, once Tasmota's page answers again, {by_hand(kept)}"
                f"{'' if kept else ' (it was empty)'}.")
