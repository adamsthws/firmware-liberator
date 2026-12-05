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
import time
from collections.abc import Callable

# How long one call to Docker may take; a longer one is no answer.
DOCKER_TIMEOUT = 60

# How many times a call Docker did not answer is made, and how long apart.
TRIES = 3
PAUSE = 2

# How long a stop gives a device to keep its flash as it stops, in seconds,
# whichever suite stops it.
STOP_GRACE = 30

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
