import sys, importlib, collections
sys.path.insert(0, ".")
for mod in ("tools.espressif.emulator.fault_suite", "tools.beken.emulator.fault_suite"):
    m = importlib.import_module(mod)
    t = collections.defaultdict(set)
    for sc in m.scenarios():
        for k, v in sc.items():
            t[k].add(type(v).__name__)
    print(mod, dict(t))
