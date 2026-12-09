"""What both fault suites (Espressif and Beken) share of an emulator's
container: Docker calls that cannot hang, stopping a container for certain,
the router's DHCP log, and whether anything but the suite started a
scenario's container again.

Not part of fault_verdicts.py, which judges what a scenario's runs wrote: this
is about the containers themselves, and what the ESP8266 suite will need alike.
The suites still call Docker themselves for what is theirs alone (a fault
brought on the computer's container, say); what they stop and read of the
emulator's container, and whether it is the same one, goes through here. A
batch ending its containers when it is told to stop is batch_workers'.
"""
from __future__ import annotations

import contextlib
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator

# How long one call to Docker may take; a longer one is no answer.
DOCKER_TIMEOUT = 60

# How many times a call Docker did not answer is made, and how long apart.
TRIES = 3
PAUSE = 2

# How long a stop gives a device to keep its flash as it stops, in seconds,
# whichever suite stops it.
STOP_GRACE = 30

# How long, at the end of a scenario, its person (a helper thread, in a Docker
# call of up to 120 s or two) is waited for before it counts as silent.
PERSON_ENDS = 300

# What a stop() may take besides the grace of each container it stops: two
# Docker calls' timeouts, for the stop's retries and for seeing it gone.
STOP_EXTRA = 2 * DOCKER_TIMEOUT


class DockerSilent(RuntimeError):
    """Docker did not answer, or what it did leaves it unknown whether a
    container is stopped: nothing to go on, and never to take for gone."""


class BatchStopping(BaseException):
    """Raised where a worker would start a container after the batch was told
    to stop (batch_workers.BatchStopping is this class). Not an Exception, so no
    scenario's own handling of errors takes it for a result: the scenario has
    none, and runs again with the next batch."""


class EmulatorLost(Exception):
    """Raised before a run of the tool where its scenario's emulator was
    started again from outside, or is gone (EmulatorStarts.before_run): the
    scenario ends at once, judged as any is (fault_verdicts.restarted_verdict),
    and is not run again and again at an emulator that is not its own."""


def _run(args: tuple[str, ...], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, errors="replace", timeout=timeout)


def docker(*args: str, timeout: float = DOCKER_TIMEOUT) -> subprocess.CompletedProcess | None:
    """`docker ARGS` run, its output as text; None where Docker did not answer
    in `timeout` seconds. Docker not being installed is no silence: its
    FileNotFoundError is raised, as answered()'s is."""
    try:
        return _run(args, timeout)
    except subprocess.TimeoutExpired:
        return None


def answered(*args: str, timeout: float = DOCKER_TIMEOUT) -> subprocess.CompletedProcess:
    """docker() for a step of a scenario's own, where an answer is needed to go
    on: raises DockerSilent (a HARNESS-ERROR, never a verdict on the device)
    where Docker gave none in `timeout` seconds. Docker not being installed is
    not silence: its OSError is raised as it is."""
    try:
        return _run(args, timeout)
    except subprocess.TimeoutExpired:
        raise DockerSilent(f"Docker did not answer in {timeout:g} s: docker {' '.join(args[:3])}") from None


# What Docker says of a container or an image it does not have, in any case:
# "No such container: x" from most commands, "no such object: x" from an
# inspect (Docker 29's words, seen; "Error: No such object: x" before),
# "No such image: x".
NOT_THERE = re.compile(r"\bno such (?:container|object|image)\b", re.IGNORECASE)


# `docker inspect` of a container by its name. The type is named: a Beken
# instance's network has its device container's name, and once the container is
# gone a bare inspect finds the network (a template error, not "no such").
INSPECT_CONTAINER = ("inspect", "--type", "container")


def not_there(said: str | None) -> bool:
    """Whether a Docker call's error output `said` says what it named does not
    exist: one place for every check of it, as Docker's words differ by command
    and by version (NOT_THERE)."""
    return bool(said) and NOT_THERE.search(said) is not None


def docker_timed_out(error: BaseException) -> bool:
    """Whether `error` is a `docker ...` call a suite made itself, outside this
    module's bounded ones, that ran out of time: silence like DockerSilent."""
    if not isinstance(error, subprocess.TimeoutExpired):
        return False
    command = error.cmd if isinstance(error.cmd, (list, tuple)) else str(error.cmd).split()
    return bool(command) and command[0] == "docker"


