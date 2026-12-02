#!/usr/bin/env python3
"""An emulated computer's copy of the checkout, as emulator-room.sh's
copy_checkout makes it: in Python, the same on every computer, where the copy
needed GNU's rsync, sed and find before - none of them macOS's.

    copy_checkout.py SRC DEST LIST

LIST names the files to copy, NUL-separated, as git ls-files -z gives SRC's.
Each is copied as rsync -a --files-from copies it: the folders it is in made
with SRC's modes and times, its own mode, group and time kept, a link copied
as a link, one whose size and time are DEST's already left as it is, and one
listed but no longer in SRC passed over. Then what DEST has that SRC's list
does not goes: a top-level name the list has nothing under, whole (made
writable first: an old copy's read-only toolchain would refuse a file at a
time), and any other file or link the list does not name. DEST's own
captures/, .venv/ and .python/ are never touched.
"""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile

# The copy's own, never the checkout's: a run's captures, and the tool's Python.
KEPT = (b"captures", b".venv", b".python")


def same_attributes(path: bytes, of: os.stat_result, exact_time: bool = False) -> None:
    """PATH given OF's group (where this user may), mode and time, as rsync -a
    gives them: a link's own mode is not there to set, and a time is set only
    where it differs in whole seconds - but to the nanosecond, as rsync does,
    for a file just written (EXACT_TIME)."""
    try:
        os.chown(path, -1, of.st_gid, follow_symlinks=False)
    except OSError:
        pass   # a group this user is not in, as rsync, which leaves it
    if not stat.S_ISLNK(of.st_mode):
        os.chmod(path, stat.S_IMODE(of.st_mode))
    now = os.lstat(path)
    if exact_time or now.st_mtime_ns // 10**9 != of.st_mtime_ns // 10**9:
        # A link's own time is set where the system can (os.utime with
        # follow_symlinks=False: utimensat on Linux, WSL 2's included, and
        # macOS); the hosts emulator-room.sh runs on, never Windows itself.
        # Elsewhere, or on a file system that refuses it (one of Windows'
        # drives under WSL, say), a link keeps the time it was made with, as
        # rsync leaves it where it cannot set one: nothing reads a link's time.
        try:
            os.utime(path, ns=(now.st_atime_ns, of.st_mtime_ns), follow_symlinks=False)
        except (NotImplementedError, OSError):
            if not stat.S_ISLNK(of.st_mode):
                raise


def clear_way(path: bytes, there: os.stat_result | None, for_folder: bool) -> None:
    """What is at PATH (THERE, its lstat) out of the way of what goes there: a
    file or link where a folder goes; a file, link or empty folder where a file
    or link goes (rsync, without --force, fails on a folder with anything in it)."""
    if there is None or (for_folder and stat.S_ISDIR(there.st_mode)):
        return
    if stat.S_ISDIR(there.st_mode):
        os.rmdir(path)
    else:
        os.unlink(path)


def lstat_or_none(path: bytes) -> os.stat_result | None:
    try:
        return os.lstat(path)
    except FileNotFoundError:
        return None


