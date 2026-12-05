"""Fakes of an emulator's container for the fault suites' tests, shared by both
families' and the harness's."""
from __future__ import annotations

from types import SimpleNamespace

from tools.repo import emulator_harness

# What a bare `docker inspect NAME` says where NAME's container is gone and a
# network of the same name is left (a Beken instance's): it inspects the network.
NETWORK_INSPECTED = ('template parsing error: template: :1:2: executing "" at <.State.Running>: '
                     'map has no entry for key "State"')


def containers(*ids, logs=None):
    """EmulatorStarts seeing the emulator as each of `ids` in turn, the last
    again and again (emulator_harness.GONE: none; None: Docker did not say),
    its router's log each of `logs` in turn, the last again (default: empty)."""
    seen, texts = list(ids), list(logs if logs is not None else [""])
    return emulator_harness.EmulatorStarts(lambda: seen.pop(0) if len(seen) > 1 else seen[0],
                                           lambda: texts.pop(0) if len(texts) > 1 else texts[0])


def looked(starts):
    """Whether, looked at now, the emulator was started again by anything but the suite."""
    starts.seen()
    return starts.outside


def gone_beside_its_network(command, **_):
    """subprocess.run for `docker inspect` of a container gone where a network of
    its name is left: Docker answers as the type it is asked for."""
    asked = command[command.index("--type") + 1] if "--type" in command else None
    said = f"Error: No such container: {command[-1]}" if asked == "container" else NETWORK_INSPECTED
    return SimpleNamespace(returncode=1, stdout="", stderr=said)
