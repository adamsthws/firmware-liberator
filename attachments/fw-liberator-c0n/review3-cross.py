"""Device A's making is under way in the tree's shared saved folder (its own lock held);
device B's making takes B's lock and runs recover over the whole folder."""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tools.repo import saved_starts
saved = Path(tempfile.mkdtemp()) / "saved"
mine = saved / "stub-suite-tasmota@sonoff-s60-cdef.making"     # A's run filling it now
mine.mkdir(parents=True); (mine / "flash.bin").write_bytes(b"half")
with saved_starts.exclusive(saved, "sonoff-pow-elite-1234", say=lambda l: None):   # B
    pass
print("A's making still there:", mine.exists())
