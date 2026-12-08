import sys
sys.path.insert(0, ".")
from tools.autoflash import kinds
import tools.espressif.emulator.fault_suite as fs
for k in kinds.READY:
    if k.family != "espressif": continue
    fs.DEVICE = k; fs.ROUTES = fs.routes_for(k)
    try:
        n = fs.needed_starts(list(fs.scenarios()))
        r = fs.start_recipes()
        print(k.key, len(n), sorted(set(n) - set(r)))
    except Exception as e:
        print(k.key, "ERROR", repr(e))
