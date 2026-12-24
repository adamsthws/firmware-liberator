# Review: tests/run.py, a run that loses a worker ends (three commits)

1 bug, 3 should-fix, 5 nits. The unit suite was not run for this review.
Findings marked *shown* were reproduced with small scripts that call the
branch's own functions, or multiprocessing alone, on Linux with Python 3.12;
those marked *read* come from the code only. Commands run from the root of a
checkout of the branch.

## Bug

### 1. A new test takes away its worker's groups folder - `tests/repo/test_test_runner.py:58-67`, `tests/run.py:378,431` (shown)

`test_a_number_given_is_obeyed_short_of_memory_or_not` calls `run.main()` in
the worker's own process. `main` overwrites `AUTOFLASH_TEST_GROUPS` and then
deletes it. Every later test in that worker finds none, so `note_group` notes
nothing: a C build left by a worker that is stopped or killed after that is
not killed at the run's end, nor when the run is killed. Nothing fails to say
so, and which tests are affected changes with the order.

    python3 -B - <<'P'
    import os, sys, tempfile
    from pathlib import Path
    from unittest import mock
    sys.path.insert(0, "tests")
    import run
    from tests import subprocesses as s
    os.environ[s.GROUPS] = "/the/runs/folder"
    with tempfile.TemporaryDirectory() as f, mock.patch.object(run, "TIMES", Path(f) / "t"), \
         mock.patch.object(run, "setup_path"), mock.patch.object(run, "collect", return_value=([], [])), \
         mock.patch.object(run, "Worker"):
        run.main(["-j", "3"])
    print(os.environ.get(s.GROUPS), s.note_group(os.getpid()))
    P

prints `None None`.

Fix: `mock.patch.dict(os.environ)` in that test's `with`.

## Should-fix

### 2. Run killed outright: a worker can kill itself before older groups - `tests/subprocesses.py:127-133`, `tests/run.py:219-226` (shown)

"The last noted first" puts a worker after its *own* builds, but a worker that
took a stopped worker's place is noted after everything the stopped one left.
Killing in that order it reaches itself first, and what is older lives on.
With `-j 1`, after one test is stopped at `--timeout`, a SIGKILL to the run
leaves that test's build and children running. With more workers, the same is
true of whatever was noted before the oldest worker still alive. The commit
and the docstring ("with all the run started") claim otherwise.

    python3 -B - <<'P'
    import os, subprocess, sys, tempfile, time
    from pathlib import Path
    from tests import subprocesses as s
    d = Path(tempfile.mkdtemp())
    def note(p): (d / str(p.pid)).write_text(s.started(p.pid)); time.sleep(.05)
    old = subprocess.Popen(["sleep", "60"], start_new_session=True); note(old)
    new = subprocess.Popen([sys.executable, "-B", "-c", "import sys, time; from pathlib import Path; "
        "from tests import subprocesses as s; time.sleep(1); s.kill_groups(Path(sys.argv[1]))", str(d)],
        start_new_session=True); note(new)
    print(new.wait(), "older still running:", old.poll() is None); old.kill()
    P

prints `-9 older still running: True`.

Fix: kill a stopped worker's own group when it is replaced, and have every
worker's group sort after every build (its mark's time set to 0, say). Keeping
only its own group for last is not enough: two workers could kill each other
before either reaches an older build. Add a test: `-j 1 --timeout 2`, one test
that hangs with a child, then another that hangs, then SIGKILL.

### 3. A worker that dies just after its result: the next test is blamed - `tests/run.py:254-258,276-287,401` (shown)

`hear` drops a worker from `ended` when its last result was read in the same
round, and `main` then gives it the next test. The send fails, the error is
suppressed, and `task` stays set. The next round reports that test as "Its
process ended before the test did", though it never started. The status is
rightly not 0, but naming the right test is the point of the change.

    cat > /tmp/late.py <<'P'
    import collections, multiprocessing, sys
    sys.path.insert(0, "tests")
    import run
    def one(p): p.recv(); p.send(("first", 1, [], 0, 0.1))
    if __name__ == "__main__":
        c = multiprocessing.get_context("spawn"); w = run.Worker.__new__(run.Worker); w.pipe, t = c.Pipe()
        w.process = c.Process(target=one, args=(t,)); w.process.start(); t.close()
        q = collections.deque(["first", "second"]); w.give(q); w.process.join()
        run.hear([w]); w.give(q); print(run.hear([w])[1][0].task)
    P
    python3 -B /tmp/late.py

