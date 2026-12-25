"""The parity gate's lists (tools/repo/fault_gate.py), from the fault suites' own."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds
from tools.beken.emulator import fault_suite as beken
from tools.espressif.emulator import fault_suite as espressif
from tools.espressif.emulator.esp8266 import fault_suite as esp8266
from tools.repo import fault_gate, fault_points


def row(id, route="a>b", step="S1", fault="outage", arg=5, at=40, **more):
    return {"id": id, "route": route, "step": step, "fault": fault, "arg": arg, "at": at, **more}


def values(scenarios, facets):
    return {(name, fault_gate.FACETS[name](sc)) for sc in scenarios for name in facets}


@contextlib.contextmanager
def espressif_device(kind):
    """The Espressif suite as it lists for the device of `kind`."""
    with mock.patch.object(espressif, "DEVICE", kind), mock.patch.object(espressif, "ROUTES", espressif.routes_for(kind)), \
            mock.patch.object(espressif, "helper_moves", return_value=True):
        yield


class CoverTests(unittest.TestCase):
    POOL = [row("a"), row("b", arg=120), row("c", step="S2"), row("d", step="S2", arg=120), row("e", fault="crash", arg=1),
            row("f", write="tap"), row("g", step="S2", at=10)]

    def test_the_same_list_gives_the_same_scenarios(self):
        self.assertEqual(fault_gate.cover(self.POOL, fault_gate.SAMPLE), fault_gate.cover(list(self.POOL), fault_gate.SAMPLE))

    def test_every_value_of_every_facet_is_in_it_with_fewer_scenarios_than_the_list(self):
        found = fault_gate.cover(self.POOL, fault_gate.SAMPLE)
        self.assertEqual(values(found, fault_gate.SAMPLE), values(self.POOL, fault_gate.SAMPLE))
        self.assertLess(len(found), len(self.POOL))

    def test_its_ties_go_by_the_lists_order_and_it_keeps_that_order(self):
        twins = [row("first"), row("second")]
        self.assertEqual([sc["id"] for sc in fault_gate.cover(twins, fault_gate.SAMPLE)], ["first"])
        self.assertEqual([sc["id"] for sc in fault_gate.cover(self.POOL, fault_gate.SAMPLE)],
                         [sc["id"] for sc in self.POOL if sc in fault_gate.cover(self.POOL, fault_gate.SAMPLE)])

    def test_a_scenario_with_a_new_length_or_a_new_field_value_is_in_it_without_an_edit(self):
        new = row("new", arg=600)
        self.assertIn("new", [sc["id"] for sc in fault_gate.cover([*self.POOL, new], fault_gate.SAMPLE)])
        parted = row("parted", putback="handback")   # a field no table here names
        self.assertIn("parted", [sc["id"] for sc in fault_gate.cover([*self.POOL, parted], fault_gate.SAMPLE)])

    def test_a_step_that_writes_in_parts_is_told_from_the_step(self):
        self.assertEqual(fault_gate.step_kind(row("a", step="N2", write="tap")), "N2tap")
        self.assertEqual(fault_gate.step_kind(row("a", step="I1tsel")), "I1tsel")
        self.assertNotEqual(fault_gate.variant(row("a", arg=1)), fault_gate.variant(row("a", arg=600)))
        self.assertNotEqual(fault_gate.variant(row("a")), fault_gate.variant(row("a", then="elsewhere")))
        self.assertNotEqual(fault_gate.variant(row("a", arg=1)), fault_gate.variant(row("a", arg="1")))
        self.assertEqual(fault_gate.variant(row("a", step="X", at=10)), fault_gate.variant(row("b")))

    def test_a_write_cuts_part_says_where_as_its_step_does_and_its_class_what(self):
        # One cut of each class at each step and of each kind, not one of each part.
        flag = [row(f"L1-{part}@{kind}", step="L1", fault="deviceoff", arg=5, at=kind, write="flag", part=part)
                for part in ("user1_start-parameter_flag", "high_start-parameter_flag") for kind in ("erased", "during")]
        self.assertEqual(fault_gate.variant(flag[0]), fault_gate.variant(flag[2]))
        self.assertNotEqual(fault_gate.variant(flag[0]), fault_gate.variant(dict(flag[0], write="sector0")))
        self.assertEqual(fault_gate.step_kind(flag[0]), "L1flag")
        found = fault_gate.cover(flag, fault_gate.SAMPLE)
        self.assertEqual([sc["id"] for sc in found],
                         ["L1-user1_start-parameter_flag@erased", "L1-user1_start-parameter_flag@during"])

    def test_what_is_seen_already_is_not_covered_again(self):
        seen = [row("x", arg=120)]
        found = fault_gate.cover(self.POOL, ("variant",), seen)
        self.assertNotIn("b", [sc["id"] for sc in found])   # the length 120 is seen
        self.assertEqual(values(found, ("variant",)) | values(seen, ("variant",)), values(self.POOL, ("variant",)) | values(seen, ("variant",)))
        self.assertEqual(fault_gate.cover(self.POOL, fault_gate.SAMPLE, self.POOL), [])

    def test_the_wide_gate_has_every_value_the_small_one_does(self):
        # A point only the full list had was in the small gate and not the wide one.
        a, b = row("a", at=10), row("b", at=90)

        def scenarios(quick):
            return [a] if quick else [a, b]
        for facets in (fault_gate.SAMPLE, ("at",)):
            with self.subTest(facets):
                self.assertLessEqual(values(fault_gate.gate_scenarios(scenarios, wide=False), facets),
                                     values(fault_gate.gate_scenarios(scenarios, wide=True), facets))

    def test_nothing_gives_nothing(self):
        self.assertEqual(fault_gate.cover([], fault_gate.SAMPLE), [])


class GateTests(unittest.TestCase):
    """The lists the suites really have: what each gate keeps, and never leaves out."""

    def suites(self):
        """(name, the suite's scenarios as `scenarios(quick)` gives them, its context)."""
        with espressif_device(kinds.SONOFF_S60):
            yield "S60", espressif.scenarios, kinds.SONOFF_S60
        yield "S61", beken.scenarios, kinds.SONOFF_S61
        with espressif_device(kinds.SONOFF_POW_ELITE):
            yield "POW Elite", espressif.scenarios, kinds.SONOFF_POW_ELITE
        yield "S20", esp8266.scenarios, kinds.SONOFF_S20

    def test_a_small_gate_has_every_route_step_fault_length_and_point_its_list_has(self):
        for name, scenarios, _ in self.suites():
            full = list(scenarios(quick=False))
            found = fault_gate.gate_scenarios(scenarios, wide=False)
            with self.subTest(name):
                self.assertEqual(values(found, fault_gate.SAMPLE), values(full, fault_gate.SAMPLE))
                self.assertLess(len(found), len(full) / 4)
                # Every fault and the length of it, as a sample "two a fault" left out deviceoff-600.
                self.assertEqual({fault_gate.variant(sc) for sc in found}, {fault_gate.variant(sc) for sc in full})

    def test_the_wide_gate_is_a_routine_run_and_each_length_at_each_step_and_each_route(self):
        for name, scenarios, _ in self.suites():
            if name == "POW Elite":
                continue
            routine = list(scenarios(quick=True))
            full = list(scenarios(quick=False))
            found = fault_gate.gate_scenarios(scenarios, wide=True)
            ids = [sc["id"] for sc in found]
            with self.subTest(name):
                self.assertTrue({sc["id"] for sc in routine} <= set(ids))
                self.assertEqual(ids, [sc["id"] for sc in full if sc["id"] in set(ids)], "in the suite's order")
                rest = [sc for sc in full if sc["id"] not in {sc["id"] for sc in routine}]
                self.assertTrue(rest)
                self.assertEqual(values(found, fault_gate.FULL_ONLY), values(full, fault_gate.FULL_ONLY))
                self.assertLess(len(found), len(routine) + len(rest) / 2)

    def test_the_wide_gate_adds_to_a_routine_run_only_what_it_does_not_try(self):
        for name, scenarios, _ in self.suites():
            if name == "POW Elite":
                continue
            routine = list(scenarios(quick=True))
            seen = values(routine, fault_gate.FULL_ONLY)
            routine_ids = {sc["id"] for sc in routine}
            added = [sc for sc in fault_gate.gate_scenarios(scenarios, wide=True)
                     if sc["id"] not in routine_ids and sc["step"] not in fault_gate.WHOLE_STEPS]
            with self.subTest(name):
                self.assertTrue(added)
                for sc in added:
                    self.assertTrue(values([sc], fault_gate.FULL_ONLY) - seen, sc["id"])

    def test_the_gate_has_the_end_of_run_check_with_its_outages_which_a_routine_run_lacks(self):
        for name, scenarios, _ in self.suites():
            if name == "POW Elite":
                continue
            if name == "S20":
                # Its outages are not yet (fw-liberator-f41), left out of its list: only its device off.
                faults = fault_points.END_CHECK_FAMILY_FAULTS["esp8266"]
                self.assertEqual(len([i for i in esp8266.NOT_YET if f":{fault_points.END_CHECK_STEP}:" in i]), 4)
            else:
                faults = fault_points.END_CHECK_FAULTS
            end = [sc for sc in scenarios(quick=False) if sc["step"] == fault_points.END_CHECK_STEP]
            self.assertTrue(end)
            with self.subTest(name):
                self.assertFalse([sc for sc in scenarios(quick=True) if sc["step"] == fault_points.END_CHECK_STEP])
                ids = {sc["id"] for sc in fault_gate.gate_scenarios(scenarios, wide=True)}
                self.assertEqual({sc["id"] for sc in end} - ids, set())
                # Both of its lengths, on each of its routes.
                self.assertEqual({(sc["route"], sc["fault"], sc["arg"]) for sc in end},
                                 {(route, fault, arg) for route in {sc["route"] for sc in end}
                                  for fault, arg in faults})

    def test_a_scenario_that_lasts_long_without_the_device_is_in_the_small_gate_of_the_suite_that_has_it(self):
        with espressif_device(kinds.SONOFF_S60):
            ids = {sc["id"] for sc in fault_gate.gate_scenarios(espressif.scenarios, wide=False)}
            self.assertTrue([i for i in ids if i.endswith(f"deviceoff-{espressif.UNSEEN_OFF}")])

    def test_what_a_routine_run_tries_is_in_the_suite_scenarios_of_its_own_list(self):
        for name, scenarios, _ in self.suites():
            with self.subTest(name):
                self.assertLessEqual({sc["id"] for sc in scenarios(quick=True)}, {sc["id"] for sc in scenarios(quick=False)})


class ListedTests(unittest.TestCase):
    def test_a_wide_device_without_small_is_the_wide_gate_and_any_other_the_small_one(self):
        pool = lambda quick=False: [row("a"), row("b", arg=120)] if not quick else [row("a")]   # noqa: E731
        declared = fault_gate.Declared("x", kinds.SONOFF_S60, lambda kind: ((), {}), samples=(kinds.SONOFF_POW_ELITE,))
        self.assertEqual([sc["id"] for sc in fault_gate.listed(declared, kinds.SONOFF_S60, pool, ["gate"])], ["a", "b"])
        with mock.patch.object(fault_gate, "gate_scenarios") as gate:
            fault_gate.listed(declared, kinds.SONOFF_S60, pool, ["gate"])
            fault_gate.listed(declared, kinds.SONOFF_S60, pool, ["gate", "small"])
            fault_gate.listed(declared, kinds.SONOFF_POW_ELITE, pool, ["gate"])
        self.assertEqual([call.args[1] for call in gate.call_args_list], [True, False, False])

    def test_anything_after_gate_but_small_is_refused(self):
        declared = fault_gate.Declared("x", kinds.SONOFF_S60, lambda kind: ((), {}))
        for words in (["gate", "big"], ["gate", "small", "more"], ["quick"]):
            with self.subTest(words), self.assertRaisesRegex(SystemExit, "small"):
                fault_gate.listed(declared, kinds.SONOFF_S60, lambda quick=False: [], words)

    def test_each_suite_lists_its_gate_and_small_and_refuses_the_rest(self):
        with espressif_device(kinds.SONOFF_S60), mock.patch("builtins.print") as printed:
            espressif.listing(("gate", "small"))
        said = [" ".join(call.args) for call in printed.call_args_list]
        self.assertEqual([line.split()[0] for line in said],
                         [sc["id"] for sc in fault_gate.gate_scenarios(espressif.scenarios, wide=False)])
        self.assertTrue(all(line.split()[1] in ("cloud", "stub", "any") for line in said))
        with mock.patch("builtins.print") as printed:
            self.assertEqual(beken.main(["list", "gate", "small"]), 0)
            self.assertEqual(beken.main(["list", "gate"]), 0)
            self.assertEqual(beken.main(["list", "gates"]), 2)
        said = [call.args[0] for call in printed.call_args_list if call.args]
        small = [sc["id"] for sc in fault_gate.gate_scenarios(beken.scenarios, wide=False)]
        self.assertEqual(said[:len(small)], small)
        self.assertGreater(len(said), len(small) * 5)   # the wide gate, after it


class TheDevicesOwnListTests(unittest.TestCase):
    """A gate device's list is exactly what its batch runs."""

    @staticmethod
    def listed(mac, kind, small):
        with mock.patch.object(espressif, "MAC", mac), mock.patch.object(espressif, "DEVICE", kind), \
                mock.patch.object(espressif, "ROUTES", espressif.routes_for(kind)):
            return [sc["id"] for sc in fault_gate.listed(espressif.GATE, kind, espressif.scenarios,
                                                         ["gate", *(["small"] if small else [])])]

    def test_each_espressif_gate_devices_list_is_its_test_copys_made_or_not(self):
        # Seen: the gate listed the POW Elite's 108 by --kind, as if its helper
        # moved; its batch, its copy made, ran 107 (no R1self, no S1self).
        from tests.espressif.emulator.test_fault_suite import made_as_a_batch_makes_it
        from tools.espressif.emulator import public_dump
        for kind in espressif.GATE.devices:
            args, env = espressif.GATE.run(kind)
            self.assertEqual(env, {})
            # Asked with no device, the suite lists for the S60 (main), else for --kind's.
            asked = kinds.find(args[args.index("--kind") + 1]) if "--kind" in args else kinds.SONOFF_S60
            self.assertIs(asked, kind)
            mac = public_dump.recipe(kind.key).mac
            for small in (True, False):
                with self.subTest(kind=kind.key, small=small), tempfile.TemporaryDirectory() as tmp, \
                        mock.patch.object(espressif.records, "DEVICES", Path(tmp, "devices")), \
                        mock.patch.object(espressif, "EMU", Path(tmp, "emulation")):
                    gate = self.listed(None, asked, small)
                    self.assertEqual(self.listed(mac, espressif.device_kind(mac), small), gate)   # not made yet
                    made_as_a_batch_makes_it(mac, kind)
                    self.assertEqual(self.listed(mac, espressif.device_kind(mac), small), gate)


class DeclaredTests(unittest.TestCase):
    def test_each_fault_suite_declares_its_gate_and_each_is_found(self):
        found = fault_gate.declared()
        self.assertEqual({family: gate.wide for family, (_, gate) in found.items()},
                         {"espressif": kinds.SONOFF_S60, "beken": kinds.SONOFF_S61, "esp8266": kinds.SONOFF_S20})
        self.assertIs(beken.GATE, found["beken"][1])
        self.assertIs(esp8266.GATE, found["esp8266"][1])
        self.assertIs(espressif.GATE, found["espressif"][1])

    def test_a_suite_that_declares_itself_is_found_with_no_edit_here_and_one_that_does_not_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite = Path(tmp, "gatetest_one/emulator/fault_suite.py")
            suite.parent.mkdir(parents=True)
            suite.write_text(textwrap.dedent("""
                from tools.autoflash import kinds
                from tools.repo import fault_gate
                GATE = fault_gate.Declared("made-up", kinds.SONOFF_S20, lambda kind: ((), {}))
                """), encoding="utf-8")
            with mock.patch.object(fault_gate, "ROOT", Path(tmp)), mock.patch.object(sys, "path", [tmp, *sys.path]), \
                    mock.patch.object(fault_gate, "SUITES", "gatetest_*/emulator/fault_suite.py"):
                found = fault_gate.declared()
                self.assertEqual(list(found), ["made-up"])
                suite.write_text("", encoding="utf-8")
                sys.modules.pop("gatetest_one.emulator.fault_suite")
                with self.assertRaisesRegex(SystemExit, "declares no GATE"):
                    fault_gate.declared()
            sys.modules.pop("gatetest_one.emulator.fault_suite", None)

    def test_every_family_of_kinds_has_a_suite_that_gates_each_of_its_ready_chips_or_a_reason(self):
        self.assert_every_family_gated(fault_gate.declared())

    def assert_every_family_gated(self, found, sub=True):
        """Each family of kinds.EVERY gated by its suite: where it has ready
        kinds, each ready chip by a ready device; where it has none (the
        ESP8266's, gated in the emulator only), by devices of its own kinds -
        until one is ready, when the first rule holds it again."""
        for family in sorted({kind.family for kind in kinds.EVERY}):
            with self.subTest(family) if sub else contextlib.nullcontext():
                if family in fault_gate.NOT_GATED:
                    # The reason comes off when the suite lands: both stand, one is stale.
                    self.assertNotIn(family, found, f"{family} has a fault suite: {fault_gate.NOT_GATED[family]!r} is stale")
                    self.assertTrue(fault_gate.NOT_GATED[family])
                    continue
                self.assertIn(family, found)
                _, gate = found[family]
                chips = {kind.chip for kind in kinds.READY if kind.family == family}
                if not chips:
                    for kind in gate.devices:
                        self.assertIn(kind, kinds.EVERY)
                        self.assertEqual(kind.family, family)
                    continue
                self.assertEqual({kind.chip for kind in gate.devices}, chips)
                for kind in gate.devices:
                    self.assertIn(kind, kinds.READY)
                    self.assertEqual(kind.family, family)
        self.assertEqual(set(fault_gate.NOT_GATED) & set(found), set())

    def test_a_family_with_a_ready_kind_is_held_to_ready_gate_devices_again(self):
        # Made up: an ESP8266 kind ready, the S20 still not - its gate is then refused.
        import dataclasses
        ready = dataclasses.replace(kinds.SONOFF_S20, key="sonoff-made-up-ready")
        with mock.patch.object(kinds, "READY", (*kinds.READY, ready)), \
                self.assertRaises(AssertionError):
            self.assert_every_family_gated(fault_gate.declared(), sub=False)

    def test_the_samples_are_of_chips_other_than_the_wide_devices_and_each_chip_once(self):
        for family, (_, gate) in fault_gate.declared().items():
            chips = [kind.chip for kind in gate.devices]
            self.assertEqual(len(chips), len(set(chips)), family)

    def assert_the_same_whatever_the_hash_seed(self, family, *wanted):
        # A list made by looping over a set changes from one run of Python to
        # the next, and its gate's sample with it. Seen: the Beken suite's
        # bad-image steps, its small gate taking B2's one run and N3's the next.
        path, gate = fault_gate.declared()[family]
        args, env = gate.run(gate.wide)
        said = [subprocess.run([sys.executable, str(path), *args, *wanted], capture_output=True, text=True, check=True,
                               timeout=fault_gate.LIST_LIMIT, env={**os.environ, **env, "PYTHONHASHSEED": seed}).stdout
                for seed in ("1", "2")]
        self.assertTrue(said[0].split())
        self.assertEqual(said[0], said[1])

    # A test for each suite's list and each one's small gate: one of them all,
    # some 18 s of one core, passed tests/run.py's limit on a busy machine.
    def test_the_espressif_list_is_the_same_whatever_pythons_hash_seed(self):
        self.assert_the_same_whatever_the_hash_seed("espressif", "list")

    def test_the_espressif_small_gate_is_the_same_whatever_pythons_hash_seed(self):
        self.assert_the_same_whatever_the_hash_seed("espressif", "list", "gate", "small")

    def test_the_beken_list_is_the_same_whatever_pythons_hash_seed(self):
        self.assert_the_same_whatever_the_hash_seed("beken", "list")

    def test_the_beken_small_gate_is_the_same_whatever_pythons_hash_seed(self):
        self.assert_the_same_whatever_the_hash_seed("beken", "list", "gate", "small")

    def test_the_esp8266_list_is_the_same_whatever_pythons_hash_seed(self):
        self.assert_the_same_whatever_the_hash_seed("esp8266", "list")

    def test_the_esp8266_small_gate_is_the_same_whatever_pythons_hash_seed(self):
        self.assert_the_same_whatever_the_hash_seed("esp8266", "list", "gate", "small")

    def test_each_suites_lists_have_a_test_of_their_order(self):
        for family in fault_gate.declared():
            for what in ("list", "small_gate"):
                self.assertTrue(hasattr(self, f"test_the_{family}_{what}_is_the_same_whatever_pythons_hash_seed"),
                                f"{family}'s {what}")

    def test_each_devices_arguments_are_what_its_suite_takes(self):
        gate = espressif.GATE
        self.assertEqual(gate.run(kinds.SONOFF_S60), ((), {}))
        args, env = gate.run(kinds.SONOFF_POW_ELITE)
        self.assertEqual((args, env), (("--kind", kinds.SONOFF_POW_ELITE.key), {}))   # no device's record or copy
        self.assertEqual(beken.GATE.run(kinds.SONOFF_S61), ((), {}))
        self.assertEqual(beken.GATE.run(kinds.SONOFF_BASIC_1GS), ((), {"AUTOFLASH_BEKEN_EMU_FLASH_DEVICE": "sonoff-basic-1gs"}))
        self.assertEqual(esp8266.GATE.run(kinds.SONOFF_S20), ((), {}))


class ListsTests(unittest.TestCase):
    def run_lists(self, small=False, returncode=0, stderr=""):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fault_gate.subprocess, "run",
                                  return_value=subprocess.CompletedProcess([], returncode, "a\nb\nc\n", stderr)) as ran:
            folder = Path(tmp, "gate")
            said = fault_gate.lists(folder, small)
            files = {path.name: path.read_text(encoding="utf-8") for path in folder.iterdir()}
        return ran, said, files

    def test_each_gate_device_has_a_file_of_the_ids_its_suite_lists(self):
        ran, said, files = self.run_lists()
        self.assertEqual(sorted(files), ["beken-sonoff-s61.txt", "esp8266-sonoff-s20.txt",
                                         "espressif-sonoff-pow-elite.txt", "espressif-sonoff-s60.txt"])
        self.assertTrue(all(text == "a\nb\nc\n" for text in files.values()))
        self.assertEqual(len(said), 4)
        commands = [call.args[0] for call in ran.call_args_list]
        self.assertTrue(all(command[-2:] == ["list", "gate"] for command in commands), commands)
        pow_elite = [command for command in commands if "--kind" in command]
        self.assertEqual(len(pow_elite), 1)
        self.assertEqual(ran.call_args_list[0].kwargs["env"]["PATH"], fault_gate.os.environ["PATH"])

    def test_small_asks_every_suite_for_its_small_gate(self):
        ran, said, _ = self.run_lists(small=True)
        self.assertTrue(all(call.args[0][-3:] == ["list", "gate", "small"] for call in ran.call_args_list))
        self.assertTrue(all("small gate" in line for line in said), said)

    def test_a_list_with_no_scenario_in_it_is_refused(self):
        with mock.patch.object(fault_gate.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "\n", "")), \
                tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(SystemExit, "gave no scenario"):
            fault_gate.lists(Path(tmp), False)

    def test_a_suite_that_takes_too_long_stops_the_gate_saying_so(self):
        with mock.patch.object(fault_gate.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("suite", 1)) as ran, \
                tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(SystemExit, "did not finish"):
            fault_gate.lists(Path(tmp), False)
        self.assertEqual(ran.call_args.kwargs["timeout"], fault_gate.LIST_LIMIT)

    def test_a_suite_that_fails_stops_the_gate_with_what_it_said(self):
        with self.assertRaisesRegex(SystemExit, "list gate for sonoff-s61 failed:\nno good"):
            self.run_lists(returncode=1, stderr="no good")

    def test_the_gate_says_what_a_suite_leaves_out_and_keeps_it_out_of_the_ids(self):
        left_out = fault_gate.left_out({"a": "fw-1: why"})
        _, said, files = self.run_lists(stderr=f"moved the old results\n{left_out}\nw.py:1: DeprecationWarning: old\n")
        self.assertEqual([line for line in said if line.startswith("  ")], [f"  {left_out}"] * (len(said) // 2),
                         "a migration's line, or a warning, is not what it leaves out")
        self.assertTrue(all(text == "a\nb\nc\n" for text in files.values()))


class LeftOutTests(unittest.TestCase):
    def test_how_many_are_left_out_is_said_by_issue(self):
        self.assertEqual(fault_gate.left_out({}), "")
        said = fault_gate.left_out({"a": "fw-1: why", "b": "fw-2: another: thing", "c": "fw-1: why"})
        self.assertIn("3 scenarios are left out", said)
        self.assertIn("2 by fw-1, 1 by fw-2", said)

    def test_each_suites_list_and_batch_say_so_beside_the_ids_not_among_them(self):
        for suite in (esp8266, beken):
            for command in (["list"], ["list", "quick"], ["list", "gate", "small"]):
                out, err = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                        mock.patch.object(beken.emulator_stats, "mark"):
                    self.assertEqual(beken.main(command, suite), 0)
                with self.subTest(suite=suite.__name__, command=command):
                    self.assertEqual(err.getvalue().strip(), fault_gate.left_out(suite.NOT_YET))
                    self.assertNotIn("left out", out.getvalue())
        self.assertTrue(fault_gate.left_out(esp8266.NOT_YET))


if __name__ == "__main__":
    unittest.main()
