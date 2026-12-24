"""zig's cache of this checkout filled before its tests are run:

    python -m tests.fill_zig_cache

Where zig is the C compiler (test_helper_core.compiler), the first build in
an empty cache makes zig's own libraries too, the sanitizers' among them: 26
seconds of one core, which on a busy machine passes a test's BUILD_TIMEOUT,
where each build after it takes under one. So tools/repo/remote_tree.py's
`send` runs this in each tree it makes, with FILL_TIMEOUT for that build and
no test's clock running; the tests keep to theirs. It builds one of the
tests' programs as they build it, so what it leaves is what they need.

Says what it did in a line. Never a failure of its own: a build that fails,
or hangs and is stopped whole (subprocesses.run_whole), is said, and the
tests' own builds then judge it.
"""

import tempfile
import time
from pathlib import Path

from tests.repo import test_helper_core as core

# Seconds for the build, however busy the machine: its 26 s of one core, at a
# load of 25 on 4 cores, are under three minutes.
FILL_TIMEOUT = 300.0
PROGRAM = "core_tests"


def fill() -> str:
    """The cache filled, where zig is the compiler here: what was done, said."""
    cc = core.compiler()
    if cc is None or "ziglang" not in cc:
        return "no zig cache needed"
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="fill-zig-cache-") as work:
        command = core.build_command(PROGRAM, Path(work) / PROGRAM)
        try:
            done = core.build(cc, command, PROGRAM, started + FILL_TIMEOUT)
        except AssertionError as stopped:
            return f"zig's cache not filled: {str(stopped).splitlines()[0]}"
    if done.returncode:
        return f"zig's cache not filled: {PROGRAM} does not build"
    return f"zig's cache filled in {time.monotonic() - started:.0f} s"


if __name__ == "__main__":
    print(fill())
