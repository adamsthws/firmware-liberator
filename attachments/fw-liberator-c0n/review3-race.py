"""Two batches of one device start together, both find a start missing: the second refuses (BUSY)
after MAKE_WAIT though the first is making exactly what it needs."""
import sys, time, multiprocessing
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from tools.repo import saved_starts
saved_starts.MAKE_WAIT = 1.0
saved_starts.POLL = 0.05
def batch(tag, saved, barrier):
    real = saved_starts.unmade
    calls = []
    def unmade(*a, **k):
        out = real(*a, **k)
        if not calls: calls.append(1); barrier.wait()   # both have looked, under the shared lock
        return out
    saved_starts.unmade = unmade
    def make(names):
        time.sleep(3)
        for n in names:
            (saved / n).mkdir(parents=True, exist_ok=True); (saved / n / "flash.bin").write_bytes(b"x")
    try:
        saved_starts.ensure(saved, "s60-cdef", {"a@s60-cdef": "prep"}, {"prep": make},
                            command=str, say=lambda l: None)
        print(tag, "ready")
    except SystemExit as e:
        print(tag, "REFUSED:", str(e)[:90])
if __name__ == "__main__":
    import tempfile
    saved = Path(tempfile.mkdtemp()) / "saved"
    barrier = multiprocessing.Barrier(2)
    ps = [multiprocessing.Process(target=batch, args=(t, saved, barrier)) for t in "AB"]
    for p in ps: p.start()
    for p in ps: p.join()
