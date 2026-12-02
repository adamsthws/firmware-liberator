#!/usr/bin/env python3
"""Claude Code's PreToolUse hook on its Bash tool (.claude/settings.json): a
command whose `pgrep -f` or `pkill -f` would find itself is refused, with what
to do instead (tools/repo/self_matching.py says how it is told).

Claude Code runs each command in a shell whose own command line holds the
command, and ssh runs a quoted command in a shell holding it: a pattern
written there as plain text matches that shell, and a wait on it never ends.
Seen: such waits left running for many hours on shared test machines.

The hook's input is a JSON object on stdin, the command in its
tool_input.command. Exit status 2 refuses the command, Claude being told
why from stderr; 0 lets it run. Anything else - input it cannot read, a bug
here, a module that will not load - exits 1, which lets the command run too,
Claude Code showing the error, so a broken check never stops work: only a
deliberate refusal exits 2.
"""

from __future__ import annotations

import os
import sys

# Run as a script, Python puts this file's folder first on sys.path, where a
# file named as a standard module (json.py, re.py) would be imported in its
# place: taken off before anything is imported.
if __name__ == "__main__" and sys.path and os.path.realpath(sys.path[0] or os.curdir) == os.path.dirname(
        os.path.realpath(__file__)):
    del sys.path[0]

import importlib.util  # noqa: E402 - after sys.path is put right
import json  # noqa: E402
import traceback  # noqa: E402
from pathlib import Path  # noqa: E402

REFUSED, BROKEN = 2, 1


def main() -> int:
    try:
        command = json.load(sys.stdin)["tool_input"]["command"]
    except (ValueError, KeyError, TypeError) as error:
        print(f"claude_bash_guard: no command in the hook's input ({error!r})", file=sys.stderr)
        return BROKEN
    if __package__ in (None, "") and "tools" not in sys.modules:
        # Run as a script: the checkout's tools package, by its path, so that
        # nothing is put on sys.path and no other package named tools is
        # taken for it.
        top = Path(__file__).resolve().parents[2] / "tools"
        spec = importlib.util.spec_from_file_location("tools", top / "__init__.py",
                                                      submodule_search_locations=[str(top)])
        package = importlib.util.module_from_spec(spec)
        sys.modules["tools"] = package
        spec.loader.exec_module(package)
    from tools.repo import self_matching
    found = self_matching.found_in(command) if isinstance(command, str) else []
    if not found:
        return 0
    print("\n".join(dict.fromkeys(self_matching.advice(each) for each in found)), file=sys.stderr)
    return REFUSED


if __name__ == "__main__":
    try:
        status = main()
    except Exception:   # a bug, or a module that will not load: never a refusal
        traceback.print_exc()
        status = BROKEN
    sys.exit(status)