def docker_missing(error: BaseException) -> bool:
    """Whether `error` is the `docker` binary not being found (Docker is not
    installed, or not on the PATH): a call of the suite's own that could not run."""
    return isinstance(error, FileNotFoundError) and error.filename == "docker"


def docker_failure(error: BaseException, also: tuple[type[BaseException], ...] = ()) -> bool:
    """Whether `error` is a Docker failure, which is no verdict on a device but
    the harness's: DockerSilent, a `docker` call of the suite's own that ran out
    of time (docker_timed_out) or found no `docker` to run (docker_missing:
    raised as it is by docker() and answered(), never a DockerSilent), or one
    of the `also` kinds, a helper's own commands' (the Beken person's
    beken-emu.sh failing or running out of time)."""
    return isinstance(error, (DockerSilent, *also)) or docker_timed_out(error) or docker_missing(error)


def docker_tried(*args: str, timeout: float = DOCKER_TIMEOUT,
                 until: float | None = None) -> subprocess.CompletedProcess | None:
    """docker() made up to TRIES times, PAUSE seconds apart, while it does not
    answer; None where it never did, or where `until` (a time.monotonic()) came
    first: no call outlasts it."""
    for attempt in range(TRIES):
        if attempt:
            time.sleep(PAUSE)
        left = None if until is None else until - time.monotonic()
        if left is not None and left <= 0:
            return None
        found = docker(*args, timeout=timeout if left is None else min(timeout, left))
        if found is not None:
            return found
    return None


def stop(*names: str, grace: int = STOP_GRACE) -> bool:
    """Each container of `names` stopped (one not there is stopped already),
    and gone - they run with --rm - before one of the same name is started.
    Whether any was there to stop. Raises DockerSilent where Docker does not
    answer or one is still there: a container is never started over a live
    one. The whole is given `grace` for each name and STOP_EXTRA besides, the
    sleeps between tries and polls included: whatever Docker does, it ends within
    that and one pause of them."""
    if not names:
        return False   # nothing to stop: no Docker call to hang on
    until = time.monotonic() + grace * len(names) + STOP_EXTRA
    there = False
    for name in names:
        done = docker_tried("stop", "-t", str(grace), name, timeout=grace + DOCKER_TIMEOUT, until=until)
        if done is None:
            raise DockerSilent(f"Docker did not answer stopping {name}")
        there = there or done.returncode == 0
    pattern = "|".join(names)
    for _ in range(30):
        found = docker_tried("ps", "-aq", "--filter", f"name=^({pattern})$", until=until)
        if found is None:
            raise DockerSilent(f"Docker did not answer whether {pattern} are gone")
        if not found.stdout.strip():
            return there
        time.sleep(1)
    raise DockerSilent(f"{pattern} still there after a stop")


def stopped_if_it_can(*names: str) -> str | None:
    """stop() for a clean-up after a result is recorded, which never replaces
    that result: what went wrong (any error, not only Docker's), or None."""
    try:
        stop(*names)
    except Exception as exc:  # noqa: BLE001 - a clean-up never raises, whatever failed
        return str(exc) or repr(exc)
    return None


def remove(name: str) -> None:
    """The container `name` removed, forced (one not there, or being removed
    already, is removed). Raises DockerSilent where Docker does not answer, or
    fails and the container is still listed, all within STOP_EXTRA seconds and
    the pauses between tries."""
    until = time.monotonic() + STOP_EXTRA
    done = docker_tried("rm", "-f", name, until=until)
    if done is None:
        raise DockerSilent(f"Docker did not answer removing {name}")
    if done.returncode and not not_there(done.stderr) and "already in progress" not in done.stderr:
        # Not what it says of a container that is gone: asked whether it is.
        listed = docker_tried("ps", "-aq", "--filter", f"name=^{name}$", until=until)
        if listed is None or listed.stdout.strip():
            raise DockerSilent(f"Docker could not remove {name}: {done.stderr.strip()}")


