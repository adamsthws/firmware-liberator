"""What the helper replaced is gone, and nothing takes it: the hub, the
mover, the commit through the hub, the Recovery-Safeboot migration and its
Berry templates (tools/espressif/safeboot/), and the Berry phases that drove
them (tools/autoflash/phases.py). The modules of every step on every
Espressif route, from every starting point, and every module of the
Espressif routes or tools/espressif they import in turn, are read for what
they import, at the top or in a function; and so is every module in tools/,
and what it names as a path: one of these would tie it to code that is gone."""
import ast
import importlib.machinery
import importlib.util
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash.routes import espressif

# What the helper replaced, by module name or package.
RETIRED = ("tools.autoflash.routes.espressif.hub", "tools.autoflash.routes.espressif.mover",
           "tools.autoflash.routes.espressif.commit", "tools.espressif.safeboot", "tools.autoflash.phases")
ROOT = Path(__file__).resolve().parents[2]
# Followed for what they import: the Espressif routes' modules, and the
# family's tools - not the routes' tables, which list every route.
FOLLOWED = ("tools.autoflash.routes.espressif.", "tools.espressif.")
TABLES = {"tools.autoflash.routes.espressif", "tools.autoflash.routes"}


def retired(name):
    return any(name == gone or name.startswith(gone + ".") for gone in RETIRED)


def left_of(name):
    """What is left of the module or package `name`: its files git tracks,
    and a module with a file of its own to import. Not an untracked
    __pycache__ left behind, which makes its folder a namespace package to
    import (a spec with no origin), though nothing of it is there."""
    path = name.replace(".", "/")
    tracked = subprocess.run(["git", "ls-files", "--", path, f"{path}.py"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.split()
    spec = importlib.util.find_spec(name)
    return tracked + ([spec.origin] if spec is not None and spec.origin else [])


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


def imports_in(path):
    """Every module the file at `path` (under ROOT) imports, relative imports
    named from its package, at its top or in a function: what it names, and
    each name it takes from a package, which may be a module."""
    package = ".".join(path.relative_to(ROOT).parent.parts)
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package.rsplit(".", node.level - 1)[0] if node.level else ""
            module = ".".join(part for part in (base, node.module) if part)
            found.add(module)
            found.update(f"{module}.{alias.name}" for alias in node.names)
    return found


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

    def test_what_it_replaced_is_gone(self):
        for name in RETIRED:
            self.assertEqual(left_of(name), [], name)

    def test_a_folder_left_holding_only_its_bytecode_is_gone(self):
        namespace = importlib.machinery.ModuleSpec("tools.espressif.safeboot", None, is_package=True)
        with mock.patch.object(importlib.util, "find_spec", return_value=namespace):
            self.assertEqual(left_of("tools.espressif.safeboot"), [])
        self.assertEqual(left_of("tools.autoflash.phases"), [])
        self.assertIn("tools/autoflash/plans.py", left_of("tools.autoflash.plans"))

    def test_nothing_in_tools_imports_or_names_it(self):
        found = []
        for path in sorted((ROOT / "tools").rglob("*.py")):
            found += [f"{path.relative_to(ROOT)} imports {name}" for name in imports_in(path) if retired(name)]
            text = path.read_text(encoding="utf-8")
            found += [f"{path.relative_to(ROOT)} names {gone}" for gone in RETIRED
                      if gone.replace(".", "/") + ("/" if gone.endswith("safeboot") else ".py") in text]
        self.assertEqual(found, [])

    def test_it_reads_each_way_a_module_is_imported(self):
        path = ROOT / "tools/autoflash/runner.py"
        found = imports_in(path)
        self.assertIn("tools.autoflash.routes.espressif.tasmota", found)   # from a package, a module
        self.assertIn("tools.autoflash.firewall", found)
        relative = imports_in(ROOT / "tools/autoflash/detect.py")
        self.assertIn("tools.autoflash.device", relative)   # from .device import Device
        self.assertIn("tools.autoflash.esphome", relative)  # from . import esphome


if __name__ == "__main__":
    unittest.main()
