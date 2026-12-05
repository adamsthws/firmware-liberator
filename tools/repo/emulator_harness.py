"""What both fault suites (Espressif and Beken) share of an emulator's
container: Docker calls that cannot hang, and stopping a container for
certain.

The suites still call Docker themselves for what is theirs alone (a fault
brought on the computer's container, say); what they stop of the emulator's
container goes through here. A batch ending its containers when it is told to
stop is batch_workers'.
"""
from __future__ import annotations

import contextlib
import re
import subprocess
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


def not_there(said: str | None) -> bool:
    """Whether a Docker call's error output `said` says what it named does not
    exist: one place for every check of it, as Docker's words differ by command
    and by version (NOT_THERE)."""
    return bool(said) and NOT_THERE.search(said) is not None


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


# How long, and how many tries, a read made inside a clean-up is given: it
# must not hold the clean-up's other steps up for minutes.
QUICK = 10


def container_file(container: str, path: str, quick: bool = False) -> str | None:
    """The text of `path` in the running `container`: empty where the
    container or the file is not there (nothing was logged yet, or the
    container is gone); None where Docker did not say, whatever tries, or the
    container is stopped - the file is unknown, which is not empty. `quick`,
    for a clean-up: one try, QUICK seconds."""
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