class Silence:
    """The first error a scenario's helper thread met: a person's join or home,
    a switch of the device. A helper has no one to raise to, so it ends at the
    first and leaves it here; the scenario raises it at its end (raise_if),
    after its clean-up, so it is never judged without the join or home the
    helper never delivered.

    A Docker failure (docker_failure, with the `also` kinds of the helper's
    own commands: the Beken person's beken-emu.sh failing or running out of
    time) is kept as a DockerSilent, which the suites' catch-alls give a
    HARNESS-ERROR, its message saying which kind of call it was and the
    error met as its `__cause__`. Any other error is kept as it is, with its
    trace: the suite's own error verdict, a bug in the helper. One that is no
    Exception (a SystemExit, a KeyboardInterrupt) is wrapped in a
    RuntimeError, so the catch-all, which takes Exceptions only, writes its
    row rather than the batch dying of "a worker died"; BatchStopping is kept
    as it is. Only the first error decides the verdict; a Docker failure
    after a first that was none is kept on it as `helper_later_error` (its
    repr), which the catch-all (fault_verdicts.judged_error) and ended() put
    in the scenario's notes."""

    def __init__(self) -> None:
        self.error: BaseException | None = None

    def note(self, error: BaseException, also: tuple[type[BaseException], ...] = ()) -> bool:
        """`error` kept if it is the first. Whether it is a Docker failure."""
        silent = docker_failure(error, also)
        if self.error is not None and silent and not hasattr(self.error, "helper_later_error") \
                and not isinstance(self.error, DockerSilent):
            # A Docker failure after a first that was none: the verdict stays the first's, this is said.
            self.error.helper_later_error = repr(error)   # type: ignore[attr-defined]
        if self.error is None:
            if isinstance(error, DockerSilent) or (not silent and isinstance(error, (Exception, BatchStopping))):
                self.error = error
            elif not silent:   # no Exception: wrapped, as the class says
                self.error = RuntimeError(f"a helper ended with {error!r}")
                self.error.__cause__ = error
            else:
                call = "Docker call" if docker_timed_out(error) or docker_missing(error) else "beken-emu.sh call"
                self.error = DockerSilent(f"a helper's {call} failed: {error!r}")
                self.error.__cause__ = error
        return silent

    def watching(self, step: Callable[[], object], also: tuple[type[Exception], ...] = ()) -> bool:
        """`step()` run: whether it ended without an error. Any error is kept
        and not raised, for raise_if; so is one that is no Exception (a
        SystemExit, a KeyboardInterrupt in the helper), which would else end
        the thread with the scenario never told; note() wraps it."""
        try:
            step()
        except BaseException as exc:  # noqa: BLE001 - kept for the scenario to raise
            self.note(exc, also)
            return False
        return True

    def _waited_for(self, helper: threading.Thread) -> None:
        """`helper` waited for, at most PERSON_ENDS seconds; one still alive
        then is at a Docker call that has not answered, which may yet fail
        unseen: noted as silent."""
        helper.join(PERSON_ENDS)
        if helper.is_alive():
            self.note(DockerSilent(f"the person was still at a call after {PERSON_ENDS:g} s"))

    def raise_if(self) -> None:
        if self.error:
            raise self.error

    def joined(self, helper: threading.Thread) -> None:
        """The scenario's end, for its helper thread: `helper` waited for
        (_waited_for), and its first error raised (raise_if). Called before
        the scenario records anything, so the one row is the harness's error
        and no device verdict comes first."""
        self._waited_for(helper)
        self.raise_if()

    def ended(self, helper: threading.Thread, done: threading.Event, notes: dict | None = None,
              say: Callable[[str], object] | None = None) -> None:
        """For a scenario whose work raised: `done` set and `helper` waited for
        (_waited_for), so it never goes on into the next scenario on the same
        emulator with a join or a power cycle nothing asked for. Raises
        nothing: the work's error is the one the scenario is judged by; the
        helper's own stays in `error`, said (`say`) and kept in the scenario's
        `notes` as helper_error, so it is not lost."""
        done.set()
        self._waited_for(helper)
        if self.error is not None:
            if notes is not None:
                notes.setdefault("helper_error", repr(self.error))
                if later := getattr(self.error, "helper_later_error", None):
                    notes.setdefault("helper_later_error", later)
            if say is not None:
                with contextlib.suppress(Exception):   # saying it is part of the clean-up
                    say(f"HARNESS: the helper's own error, with the work's: {self.error!r}")

    @contextlib.contextmanager
    def helping(self, helper: threading.Thread, done: threading.Event, notes: dict | None = None,
                say: Callable[[str], object] | None = None) -> Iterator[None]:
        """Around the scenario's work, both suites alike: `helper` is started
        here, so that every way out of the block ends it. Where the work
        raised, its error stands and the helper's own goes to `notes` and
        `say` (ended); else the helper's first error is raised after
        (joined). A helper the work already joined (the Espressif keep(),
        before its row) is joined again at no cost."""
        helper.start()
        try:
            yield
        except BaseException:
            self.ended(helper, done, notes=notes, say=say)
            raise
        done.set()
        self.joined(helper)