def copy_entry(src: bytes, dest: bytes, name: bytes, folders: dict[bytes, os.stat_result]) -> None:
    """NAME from SRC into DEST; the folders it is in recorded in FOLDERS, to be
    given SRC's modes and times once everything is in them."""
    parts = name.rstrip(b"/").split(b"/")
    for depth in range(1, len(parts)):
        folder = b"/".join(parts[:depth])
        if folder not in folders:
            folders[folder] = os.stat(os.path.join(src, folder))
            clear_way(os.path.join(dest, folder), lstat_or_none(os.path.join(dest, folder)), for_folder=True)
            os.makedirs(os.path.join(dest, folder), exist_ok=True)
    name = b"/".join(parts)
    source, target = os.path.join(src, name), os.path.join(dest, name)
    of = os.lstat(source)
    if stat.S_ISDIR(of.st_mode):
        # A folder: made, never gone into (but by copy_checkout, for one named
        # with a trailing slash).
        folders[name] = of
        clear_way(target, lstat_or_none(target), for_folder=True)
        os.makedirs(target, exist_ok=True)
        return
    there = lstat_or_none(target)
    if stat.S_ISLNK(of.st_mode):
        link = os.readlink(source)
        if not (there and stat.S_ISLNK(there.st_mode) and os.readlink(target) == link):
            clear_way(target, there, for_folder=False)
            os.symlink(link, target)
    elif not stat.S_ISREG(of.st_mode):
        return   # a socket or a pipe: rsync -a's device and special copies are not wanted here
    # rsync's quick check: the same size and time, in whole seconds, is the same file.
    elif not (there and stat.S_ISREG(there.st_mode) and there.st_size == of.st_size
              and there.st_mtime_ns // 10**9 == of.st_mtime_ns // 10**9):
        if there and stat.S_ISDIR(there.st_mode):
            os.rmdir(target)   # the rename below takes the place of a file or link
        # Written beside it and renamed over it, as rsync does: a reader never
        # sees half a file.
        handle, part = tempfile.mkstemp(prefix=b"." + os.path.basename(target) + b".",
                                        dir=os.path.dirname(target) or b".")
        try:
            with os.fdopen(handle, "wb") as out, open(source, "rb") as into:
                shutil.copyfileobj(into, out)
            same_attributes(part, of, exact_time=True)
            os.replace(part, target)
        except BaseException:
            try:
                os.unlink(part)
            except OSError:
                pass
            raise
        return
    same_attributes(target, of)


def remove_tree(path: bytes) -> bool:
    """PATH gone, as chmod -R u+w then rm -rf: as much as can go, and whether it all did."""
    if os.path.isdir(path) and not os.path.islink(path):
        for folder, folders, files in os.walk(path):
            for name in [b"", *folders, *files]:
                inside = os.path.join(folder, name) if name else folder
                try:
                    mode = os.lstat(inside).st_mode
                    if not stat.S_ISLNK(mode):
                        os.chmod(inside, stat.S_IMODE(mode) | stat.S_IWUSR)
                except OSError:
                    pass
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path, ignore_errors=True)
    else:
        try:
            os.unlink(path)
        except OSError:
            pass
    return not os.path.lexists(path)


def copy_checkout(src: bytes, dest: bytes, names: list[bytes]) -> int:
    os.makedirs(dest, exist_ok=True)
    folders: dict[bytes, os.stat_result] = {}
    status = 0
    for name in names:
        try:
            os.lstat(os.path.join(src, name.rstrip(b"/")))
        except FileNotFoundError:
            continue   # listed, but gone from the checkout since: as rsync --ignore-missing-args
        try:
            copy_entry(src, dest, name, folders)
            # A folder git names (an untracked repository's, NAME/): what is
            # directly in it too, as rsync --files-from takes such a name.
            if name.endswith(b"/") and os.path.isdir(os.path.join(src, name)):
                for inside in sorted(os.listdir(os.path.join(src, name))):
                    copy_entry(src, dest, name + inside, folders)
        except OSError as error:
            print(f"copy_checkout: {os.fsdecode(name)}: {error}", file=sys.stderr)
            status = 1
    # Deepest first, each after what is in it: a folder's time is the checkout's.
    for folder in sorted(folders, key=lambda folder: folder.count(b"/"), reverse=True):
        try:
            same_attributes(os.path.join(dest, folder), folders[folder])
        except OSError as error:
            print(f"copy_checkout: {os.fsdecode(folder)}: {error}", file=sys.stderr)
            status = 1
    if status:
        return status   # as rsync's failure stopped the copy before: nothing removed

    listed = set(names)
    tops = {name.split(b"/", 1)[0] for name in names}
    for top in sorted(os.listdir(dest)):
        if top in KEPT or top in tops:
            continue
        if not remove_tree(os.path.join(dest, top)):
            print(f"Could not remove {os.fsdecode(os.path.join(dest, top))}: remove it by hand", file=sys.stderr)
    for folder, inside, files in os.walk(dest):
        if folder == dest:
            inside[:] = [name for name in inside if name not in KEPT]
            files = [name for name in files if name not in KEPT]
        for name in [*inside, *files]:
            path = os.path.join(folder, name)
            relative = os.path.relpath(path, dest)
            try:
                mode = os.lstat(path).st_mode
            except OSError:
                continue
            if (stat.S_ISREG(mode) or stat.S_ISLNK(mode)) and relative not in listed:
                try:
                    os.unlink(path)
                except OSError:
                    pass   # as rm -f, which the copy carried on past
    return 0


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    src, dest, listing = map(os.fsencode, argv)
    with open(listing, "rb") as f:
        names = [name for name in f.read().split(b"\0") if name]
    return copy_checkout(src, dest, names)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
