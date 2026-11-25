"""The routes from Sonoff's firmware take nothing phase 3 retires: the hub,
the mover, the commit through the hub, and the Recovery-Safeboot migration and
its Berry templates (tools/espressif/safeboot/). The modules of every step on
those routes, and every module of the Espressif routes or tools/espressif they
import in turn, are read for what they import, at the top or in a function:
one of these would tie the helper's routes to code phase 3 deletes. The
tool's shared modules (tools/autoflash/*.py: the run's context, the joins and
the Wi-Fi, which still prove the hub's startup firmware) are phase 3's to
untie, and are not followed."""
import ast
import importlib.util
import unittest

from tools.autoflash.routes import espressif

# What phase 3 retires, by module name or package.
RETIRED = ("tools.autoflash.routes.espressif.hub", "tools.autoflash.routes.espressif.mover",
           "tools.autoflash.routes.espressif.commit", "tools.espressif.safeboot")
# Imports allowed for now, and why: (importer, imported).
ALLOWED = {
    # ESPHome sent again to the mover, on its own route (M1) alone.
    ("tools.autoflash.routes.espressif.arrived", "tools.autoflash.routes.espressif.mover"),
}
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


def steps_from_sonoff():
    """Every step's module on the routes from Sonoff's firmware and from the installer."""
    return {handler.__module__ for firmware in ("esphome", "tasmota", "sonoff") for source in ("sonoff", "installer")
            if firmware != source for _, _, handler in espressif.steps_for(firmware, source)}


class RoutesFromSonoffTests(unittest.TestCase):
    def test_they_import_nothing_phase_3_retires(self):
        seen, todo, found = set(), sorted(steps_from_sonoff()), []
        while todo:
            module = todo.pop()
            if module in seen:
                continue
            seen.add(module)
            for imported in imports_of(module):
                if retired(imported) and (module, imported) not in ALLOWED:
                    found.append(f"{module} imports {imported}")
                elif imported.startswith(FOLLOWED) and imported not in TABLES and not retired(imported):
                    todo.append(imported)
        self.assertEqual(found, [])
        # It looked where it should: the helper's routes among them.
        self.assertTrue({"tools.autoflash.routes.espressif.helper", "tools.autoflash.routes.espressif.tasmota",
                         "tools.autoflash.routes.espressif.bundle", "tools.espressif.tasmota_release"} <= seen)

    def test_it_would_find_one(self):
        self.assertTrue(retired("tools.espressif.safeboot.safeboot_migration"))
        self.assertTrue(retired("tools.autoflash.routes.espressif.hub"))
        self.assertFalse(retired("tools.autoflash.routes.espressif.helper"))
        self.assertIn("tools.espressif.safeboot.prepare_imprinted_bundle",
                      imports_of("tools.autoflash.routes.espressif.commit"))


if __name__ == "__main__":
    unittest.main()