prints `second`.

Fix: in `give`, when the send raises OSError, put the test back
(`appendleft`) and set `task` to None: the report then says "a worker with no
test". A line naming the last test that worker finished would help more.

### 4. Windows with 32 cores or more: the default stops the run at once - `tests/run.py:277,331` (read; not run on Windows)

`hear` passes every worker's pipe to `connection.wait`. On Windows that calls
`WaitForMultipleObjects`, which takes at most 63 handles, as the standard
library notes beside `ProcessPoolExecutor`'s limit of 61 workers. Two a core
on 32 cores is 64, where about 47 GiB is free, or none can be told; `-j 64`
does it too. The error is raised in `main`, so no test's result is reported.
The old Pool waited so only in a helper thread.

    grep -n -B4 '_MAX_WINDOWS_WORKERS =' "$(python3 -c 'import concurrent.futures.process as p; print(p.__file__)')"
    grep -n -A8 'def _exhaustive_wait' "$(python3 -c 'import multiprocessing.connection as c; print(c.__file__)')"

(Seen in 3.12's source; later versions were not checked.)

Fix: no more than 61 workers on Windows, `-j` included.

## Nits

5. **`tests/run.py:282` - `recv` has no limit (shown with multiprocessing
   alone).** A worker killed part way through sending a result too big for the
   pipe, while a process it *forked* still holds the pipe, leaves `recv`
   waiting until that process ends; the `--timeout + 15` check is not reached
   meanwhile. In a trial with a child living 6 s, `recv` returned after 6.0 s.
   Programs started with `subprocess` do not hold the pipe (`close_fds`), and
   the forks in today's tests are waited for, so no present test does this.
   Fix: say so in the comment at line 274, or make the pipe not inheritable
   across what can be controlled and accept the rest.

6. **`tests/subprocesses.py:117-121` - one way to another's group (shown;
   older than this branch).** With no process under the noted ID, the group is
   killed whatever start was noted. The docstring's reason holds only while
   the group has lived on. If it ended whole, its ID went to a new process
   that made a group of that ID and then ended with children left, those
   children are killed: `kill_group(id, "a different start")` returned True
   and killed one. It needs an ID reused within one run, by the same user, by
   a group without its leader. Fix: correct the docstring; or remove a build's
   mark once its group is seen to be empty.

7. **`tests/run.py:236-237` - an idle worker may leave before it has cleaned up
   (read).** When the run dies, the idle worker's main thread gets EOFError
   and returns while its daemon thread is still killing groups; the process's
   exit ends that thread. More likely on macOS, where each group costs a `ps`.
   Fix: join the thread there instead of returning.

8. **`tests/run.py:313-326` - a container's memory limit is not read (read).**
   `/proc/meminfo` gives the host's memory inside a container with `--memory`,
   so there the default is as before and can still exceed the limit. Nothing
   in the repository runs the suite so. Fix: read cgroup v2's `memory.max` less
   `memory.current`, or have docs/testing.md say it is the computer's memory.

9. **`tests/run.py:314` - "without swapping" is too strong for macOS (read).**
   Inactive pages include programs' own data, which must be compressed or
   swapped to be taken. Fix: "about what programs can still take".

## Checked, and sound

- A worker's or a build's group is killed only if noted by this run and, where
  its leader exists, only if the start time matches. Workers are killed through
  their Process object, before they are reaped.
- Every test leaves `waiting` by a result, or with an error reported. No path
  was found to status 0 with a test not run, nor to one counted twice.
- `-j 0` was an error before too (Pool refuses it); nothing in the repository
  calls it so.
- Nothing newer than Python 3.10 is used, and the start method is always spawn.
