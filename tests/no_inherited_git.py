"""The tests' git acts on the repository it is run in, and on nothing else.
Each test package switches this on (its __init__.py calls install()), so it
holds however the tests are run - tests/run.py, or `python -m unittest
discover -s tests` as the workflows run them.

git hands its own variables to what it runs - a hook, `git rebase --exec` -
and a GIT_DIR, GIT_WORK_TREE or GIT_INDEX_FILE among them names a repository
whatever the working directory: a test that makes a throwaway repository with
`git init`, `git config` and `git commit` then writes in the real one
instead. So none of the GIT_ variables the tests were started with is kept,
and neither the user's nor the system's git config is read: a test's git
sees only the repository it is run in, and what the test sets itself.
"""

from __future__ import annotations

import os


def install() -> None:
    for key in [key for key in os.environ if key.startswith("GIT_")]:
        del os.environ[key]
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