def cleaned_up(say: Callable[[str], object], *steps: Callable[[], object]) -> None:
    """Each of `steps` run, a clean-up's: one that fails is said, never raised
    and never in the way of those after it, so a result is never replaced by
    its clean-up failing and a cloud's turn is always given back."""
    for step in steps:
        try:
            step()
        except Exception as exc:  # noqa: BLE001 - whatever failed, the rest still run
            with contextlib.suppress(Exception):   # saying it is part of the clean-up
                say(f"clean-up failed: {exc!r}")


# container_identity() of a container that is not there.
GONE = ""

# How long, and how many tries, a read made inside a clean-up is given: it
# must not hold the clean-up's other steps up for minutes.
QUICK = 10

# How often a run's emulator is looked at while the run goes (watching()).
POLL = 2.0


def container_file(container: str, path: str, quick: bool = False) -> str | None:
    """The text of `path` in the running `container`: empty where the
    container or the file is not there (nothing was logged yet, or the
    container is gone, which container_identity says); None where Docker did
    not say, whatever tries, or the container is stopped - the file is
    unknown, which is not empty. `quick`, for a clean-up: one try, QUICK
    seconds."""
    if quick:
        found = docker("exec", container, "cat", path, timeout=QUICK)
    else:
        found = docker_tried("exec", container, "cat", path)
    if found is None:
        return None
    if found.returncode == 0:
        return found.stdout
    # A container stopped is not one gone: its log is unknown, not empty. The file not there is
    # cat's ENOENT, in the container.
    return "" if not_there(found.stderr) or "No such file or directory" in found.stderr else None


def container_identity(name: str) -> str | None:
    """The Docker id and start time of the container `name`, which are
    another's once it is started again (a `docker restart` keeps the id, and
    starts it at another time); GONE where Docker says there is none, and None
    where it could not say (no answer in time, the daemon failing): the one is
    a fact about the emulator, the other nothing known of it."""
    found = docker(*INSPECT_CONTAINER, "-f", "{{.Id}} {{.State.StartedAt}}", name)
    if found is None:
        return None
    if found.returncode == 0:
        return found.stdout.strip() or None
    return GONE if not_there(found.stderr) else None


