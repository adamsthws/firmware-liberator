"""No route takes what the helper replaced: the hub, the mover, the commit
through the hub, and the Recovery-Safeboot migration and its Berry templates
(tools/espressif/safeboot/). The modules of every step on every Espressif
route, from every starting point, and every module of the Espressif routes or
tools/espressif they import in turn, are read for what they import, at the
top or in a function: one of these would tie a route to code that is gone."""
import ast
import importlib.util
import unittest

from tools.autoflash.routes import espressif

# What the helper replaced, by module name or package.
RETIRED = ("tools.autoflash.routes.espressif.hub", "tools.autoflash.routes.espressif.mover",
           "tools.autoflash.routes.espressif.commit", "tools.espressif.safeboot")
# Followed for what they import: the Espressif routes' modules, and the
# family's tools - not the routes' tables, which list every route.
FOLLOWED = ("tools.autoflash.routes.espressif.", "tools.espressif.")
TABLES = {"tools.autoflash.routes.espressif", "tools.autoflash.routes"}


def retired(name):
    return any(name == gone or name.startswith(gone + ".") for gone in RETIRED)


def imports_of(module):
    """Every module `module` imports, at its top or in a function."""
    spec = importlib.util.find_spec(module)
    tree = ast.parse(open(spec.origin, encoding="utf-8").read())
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module)
            for alias in node.names:
                if importlib.util.find_spec(node.module) and importlib.util.find_spec(node.module).submodule_search_locations:
                    if importlib.util.find_spec(f"{node.module}.{alias.name}") is not None:
                        found.add(f"{node.module}.{alias.name}")
    return {name for name in found if name.startswith("tools.")}


def every_step():
    """Every step's module on every Espressif route, from every starting point."""
    found = set()
    for source in espressif.SOURCES:
        for firmware in espressif.FIRMWARES:
            try:
                found |= {handler.__module__ for _, _, handler in espressif.steps_for(firmware, source)}
            except ValueError:
                continue   # no route there
    return found


class RetiredModulesTests(unittest.TestCase):
    def test_no_route_imports_what_the_helper_replaced(self):
        seen, todo, found = set(), sorted(every_step()), []
        while todo:
            module = todo.pop()
            if module in seen:
                continue
            seen.add(module)
            for imported in imports_of(module):
                if retired(imported):
                    found.append(f"{module} imports {imported}")
                elif imported.startswith(FOLLOWED) and imported not in TABLES and not retired(imported):
                    todo.append(imported)
        self.assertEqual(found, [])
        # It looked where it should: the helper's routes and the moves among them.
        self.assertTrue({"tools.autoflash.routes.espressif.helper", "tools.autoflash.routes.espressif.tasmota",
                         "tools.autoflash.routes.espressif.onward", "tools.autoflash.routes.espressif.bundle",
                         "tools.espressif.tasmota_release"} <= seen)

    def test_it_would_find_one(self):
        self.assertTrue(retired("tools.espressif.safeboot.safeboot_migration"))
        self.assertTrue(retired("tools.autoflash.routes.espressif.hub"))
        self.assertFalse(retired("tools.autoflash.routes.espressif.helper"))
        # It reads a function's imports as its top's.
        self.assertIn("tools.autoflash.routes.espressif.onward",
                      imports_of("tools.autoflash.routes.espressif.installer"))

    def test_the_route_modules_it_replaced_are_gone(self):
        for name in RETIRED[:3]:
            self.assertIsNone(importlib.util.find_spec(name), name)


if __name__ == "__main__":
    unittest.main()
