import sys, importlib
sys.path.insert(0, ".")
from tools.repo import fault_gate as g
for mod in ("tools.espressif.emulator.fault_suite", "tools.beken.emulator.fault_suite"):
    m = importlib.import_module(mod)
    full = list(m.scenarios())
    gate = g.gate_scenarios(m.scenarios, True)
    for f in g.FACETS:
        a = {g.FACETS[f](s) for s in full}; b = {g.FACETS[f](s) for s in gate}
        print(mod.split('.')[1], f, len(a), "missing in wide gate:", len(a - b), sorted(map(str, a - b))[:5])