class EmulatorStarts:
    """Whether an emulator's container was started again, during a scenario, by
    anything but the suite - a `docker stop` of a batch's emulators under it,
    say - and the router's DHCP log across the restarts the suite itself makes.
    Both suites alike.

    The log (dnsmasq.log) lives in the container's /run, as long as the
    container. A restart from outside leaves a partial record, which must not
    be judged as the device's names, and the fault may have landed on the
    restart: the scenario is told apart (fault_verdicts.restarted_verdict), not
    judged on the device. A log that could not be read is no empty one:
    `log_unread` says so (and stays said, once it is: the scenario is the
    harness's error), where the read was for the judging or for anything else.
    A run's poll that died (`watch_failed`) leaves its restarts unwatched: the
    same, the scenario is the harness's error.

    The suite calls seen() wherever the emulator should be up, and starting()
    before it starts it, or starts it again; a run that does (watching()) is
    looked at every POLL seconds while it goes, and every run is looked at
    before it starts (before_run), so that a scenario whose emulator is lost
    from outside ends then and does not try its runs again. What counts as
    outside, by what seen() finds:
    - another container than the last seen, with no restart expected (by
      starting()), or none at all: outside. A look made as the suite is about
      to start one (`starting`) finds none expected only where the last look
      found none: one that was there and is gone since crashed, or was removed.
      `ever_up` says whether any was seen: with none, it never came up.
    - the restart the suite expects is the first container that is not the one
      last seen: it is the suite's own and the expectation is used up, so a
      later one - an outside `docker restart` in the middle of the run - is
      outside. A look at the container as it was, or at none while the suite
      restarts it (`polling`, in the run), leaves the expectation as it is. A
      look at the end that finds the expectation never used up says
      `start_unseen` where no container is there, and `run_never_started`
      where the container stands as it was (the tool refused before its own
      stop: a --from kept for another, a missing .env): the harness's failure
      either way, not an outside restart, which a look at the end finding
      none with none expected is. The expectation is the suite's own start
      (starting()), or a look made as a run begins (seen(starting=True)) that
      found none, which a run is to start: none there at the end is then
      `start_unseen` too - which restarted_verdict gives as emulator_never_up
      where no container was ever seen, a run whose tool refused before it
      started the emulator and one whose start failed not told apart.
    - `start_unseen` and `run_never_started`, once set, stay set for the scenario
      (a later look that finds a container does not clear them); a look at the
      end drops only the expectation, so that no later restart is taken for the
      start the suite was making.
    - Docker not answering: nothing known; the last seen stands. The look at
      the end is tried TRIES times, PAUSE seconds apart, as the judging reads
      are; one in the middle of a run, or at a start, is one try. If the look
      that judges a scenario (the one at its end) still gets none, that is no verdict
      either: `end_unseen` says the end was not seen, and the scenario is the
      harness's error (restarted_verdict), as for a router's log unread
      (and, with no look ever answered, not as no container ever came up).
    - a stop of the suite's own that was not confirmed (not_started(): Docker
      did not say the container was gone) leaves what is there unknown: a
      container gone at the look at its end is no outside restart then, and
      `stop_unconfirmed` makes the scenario the harness's error.
    - the first look: whatever container is there is the scenario's own.
    A container put there from outside between starting() and the suite's own
    new one cannot be told from it: starting() looks first, which leaves a
    window of the suite's own stop and start. Two starts of the emulator with
    no starting() between look like an outside restart, which before_run ends
    the scenario on: every restart of the suite's own, a prep's and a check's
    too, says starting() first."""

    def __init__(self, identity: Callable[[], str | None], read_log: Callable[[], str | None]):
        self._identity, self._read_log = identity, read_log
        self._lock = threading.Lock()
        self._saved: list[str] = []
        self._first = True
        self._expected = False
        self.known: str | None = None
        self.outside = False
        self.ever_up = False
        self.start_unseen = False   # a start the suite made was never seen, at the look at its end
        self.run_never_started = False   # the tool refused before its own stop: the container stands as it was
        self.stop_unconfirmed = False   # a stop of the suite's own that Docker did not confirm (not_started)
        self.device_ended = False   # the device's own supervisor ended its container: a brick (ended_by_device)
        self.end_unseen = False   # the look at the end, which judges the scenario, got no answer
        self.log_unread = False
        self.watch_failed: Exception | None = None   # the poll thread died: restarts in its run unwatched

    def seen(self, starting: bool = False, polling: bool = False) -> None:
        """Look at the emulator now. `starting`: the suite is about to start
        it, so none yet is as it should be - if the last look found none too -
        and the container then is its own. `polling`: a look in the middle of a
        run, which may find none as the suite restarts the emulator."""
        with self._lock:   # one look at a time: the poll's, the end's, the start's
            ending = not (starting or polling)
            now = self._identity()
            for _ in range(TRIES - 1 if ending else 0):
                # The look that judges the scenario is tried again, as the judging reads are
                # (docker_tried): one slow inspect is no HARNESS-ERROR for a healthy scenario.
                if now is not None:
                    break
                time.sleep(PAUSE)
                now = self._identity()
            if now is None:
                self.end_unseen = self.end_unseen or ending   # the last look at the end is the one that counts
                return
            if ending:
                self.end_unseen = False
            if now == GONE:
                if starting and self.known in (None, GONE):
                    self._expected = True
                elif ending and self._expected:
                    self.start_unseen = True   # the suite's own start failed: none came up
                elif self.stop_unconfirmed:
                    pass   # the suite's own stop may have taken it: not an outside restart (restarted_verdict)
                elif self.device_ended:
                    pass   # the device's own end, its flash bricked (ended_by_device)
                elif not (polling and self._expected):
                    self.outside = True
            else:
                self.ever_up = True
                changed = now != self.known
                if changed and not (self._first or self._expected):
                    self.outside = True
                if changed:
                    self._expected = False   # the suite's own, used up
            self._first = False
            self.known = now
            if ending:
                # A look at the end: a start the suite made that was never seen is its own
                # failure (start_unseen), and is not kept for a later restart.
                # A container gone is a start that failed after the stop; the one stood there
                # unchanged is a tool that refused before its own stop (a --from kept for
                # another, a missing .env): the run never reached its start.
                if self._expected:
                    if now == GONE:
                        self.start_unseen = True
                    else:
                        self.run_never_started = True
                self._expected = False

    @contextlib.contextmanager
    def watching(self, every: float | None = None) -> Iterator[None]:
        """Around a run of the tool, which may start the emulator itself: it is
        looked at every `every` seconds meanwhile, so that the restart the suite
        expects is the first new container and not any that follows."""
        every = POLL if every is None else every
        over = threading.Event()

        def poll() -> None:
            try:
                while not over.wait(every):
                    self.seen(polling=True)
            except Exception as exc:  # noqa: BLE001 - kept for the verdict, said, not lost with the thread
                self.watch_failed = exc
                print(f"emulator watch ended: {exc!r}", file=sys.stderr, flush=True)
        thread = threading.Thread(target=poll, daemon=True)
        thread.start()
        try:
            yield
        finally:
            over.set()
            thread.join()   # its look in hand is bounded by Docker's own timeout: none is left to come late

    def before_run(self, starting: bool = False) -> None:
        """A look before each run of the tool, the first and every one again,
        by both suites alike: `starting`, a run that may start the emulator
        itself (seen(starting=True)); else a look between runs, made as one in
        the middle of a run is. Raises EmulatorLost where this look, or any
        before it, found the emulator started again from outside, or gone. One
        try, bounded by Docker's timeout: Docker not answering is nothing
        found, and the run goes on."""
        self.seen(starting=starting, polling=not starting)
        if self.outside:
            raise EmulatorLost("the emulator was started again from outside, or is gone: no run is made at it")

    def _log(self) -> str:
        text = self._read_log()
        if text is None:
            self.log_unread = True
            return ""
        return text

    def starting(self) -> None:
        """The suite is about to start the emulator, or stop it and start it
        again: what stands is looked at first (another container put there
        since the last look is not the suite's), the router's log so far is
        kept for the names asked before, and the next container is expected."""
        self.seen(starting=True)
        self._saved.append(self._log())
        with self._lock:
            self._expected = True

    def not_started(self) -> None:
        """The start starting() expected was never made - the suite's own stop
        before it failed: the expectation is dropped, so the look at the end
        does not take it for a start that was never seen (start_unseen), which
        is for one the suite made. Whether the container is still there is not
        known (the stop may have taken it): `stop_unconfirmed` stays set, and a
        container gone at the look at the end is not taken for an outside
        restart but is the harness's error (restarted_verdict)."""
        with self._lock:
            self._expected = False
            self.stop_unconfirmed = True

    def ended_by_device(self) -> None:
        """The suite has found the device cannot start - a power cut in a
        brick window, its flash's loader refused (the ESP8266's bekensim
        then stops, and the supervisor with it, its container gone): a
        container gone from now on is the device's own end, not an outside
        one. A container started again from outside is still that."""
        with self._lock:
            self.device_ended = True

    def stopped_by_suite(self, stop: Callable[[], object]) -> None:
        """The suite's own stop of the emulator, `stop()`, made so that a stop
        Docker did not confirm (DockerSilent) is told as not_started() and
        raised on: every stop of the suite's own that its scenario goes on
        from - the Espressif LOSTAPP stop, the Beken reset - goes through
        here, so that none can leave it unsaid. Where the suite is about to
        start the emulator again it calls starting() before, as for any start:
        not_started() then drops the expectation."""
        try:
            stop()
        except DockerSilent:
            self.not_started()
            raise

    def dhcp_log(self) -> str:
        """The router's log across the suite's own restarts: what was kept,
        then the container's now."""
        return "".join(self._saved) + self._log()


def starts_of(container: str, log_path: str) -> EmulatorStarts:
    """The EmulatorStarts of `container`, its router's log at `log_path` in it."""
    return EmulatorStarts(lambda: container_identity(container), lambda: container_file(container, log_path))
