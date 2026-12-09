"""The ESP8266 fault suite (tools/espressif/emulator/esp8266/fault_suite.py):
its tables, held to the routes it runs and the plans they write by, and what
it judges differently from the Beken suite whose runner it runs through."""

import contextlib
import io
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds, plans, run_record
from tools.autoflash.routes import esp8266 as routes
from tools.autoflash.routes.esp8266 import images
from tools.beken.emulator import fault_suite as runner
from tools.espressif.emulator.esp8266 import check, fault_suite as suite
from tools.repo import fault_gate, fault_points, fault_verdicts

ROOT = Path(__file__).resolve().parents[4]
SECTOR = plans.SECTOR


def writes_of(route=None):
    return [sc for sc in suite.scenarios() if sc.get("part") and (route is None or sc["route"] == route)]


class RouteTests(unittest.TestCase):

    def test_each_routes_steps_are_those_routes_esp8266_runs_less_the_read_only_ones(self):
        for route in ("sonoff>tasmota", "sonoff>esphome", "tasmota>sonoff", "esphome>sonoff"):
            source, target = route.split(">")
            with self.subTest(route):
                self.assertEqual(suite.ROUTES[route], tuple(
                    step for step, _, _ in routes.steps_for(target, source) if step not in routes.READ_ONLY_STEPS))

    def test_a_route_from_a_start_of_the_tests_own_has_the_steps_that_differ_there_in_order(self):
        for route, steps in {**{r: s for r, s in suite.ROUTES.items() if r.startswith("unprobed")},
                             **suite.CUT_ROUTES}.items():
            source, target = route.split(">")
            whole = [step for step, _, _ in routes.steps_for(target, suite.FIRMWARE_OF.get(source, source))]
            with self.subTest(route):
                self.assertEqual(list(steps), [step for step in whole if step in steps])

    def test_every_destructive_step_has_the_timing_and_handling_faults_and_no_other_does(self):
        for route, steps in suite.ROUTES.items():
            for step in steps:
                timed = {sc["id"] for sc in suite.scenarios() if sc["route"] == route and sc["step"] == step
                         and sc["at"] in (10, 90)}
                with self.subTest(route=route, step=step):
                    self.assertEqual(bool(timed), step in routes.DESTRUCTIVE_STEPS)

    def test_no_move_between_converted_firmwares_is_tried(self):
        self.assertFalse([route for route in suite.ROUTES if route in ("tasmota>esphome", "esphome>tasmota")])

    def test_a_cancel_switch_is_tried_up_to_the_routes_first_write_of_its_own(self):
        # Past B2 the device runs the installer, from which either firmware
        # is built; past W1 or I1 Tasmota or ESPHome, between which no move
        # is (MOVE_NOT_BUILT). At the steps the suite faults (ROUTES).
        self.assertEqual(routes.steps_for("esphome", "tasmota"), [routes.MOVE_NOT_BUILT])
        self.assertTrue(routes.steps_for("esphome", "installer"))
        expected = {("sonoff>tasmota", "B2"), ("sonoff>tasmota", "L1"), ("sonoff>tasmota", "W1"),
                    ("sonoff>esphome", "B2"), ("sonoff>esphome", "L1"), ("sonoff>esphome", "I1"),
                    ("unprobed>tasmota", "L1"), ("unprobed>tasmota", "W1"),
                    ("unprobed>esphome", "L1"), ("unprobed>esphome", "I1")}
        for quick in (False, True):
            found = {(sc["route"], sc["step"]) for sc in suite.scenarios(quick) if sc["fault"] == "cancel"
                     and sc["arg"] == "switch"}
            with self.subTest(quick=quick):
                self.assertEqual(found, expected)

    def test_the_end_of_run_check_is_tried_where_a_route_ends_on_tasmota_or_esphome(self):
        self.assertEqual(fault_points.END_CHECK_ROUTES["esp8266"], ("sonoff>tasmota", "sonoff>esphome"))
        with mock.patch.object(suite, "NOT_YET", {}):
            end = [sc for sc in suite.scenarios() if sc["step"] == fault_points.END_CHECK_STEP]
        self.assertEqual({(sc["route"], sc["arg"]) for sc in end},
                         {(route, arg) for route in fault_points.END_CHECK_ROUTES["esp8266"] for arg in (30, 120)})
        # Each not yet (fw-liberator-f41), so left out of the list.
        self.assertLessEqual({sc["id"] for sc in end}, set(suite.NOT_YET))
        self.assertFalse([sc for sc in suite.scenarios() if sc["step"] == fault_points.END_CHECK_STEP])

    def test_a_bad_image_is_tried_where_the_device_checks_it(self):
        found = {sc["step"] for sc in suite.scenarios() if sc["fault"] == "badimage"}
        # Sonoff's updater's digest, and each step whose writes the tool sends
        # spoilt where asked (routes/esp8266/helper.py SPOILT_WRITES).
        self.assertEqual(found, {"B2", *suite.helper.SPOILT_WRITES})
        self.assertNotIn("X3", found, "ESPHome on an ESP8266 takes a spoilt installer")


class DoubleStillTests(unittest.TestCase):
    """A double at a step that moves no data (STILL_STEPS, STILL_ON): its
    second at its own next work (AGAIN_AT), or not tried (DOUBLE_NOT_AT)."""

    def test_each_double_at_a_still_step_has_its_second_moment_or_is_left_out_with_why(self):
        doubles = [sc for sc in suite.scenarios() if sc["fault"] == "double"]
        for sc in doubles:
            marks, _ = suite.scenario_point(sc)
            if "moved" not in marks[-1]:
                with self.subTest(sc["id"]):
                    self.assertIn((sc["route"], sc["step"], sc["arg"]), suite.AGAIN_AT)
        ids = {sc["id"] for sc in doubles}
        for route, step, arg in suite.DOUBLE_NOT_AT:
            self.assertNotIn(f"{route}:{step}:double-{arg}", ids)
            self.assertTrue(suite.DOUBLE_NOT_AT[(route, step, arg)])
        # The seven seen NOT-FIRED: three left out with their reasons, four
        # with a moment of their own.
        for i in ("sonoff>tasmota:F4:double-deviceoff-1", "sonoff>tasmota:F4:double-outage-30",
                  "unprobed>tasmota:L1:double-deviceoff-1", "unprobed>esphome:L1:double-deviceoff-1"):
            self.assertIn(i, ids)


class ReaddressTests(unittest.TestCase):

    def test_a_readdress_is_tried_where_the_device_asks_its_router_again_after_the_step(self):
        # Seen: the pool changed as F4 ended, and Tasmota, running on through
        # the end-of-run check, asked its router nothing: NOT-FIRED.
        ids = {sc["id"] for sc in suite.scenarios() if sc["fault"] == "readdress"}
        self.assertNotIn("sonoff>tasmota:F4:readdress-new", ids)
        self.assertTrue(suite.READDRESS_NOT_AT[("sonoff>tasmota", "F4")])
        for route, steps in suite.ROUTES.items():
            for step in steps:
                if step in routes.DESTRUCTIVE_STEPS and (route, step) not in suite.READDRESS_NOT_AT:
                    self.assertIn(f"{route}:{step}:readdress-new", ids)


class NotYetTests(unittest.TestCase):

    def test_the_scenarios_that_cannot_pass_yet_are_left_out_each_naming_its_issue(self):
        rejoin = {"sonoff>tasmota:end:outage-30", "sonoff>tasmota:end:outage-120", "sonoff>esphome:end:outage-30",
                  "sonoff>esphome:end:outage-120", "sonoff>tasmota:F4:outage-5"}
        self.assertEqual(set(suite.NOT_YET), rejoin | {"tasmota>sonoff:L2:corrupt-once"})
        for i, why in suite.NOT_YET.items():
            with self.subTest(i):
                self.assertTrue(why.startswith("fw-liberator-0cj: " if "corrupt" in i else "fw-liberator-f41: "))
        for quick in (True, False):
            listed = {sc["id"] for sc in suite.scenarios(quick)}
            with mock.patch.object(suite, "NOT_YET", {}):
                every = {sc["id"] for sc in suite.scenarios(quick)}
            self.assertEqual(every - listed, set(suite.NOT_YET) & every, "only these six left out")
        self.assertLessEqual(set(suite.NOT_YET), every, "each one a scenario the full list would have")
        # Their neighbours stay: the other outages there, and L2's other faults.
        for i in ("sonoff>tasmota:F4:outage-15", "sonoff>tasmota:F4:outage-30", "tasmota>sonoff:L2:outage-30",
                  "tasmota>sonoff:R1:corrupt-once"):
            self.assertIn(i, {sc["id"] for sc in suite.scenarios()})


class ScenarioTests(unittest.TestCase):

    def test_ids_are_unique_and_named_as_the_plan_names_them(self):
        ids = [sc["id"] for sc in suite.scenarios()]
        self.assertEqual(len(ids), len(set(ids)))
        for i in ("sonoff>tasmota:L1user1_start-parameter_flag@erased:deviceoff-5",
                  "sonoff>tasmota:L1@high-restart:deviceoff-5", "tasmota>sonoff:L2stage@during:deviceoff-600",
                  "unprobed>tasmota:W2stage@during:deviceoff-600", "sonoff>readout:start:none-unattended",
                  "sonoff>tasmota:B4:diskfull-once", "sonoff>esphome:B2:token-login",
                  "sonoff>tasmota:F4:outage-120", "sonoff>esphome:N1:ownnet-given"):
            self.assertIn(i, ids)

    def test_a_routine_run_is_a_part_of_the_full_list_and_keeps_its_commits_and_windows_edges(self):
        full = {sc["id"] for sc in suite.scenarios()}
        quick = suite.scenarios(quick=True)
        self.assertLessEqual({sc["id"] for sc in quick}, full)
        cuts = [sc for sc in quick if sc.get("part")]
        self.assertTrue({"flag", "pin", "link-head", "app-head", "stage", suite.SECTOR0, suite.COPY}
                        <= {sc["write"] for sc in cuts})
        self.assertFalse([sc for sc in cuts if sc["write"] in ("link-body", "app-body", "settings", "clear")])
        for window in suite.WINDOWS:
            for route in {sc["route"] for sc in writes_of() if suite.window_of(sc) == window}:
                parts = [sc["part"] for sc in writes_of(route) if suite.window_of(sc) == window]
                with self.subTest(window=window, route=route):
                    self.assertTrue({sc["part"] for sc in cuts if sc["route"] == route
                                     and suite.window_of(sc) == window} & {parts[0], parts[-1]})

    def test_each_write_cut_says_its_part_and_class_and_is_a_deviceoff_of_five_seconds_or_a_revive(self):
        for sc in writes_of():
            self.assertEqual((sc["fault"], sc["arg"] in (5, fault_verdicts.UNSEEN_OFF)), ("deviceoff", True))
            self.assertIn(sc["at"], suite.KINDS)
            self.assertTrue(sc["write"] and sc["part"])
        self.assertEqual({sc["step"] for sc in writes_of() if sc["arg"] == fault_verdicts.UNSEEN_OFF},
                         suite.REVIVE_STEPS)

    def test_each_cut_after_a_commit_is_at_the_restart_of_a_plan_its_step_writes(self):
        # The tool says each as "<plan>-restart" (routes/esp8266/helper.py, routes/helper_steps.py):
        # a name typed wrong here would leave its scenarios NOT-REACHED for ever.
        made = {}
        for step, parts in suite.sequences().values():
            made.setdefault(step, set()).update(part.event.split("-")[0] for part in parts if part.event)
        for route, steps in suite.AFTER_COMMIT.items():
            for step, events in steps.items():
                for event in events:
                    with self.subTest(route=route, event=event):
                        self.assertIn(step, suite.ROUTES[route])
                        self.assertRegex(event, r"-restart$")
                        self.assertIn(event.removesuffix("-restart"), made[step])

    def test_the_gate_takes_a_write_cut_by_its_class_not_its_part(self):
        small = fault_gate.gate_scenarios(suite.scenarios, wide=False)
        full = suite.scenarios()
        self.assertEqual({fault_gate.variant(sc) for sc in small}, {fault_gate.variant(sc) for sc in full})
        self.assertLess(len([sc for sc in small if sc.get("part")]), len(writes_of()) / 2)


class WriteTableTests(unittest.TestCase):

    def test_every_plan_a_route_step_makes_is_in_the_table(self):
        names = {part.name.split("-")[0] for _, parts in suite.sequences().values() for part in parts}
        for plan in ("user1", "user1_start", "high", "high_start", "user2", "user2_start", "tasmota", "esphome",
                     "sonoff", "sonoff_start", "boot_bin"):
            self.assertIn(plan, names)

    def test_each_sequence_is_cut_on_one_route_and_every_one_is_cut(self):
        cut = {}
        for sc in writes_of():
            if sc["arg"] == 5:
                sequence, _ = suite.part_of(sc)
                cut.setdefault(sequence, set()).add(sc["route"])
        self.assertTrue(all(len(found) == 1 for found in cut.values()), cut)
        self.assertEqual(set(cut), {key for key, (_, parts) in suite.sequences().items()
                                    if any(part.kinds for part in parts)})

    def test_every_part_is_inside_the_flash_and_where_the_plans_and_layout_put_it(self):
        layout = suite.LAYOUT
        for key, (_, parts) in suite.sequences().items():
            for part in parts:
                with self.subTest(key=key, part=part.name):
                    start, end = part.span
                    self.assertTrue(0 <= start < end <= layout.size)
                    self.assertEqual((start % SECTOR, end % SECTOR), (0, 0))
                    if part.cls in ("flag", "pin"):
                        self.assertEqual(part.span, (layout.flag, layout.flag + SECTOR))
                    if part.cls == "parameters":
                        self.assertEqual(part.span, (layout.params[0], layout.params[1] + SECTOR))
                    if part.window == suite.SECTOR0:
                        self.assertEqual(part.span, (0, SECTOR))

    def test_the_staged_uploads_lie_where_the_emulator_saw_them(self):
        # Seen in the flash journals of fault-free runs (December 2026): Tasmota staged the installer at
        # 0xA4000-0xEF000, ESPHome it compressed at 0xC7000-0xFB000; cuts proved by hand at 0xE0000 (L2)
        # and 0xF0000 (X3, and W2 from lite) land in them.
        spans = {key: next(part for part in parts if part.cls == "stage").span
                 for key, (_, parts) in suite.sequences().items() if any(part.cls == "stage" for part in parts)}
        self.assertEqual(spans["tasmota-stage"], (0xA4000, 0xEF000))
        self.assertEqual(spans["esphome-stage"], (0xC7000, 0xFB000))
        for key, proven in (("tasmota-stage", 0xE0000), ("esphome-stage", 0xF0000), ("lite-stage", 0xF0000)):
            self.assertTrue(spans[key][0] <= proven < spans[key][1], key)

    def test_the_brick_windows_are_sector_0_and_eboots_copy(self):
        for key, (_, parts) in suite.sequences().items():
            for part in parts:
                with self.subTest(key=key, part=part.name):
                    self.assertEqual(part.window is not None,
                                     part.cls in (suite.SECTOR0, suite.COPY))
        self.assertEqual(set(suite.WINDOWS), {suite.SECTOR0, suite.COPY})

    def test_a_commit_sector_is_cut_erased_and_half_written_and_sector_0_at_its_first_bytes(self):
        for key, (_, parts) in suite.sequences().items():
            for part in parts:
                with self.subTest(key=key, part=part.name):
                    if part.cls in ("flag", "link-head", "app-head") and part.kinds:
                        self.assertLessEqual({"erased", "during"}, set(part.kinds))
                    if part.cls == suite.SECTOR0:
                        self.assertEqual(part.kinds, ("erased", "during", "last"))
                    if part.cls in ("link-body", "app-body", "settings", "updater-body", "stage"):
                        self.assertEqual(part.kinds, ("during",))

    def test_the_table_is_the_emulated_devices_whatever_esp8266_kind_it_is(self):
        # A device's ESPHome is its own build (espressif_images.published_image), so I1's parts its.
        asked, real = [], suite.espressif_images.published_image
        suite.sequences.cache_clear()
        self.addCleanup(suite.sequences.cache_clear)
        with mock.patch.object(suite, "STATS_DEVICE", kinds.SONOFF_S26), \
                mock.patch.object(suite.espressif_images, "published_image",
                                  side_effect=lambda kind: asked.append(kind) or real(kind)):
            suite.sequences()
        self.assertEqual(asked, [kinds.SONOFF_S26])
        self.assertIs(suite.LAYOUT, images.LAYOUTS[suite.STATS_DEVICE.layout])

    def test_no_address_is_typed_for_a_write(self):
        source = (ROOT / "tools/espressif/emulator/esp8266/fault_suite.py").read_text(encoding="utf-8")
        table = source[source.index("def sequences()"):source.index("ROUTE_WRITES = {")]
        code = [line for line in table.split('"""')[2].splitlines() if not line.strip().startswith("#")]
        self.assertFalse(re.findall(r"0x[0-9a-fA-F]+", "\n".join(code)))

    def test_the_research_documents_cut_table_names_each_part_and_each_row_a_part(self):
        text = (ROOT / "docs/espressif-research.md").read_text(encoding="utf-8")
        table = text[text.index("| Moving | Cut at | What starts | Scenario |"):]
        rows = [line for line in table.split("\n\n")[0].splitlines()[2:]]
        named = set()
        for row in rows:
            found = re.findall(r"`([^`]+)`", row.split("|")[4])
            with self.subTest(row=row):
                self.assertTrue(found, "every row names its scenario")
            named |= set(found)
        cut = {f"{sc['route']}:{sc['step']}{sc['part']}" for sc in writes_of()}
        self.assertEqual(cut - named, set(), "every part cut is in the table")
        self.assertEqual(named - cut, set(), "every scenario named is one of the suite's")


def made_up_journal(route, leave_out=None, add=None):
    """A journal as a fault-free run of `route` would leave it, by the table:
    each sector of each part erased and written, its first part's sector last
    where it is a commit; a part left out, or a change added after it."""
    lines, number = [], 0
    for _, _, part in suite.route_parts(route):
        if part.name == leave_out or part.optional:
            continue
        for at in range(part.span[0], part.span[1], SECTOR):
            for change, length in (("erase", SECTOR), ("program", 64)):
                number += 1
                lines.append(f"#{number} {change} 0x{at:06x} {length}")
            if at - part.span[0] >= 2 * SECTOR:
                break   # a sector or two of a long part, as the walk reads any of it
        if part.name == add:
            number += 1
            lines.append(f"#{number} program 0x{suite.LAYOUT.init_data:06x} 64")
    return "\n".join(lines) + "\n"


class WalkTests(unittest.TestCase):
    """The write table held to a fault-free run's flash journal (walk)."""

    def test_a_run_as_the_table_says_holds_it_on_every_route(self):
        for route in suite.ROUTE_WRITES:
            with self.subTest(route):
                self.assertEqual(suite.walk(route, made_up_journal(route)), [])

    def test_a_firmwares_own_writes_anywhere_are_passed_over(self):
        journal = made_up_journal("sonoff>tasmota").splitlines()
        journal.insert(3, "#999 erase 0x078000 4096")
        journal.insert(40, "#998 program 0x0f5000 64")   # the installer's record
        self.assertEqual(suite.walk("sonoff>tasmota", "\n".join(journal)), [])

    def test_a_write_the_table_does_not_list_is_named_where_it_came(self):
        found = suite.walk("sonoff>tasmota", made_up_journal("sonoff>tasmota", add="high-high"))
        self.assertEqual(len(found), 1)
        self.assertIn(f"program at 0x{suite.LAYOUT.init_data:06x}", found[0])
        self.assertIn("after L1 high-high", found[0])

    def test_a_part_never_written_is_named(self):
        found = suite.walk("sonoff>tasmota", made_up_journal("sonoff>tasmota", leave_out="tasmota-settings"))
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("W1 tasmota-settings (0x0fb000-0x0fc000) never written"), found)

    def test_a_sector_written_twice_by_two_parts_is_two_writes(self):
        # The SDK's flag at B2, then the installer's pin of it: one sector, two parts.
        journal = made_up_journal("sonoff>tasmota", leave_out="start_pin-flag")
        self.assertTrue(suite.walk("sonoff>tasmota", journal))

    def test_a_routes_kept_journal_stale_makes_its_start_unready(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "OUT", Path(tmp)), \
                mock.patch.object(suite.saved_starts, "recipe_problem", return_value=None):
            self.assertIn("no fault-free journal", suite.start_problem("esphome"))
            suite.journal_of("x>y").parent.mkdir(parents=True)
            for route in suite.chain_routes("esphome"):
                suite.journal_of(route).write_text(made_up_journal(route), encoding="utf-8")
            self.assertIsNone(suite.start_problem("esphome"))
            suite.journal_of("sonoff>esphome").write_text(made_up_journal("sonoff>esphome", leave_out="esphome-eboot"),
                                                          encoding="utf-8")
            self.assertIn("write table is stale", suite.start_problem("esphome"))


class Device:
    """A stand-in instance: its state folder."""

    def __init__(self, state):
        self.state = Path(state)


class CutTests(unittest.TestCase):

    def cut(self, i, flash=b""):
        sc = next(sc for sc in suite.scenarios() if sc["id"] == i)
        with tempfile.TemporaryDirectory() as tmp:
            if flash:
                Path(tmp, "flash.bin").write_bytes(flash)
            return sc, suite.cut_of(Device(tmp), sc)

    def test_a_write_with_an_event_is_cut_at_its_first_change_after_it(self):
        sc, cut = self.cut("sonoff>tasmota:L1high-high_head@erased:deviceoff-5")
        high = suite.build().links[images.HIGH].at
        self.assertEqual(cut["cut"], f"erase:0x{high:06x}:1")
        self.assertEqual(suite.scenario_point(sc)[0][-1], {"event": "phase", "phase": "high-high_head"})
        self.assertEqual(cut["event"], "high-high_head")
        _, cut = self.cut("sonoff>tasmota:L1high-high_head@during:deviceoff-5")
        self.assertEqual(cut["cut"], f"program:0x{high + SECTOR // 2:06x}:1")

    def test_sector_0_is_cut_erased_in_its_body_and_at_its_first_bytes_written_last(self):
        found = {kind: self.cut(f"sonoff>tasmota:W1tasmota-eboot@{kind}:deviceoff-5")[1]["cut"]
                 for kind in ("erased", "during", "last")}
        self.assertEqual(found, {"erased": "erase:0x000000:1", "during": "program:0x000800:1",
                                 "last": "program:0x000000:1"})

    def test_the_installers_pin_at_b2_is_the_second_change_of_the_flag_after_the_sdks(self):
        flag = suite.LAYOUT.flag
        sc, cut = self.cut("sonoff>tasmota:B2start_pin-flag@erased:deviceoff-5")
        self.assertEqual(cut["cut"], f"erase:0x{flag:06x}:2")
        self.assertEqual(suite.scenario_point(sc)[0], [{"event": "began", "step": "B2"}])
        self.assertIsNone(cut["event"])
        self.assertEqual(self.cut("sonoff>tasmota:B2start_pin-flag@last:deviceoff-5")[1]["cut"],
                         f"program:0x{flag:06x}:2")
        self.assertEqual(self.cut("sonoff>tasmota:B2updater-flag@during:deviceoff-5")[1]["cut"],
                         f"program:0x{flag:06x}:1")

    def test_a_parameter_copy_is_the_one_the_flag_does_not_name_as_the_cut_is_armed(self):
        _, cut = self.cut("sonoff>tasmota:L1high_start-parameters@during:deviceoff-5")
        self.assertEqual(cut["cut"], "program:{at}:1")
        first, second = suite.LAYOUT.params
        with tempfile.TemporaryDirectory() as tmp:
            flash = bytearray(b"\xff" * suite.LAYOUT.size)
            Path(tmp, "flash.bin").write_bytes(bytes(flash))
            choose = {**cut["choose"], "flash": str(Path(tmp, "flash.bin"))}
            self.assertEqual(fault_points.chosen_cut({**cut, "choose": choose}), f"program:0x{first:06x}:1")
            flash[suite.LAYOUT.flag] = 0
            Path(tmp, "flash.bin").write_bytes(bytes(flash))
            self.assertEqual(fault_points.chosen_cut({**cut, "choose": choose}), f"program:0x{second:06x}:1")

    def test_a_parameter_copy_is_cut_where_sonoffs_sdk_programs_it_too(self):
        # Sonoff's updater at B2 programs only its parameters' 1180 bytes, from
        # the copy's first byte (its journal): a cut half way into the sector
        # never came (NOT-FIRED). Each kind is at the copy's first byte.
        first = suite.LAYOUT.params[0]
        for i in ("sonoff>tasmota:B2updater-parameters@during:deviceoff-5",
                  "sonoff>tasmota:L1high_start-parameters@during:deviceoff-5"):
            with self.subTest(i):
                _, cut = self.cut(i)
                with tempfile.TemporaryDirectory() as tmp:
                    Path(tmp, "flash.bin").write_bytes(b"\xff" * suite.LAYOUT.size)   # the flag names the second
                    at = int(fault_points.chosen_cut({**cut, "choose": {**cut["choose"],
                                                                         "flash": str(Path(tmp, "flash.bin"))}})
                             .split(":")[1], 16)
                self.assertTrue(first <= at < first + 1180, hex(at))

    def test_the_record_is_cut_in_the_place_not_holding_the_latest_as_its_step_begins(self):
        flash = bytearray(b"\xff" * suite.LAYOUT.size)
        record = run_record.Record(kind="sonoff-s20", firmware="tasmota", chip="esp8266", flash_size=suite.LAYOUT.size,
                                   mac_sha256="0" * 64, run="0123456789ab", begun="2026-01-01")
        place, data = run_record.next_write(b"\xff" * run_record.SIZE, record)
        flash[images.RECORD_AT + place:images.RECORD_AT + place + SECTOR] = data
        _, cut = self.cut("sonoff>tasmota:N1record@during:deviceoff-5", bytes(flash))
        self.assertEqual(cut["cut"], f"program:0x{images.RECORD_AT + SECTOR + SECTOR // 2:06x}:1")
        self.assertEqual(cut["span"], (images.RECORD_AT + SECTOR, images.RECORD_AT + 2 * SECTOR))
        _, cut = self.cut("sonoff>tasmota:N1record@during:deviceoff-5", b"\xff" * suite.LAYOUT.size)
        self.assertEqual(cut["cut"], f"program:0x{images.RECORD_AT + SECTOR // 2:06x}:1")

    def test_a_cut_not_come_by_its_steps_end_is_moved_where_no_run_changes(self):
        # Against every part's span, the optional ones too: the only one over it is R1's restore of
        # Sonoff's backup, which writes only a sector not already right, and no firmware writes it.
        address = int(suite.KEEP_OFF.split(":")[1], 16)
        over = {part.name for _, parts in suite.sequences().values() for part in parts
                if part.span[0] <= address < part.span[1]}
        self.assertEqual(over, {"sonoff-backup"})
        self.assertFalse([firmware for firmware, spans in suite.OWN_WRITES.items()
                          for start, end in spans if start <= address < end])

    def test_the_windows_cuts_are_named_by_it(self):
        self.assertEqual(suite.window_of({"route": "sonoff>tasmota", "step": "W1", "part": "tasmota-eboot"}),
                         suite.SECTOR0)
        self.assertEqual(suite.window_of({"route": "tasmota>sonoff", "step": "L2", "part": "copy-sector0"}), suite.COPY)
        self.assertIsNone(suite.window_of({"route": "tasmota>sonoff", "step": "L2", "part": "stage"}))
        self.assertIsNone(suite.window_of({"route": "tasmota>sonoff", "step": "L2", "fault": "deviceoff"}))


class BrickedTests(unittest.TestCase):

    def bricked(self, serial):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "BRICK_WAIT", 0):
            Path(tmp, "serial.log").write_bytes(serial)
            return suite.bricked(Device(tmp))

    def test_nothing_starting_after_the_cut_is_bricked(self):
        cut = b"[!] power cut at erase 0x000000 (change #12)\n"
        self.assertTrue(self.bricked(b"2nd boot version : 1.7(5d6f877)\n" + cut + b"\n ets Jan  8 2013,rst cause:2\n"))

    def test_a_flash_the_loader_refuses_is_bricked_at_once(self):
        # As the emulator showed it, sector 0 cut erased at W1 (December 2026).
        serial = (b"[!] power cut at erase 0x000000 (change #25951)\n[device] halted; its flash is kept\n"
                  b"invalid ESP image magic\n[device] bekensim refused how it was started (exit status 1): the line "
                  b"above says why\n")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "BRICK_WAIT", 600):
            Path(tmp, "serial.log").write_bytes(serial)
            self.assertTrue(suite.bricked(Device(tmp)))

    def test_eboot_finding_nothing_to_start_over_its_boots_is_bricked(self):
        # As the emulator showed it, X3's eboot copy cut as it erased 0x1000 (December 2026):
        # eboot, its copy's command gone, printing its error over and over, nothing started.
        serial = (b"[!] power cut at erase 0x001000 (change #105)\n[device] halted; its flash is kept\n"
                  b"[CONTROL] 127.0.0.1:7000\n" + b"vffffffff\n~ld\ne:3\n" * 40)
        self.assertTrue(self.bricked(serial))

    def test_a_loader_or_an_app_starting_after_it_is_not(self):
        cut = b"[!] power cut at program 0x001800 (change #12)\n"
        for started in (b"2nd boot version : 1.7(5d6f877)\n", b"jump to run user2 @ 81000\n",
                        b"[I][app:029]: Running through setup()\n", b"autoflash_bridge: joined the home network\n"):
            with self.subTest(started):
                self.assertFalse(self.bricked(cut + started))
        self.assertFalse(self.bricked(b"no cut at all\n"))

    def test_after_any_fault_it_is_judged_from_the_devices_last_switch_off(self):
        # A timed deviceoff, not a write cut: the runner asks after any fault (bricked_now).
        off = b"[device] switched off; its flash is kept\n"
        started = b"2nd boot version : 1.7(5d6f877)\n"
        self.assertTrue(self.bricked(started + off + b" ets Jan  8 2013,rst cause:2\n~ld\n"))
        self.assertFalse(self.bricked(started + off + started))
        # The last loss of power counts: a cut, then the device switched off and on, started.
        cut = b"[!] power cut at erase 0x001000 (change #105)\n"
        self.assertFalse(self.bricked(cut + off + started))
        self.assertTrue(self.bricked(started + cut + started + off + b"~ld\n"))

    def test_a_flash_the_loader_refuses_is_bricked_without_a_cut_or_a_switch_off(self):
        # A software brick: the firmware wrote a sector 0 its loader refuses as it restarted, the boot
        # halted, and the next refused outright. Its container goes with it: the runner must hear it
        # before its next look (look_before_run).
        refused = (b"2nd boot version : 1.7(5d6f877)\ninvalid ESP image magic\n[device] halted; its flash is kept\n"
                   b"invalid ESP image magic\n[device] bekensim refused how it was started (exit status 1): "
                   b"the line above says why\n")
        self.assertTrue(self.bricked(refused))

    def test_a_look_given_less_time_than_brick_wait_says_not_known_as_not_bricked(self):
        # The runner's end_if_bricked has only its RUN_LIMIT left: undecided by then is no brick.
        cut = b"[!] power cut at erase 0x001000 (change #105)\n[device] halted; its flash is kept\n"
        clock = [0.0]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "BRICK_WAIT", 120.0), \
                mock.patch.object(suite.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(suite.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)):
            Path(tmp, "serial.log").write_bytes(cut)
            self.assertFalse(suite.bricked(Device(tmp), within=12))
            self.assertLess(clock[0], 20)
            self.assertTrue(suite.bricked(Device(tmp)), "given BRICK_WAIT, nothing started is a brick")
            self.assertGreaterEqual(clock[0], 120)

    def test_each_look_reads_on_from_the_last_and_finds_a_line_split_between_two(self):
        cut = b"[!] power cut at erase 0x001000 (change #105)\n"
        noise = b"~ld\n" * 20_000
        taken = []
        take = suite.SerialLook.take
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "BRICK_WAIT", 0), \
                mock.patch.object(suite.SerialLook, "take", autospec=True,
                                  side_effect=lambda look, chunk, at: taken.append(len(chunk)) or take(look, chunk, at)):
            serial = Path(tmp, "serial.log")
            serial.write_bytes(noise + cut[:20])
            self.assertFalse(suite.bricked(Device(tmp)), "no power lost yet")
            with serial.open("ab") as more:
                more.write(cut[20:] + b"2nd boot version : 1.7(5d6f877)\n")
            self.assertFalse(suite.bricked(Device(tmp)), "the cut split between two looks, then a start")
            with serial.open("ab") as more:
                more.write(cut + noise)
            self.assertTrue(suite.bricked(Device(tmp)))
        self.assertEqual(taken[0], len(noise) + 20)
        self.assertLess(max(taken[1:]), len(noise) + len(cut) + suite.SERIAL_OVERLAP + 1, "never all of it again")

    def test_bekensim_refusing_its_options_is_no_brick(self):
        # The supervisor says so of any option refused: a harness's misstart, never the device bricked.
        misstart = (b"bad --wifi-security (open, wpa2, mixed or wpa3)\n"
                    b"[device] bekensim refused how it was started (exit status 1): the line above says why\n")
        self.assertFalse(self.bricked(misstart))
        self.assertFalse(self.bricked(b"2nd boot version : 1.7(5d6f877)\n" + misstart))


class BackupWholeTests(unittest.TestCase):
    """The runner judges a run's backup by its suite (backup_held): an
    ESP8266's manifest holds the flash's size and SHA-256, no regions."""

    def test_a_backup_is_whole_where_its_flash_is_as_its_manifest_says(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            instance = mock.Mock(state=Path(tmp))
            self.assertFalse(runner.backup_held(type("Device", (), {"suite": suite, "state": Path(tmp)})()))
            backup = Path(tmp, "work/captures/devices/12-34-56-ab-cd-ef/sonoff-backup")
            backup.mkdir(parents=True)
            (backup / "flash.bin").write_bytes(b"made-up flash")
            self.assertFalse(suite.backup_whole(instance), "no manifest")
            (backup / "backup.json").write_text(json.dumps({"size": 13, "sha256": hashlib.sha256(
                b"made-up flash").hexdigest()}), encoding="utf-8")
            self.assertTrue(suite.backup_whole(instance))
            self.assertTrue(runner.backup_held(type("Device", (), {"suite": suite, "state": Path(tmp)})()))
            (backup / "flash.bin").write_bytes(b"made-up flasH")
            self.assertFalse(suite.backup_whole(instance), "one byte changed")
            (backup / "flash.bin").unlink()
            self.assertFalse(suite.backup_whole(instance), "its flash gone")


class StartHeldTests(unittest.TestCase):

    def held(self, route, state=None, phases=()):
        instance = mock.Mock()
        log = mock.Mock()
        instance.runs.return_value = [log]
        instance.all_events.return_value = [{"event": "phase", "phase": phase} for phase in phases]
        with mock.patch.object(suite, "run_states", return_value=[state or {}]):
            return suite.start_held(instance, {"route": route})

    def test_unprobed_must_go_by_option_a_and_lite(self):
        state = {"inputs": {"esp8266_boot": {"plan": "option-a"}, "esp8266_tasmota": {"route": "via-lite"}}}
        self.assertIsNone(self.held("unprobed>tasmota", state))
        self.assertIn("not option A", self.held("unprobed>tasmota", {"inputs": {"esp8266_boot": {"plan": "high"}}}))
        self.assertIn("not by way of lite",
                      self.held("unprobed>tasmota", {"inputs": {"esp8266_tasmota": {"route": "direct"}}}))

    def test_sonoffs_firmware_in_user2_moves_no_installer_into_user1(self):
        self.assertIsNone(self.held("sonoff2>tasmota", phases=("high-high",)))
        self.assertIn("not in user2", self.held("sonoff2>tasmota", phases=("user1-user1",)))
        self.assertIn("into user2", self.held("unprobed2>tasmota", {"steps": {"W1": {"result": {}}}}))

    def test_the_way_back_from_tasmota2_writes_sonoffs_firmware_into_user2(self):
        self.assertIsNone(self.held("tasmota2>sonoff", {"steps": {"R1": {"result": {"stock_in": "0x81000"}}}}))
        self.assertIn("not user2", self.held("tasmota2>sonoff", {"steps": {"R1": {"result": {"stock_in": "0x1000"}}}}))

    def test_a_start_of_sonoffs_own_firmware_has_no_premise(self):
        self.assertIsNone(self.held("sonoff>tasmota", {"inputs": {"esp8266_boot": {"plan": "option-a"}}}))


class StartsTests(unittest.TestCase):

    def test_each_saved_start_is_made_by_prep_and_each_fresh_one_built(self):
        self.assertEqual(set(suite.STARTS.values()), {"prep"})
        self.assertEqual(suite.needed_starts([{"route": route} for route in {**suite.ROUTES, **suite.CUT_ROUTES}]),
                         {"esphome": "prep", "tasmota": "prep", "tasmota2": "prep"})
        self.assertEqual(set(suite.FRESH) | set(suite.STARTS),
                         {suite.start_of(route) for route in {**suite.ROUTES, **suite.CUT_ROUTES}})

    def test_a_write_cut_from_a_fresh_device_needs_the_start_whose_prep_walks_its_route(self):
        # Its write table held to its route's journal (start_problem), though it begins from no saved start.
        for sc in writes_of():
            with self.subTest(sc["route"]):
                self.assertIn(suite.walked_by(sc["route"]), suite.needed_starts([sc]))
        self.assertEqual(suite.needed_starts(writes_of("unprobed>esphome")), {"esphome": "prep"})
        self.assertEqual(suite.needed_starts([{"route": "unprobed>esphome"}]), {})

    def test_prep_runs_every_route_with_no_fault_once(self):
        ran = [route for start in suite.PREP for route in suite.chain_routes(start)]
        self.assertEqual(sorted(ran), sorted(suite.ROUTE_WRITES))

    def test_a_fresh_start_is_its_test_flash_built_so(self):
        instance = suite.Instance(4)
        self.assertEqual(instance.env[suite.CHIP_SETTING], str(suite.CHIP))
        for start, options in suite.FRESH.items():
            with self.subTest(start), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(check.public_dump, "fetched", side_effect=lambda f: b"x"):
                instance.state = Path(tmp) / "state-4"
                with mock.patch.object(instance, "stop"), mock.patch.object(instance, "sh") as sh:
                    instance.reset(start)
                self.assertEqual(sh.call_args.args, ("flash", *options))
        with self.assertRaises(ValueError):
            instance.reset("openbeken")

    def test_an_earlier_app_named_is_built_into_each_fresh_start_but_one_on_user2(self):
        # A start on user2 is the device after Sonoff's own update to its release.
        instance = suite.Instance(4)
        for start, options in suite.FRESH.items():
            with self.subTest(start), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict("os.environ", {check.STOCK_APP_SETTING: "/apps/earlier.bin"}), \
                    mock.patch.object(check.public_dump, "fetched", side_effect=lambda f: b"x"):
                instance.state = Path(tmp) / "state-4"
                with mock.patch.object(instance, "stop"), mock.patch.object(instance, "sh") as sh:
                    instance.reset(start)
                app = () if "--user2" in options else ("--app", "/apps/earlier.bin")
                self.assertEqual(sh.call_args.args, ("flash", *options, *app))

    def test_a_start_of_the_suites_own_is_waited_for_on_the_firmware_it_runs(self):
        # Seen: `unprobed` and `sonoff2` waited for as answering on port 80, as a
        # converted device is, and NOT-READY though online at the stub.
        instance = suite.Instance(4)
        for start, firmware in (("unprobed", "sonoff"), ("sonoff2", "sonoff"), ("tasmota2", "tasmota"),
                                ("sonoff", "sonoff")):
            with self.subTest(start), mock.patch.object(check.Instance, "start", return_value=True) as started:
                instance.start(start)
            self.assertEqual(started.call_args.args[0], firmware)

    def test_a_saved_start_is_copied_and_its_runs_are_not_the_scenarios(self):
        instance = suite.Instance(4)
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp, "saved")
            (saved / "work/captures/devices/x/runs/1").mkdir(parents=True)
            (saved / "work/captures/devices/x/runs/1/run.log").write_text("ran", encoding="utf-8")
            (saved / "flash.bin").write_bytes(b"\xff")
            instance.state = Path(tmp) / "state-4"
            with mock.patch.object(suite, "saved", return_value=saved), mock.patch.object(instance, "stop"), \
                    mock.patch.object(instance, "sh") as sh:
                instance.reset("tasmota")
            sh.assert_not_called()
            self.assertEqual((instance.state / "flash.bin").read_bytes(), b"\xff")
            self.assertEqual(instance.runs(), [])

    def test_what_a_saved_start_keeps_and_leaves_out(self):
        self.assertEqual(suite.keep_for_saving("/state", ["flash.bin", "serial.log", "flash.journal", "power",
                                                          "stub-update", "work", "control-port"]),
                         ["serial.log", "flash.journal", "power", "control-port"])
        self.assertEqual(suite.keep_for_saving("/state/work", ["captures", "tools"]), ["tools"])

    def test_its_recipe_names_what_it_was_made_with(self):
        recipe = suite.recipe_of("tasmota2")
        self.assertEqual(recipe["slot"], "user2")
        self.assertEqual(recipe["tasmota"], routes.published_version(kinds.SONOFF_S20, "tasmota"))
        self.assertEqual(suite.recipe_of("tasmota")["slot"], "user1")


class GateTests(unittest.TestCase):

    def test_it_declares_the_s20_as_its_wide_gate_device(self):
        self.assertEqual((suite.GATE.family, suite.GATE.wide, suite.GATE.samples), ("esp8266", kinds.SONOFF_S20, ()))
        self.assertEqual(suite.gate_run(kinds.SONOFF_S20), ((), {}))
        other = next(kind for kind in kinds.EVERY if kind.family == "esp8266" and kind is not kinds.SONOFF_S20)
        self.assertEqual(suite.gate_run(other), ((), {suite.DEVICE_SETTING: other.key}))

    def test_its_command_line_is_the_runners_with_its_usage(self):
        for word in ("prep", "starts", "check", "list", "batch", "report", "status", "found", "share"):
            self.assertIn(f"fault_suite.py {word}", suite.__doc__)
        self.assertNotIn("prep-update", suite.__doc__)
        with mock.patch("builtins.print") as printed:
            self.assertEqual(suite.main(["list", "gate", "small"]), 0)
        self.assertTrue(printed.call_args_list)
        with contextlib.redirect_stderr(io.StringIO()), mock.patch("builtins.print"):
            self.assertEqual(suite.main(["list", "openbeken"]), 2)
            self.assertEqual(suite.main(["nothing"]), 2)

    def test_its_main_is_one_call(self):
        source = (ROOT / "tools/espressif/emulator/esp8266/fault_suite.py").read_text(encoding="utf-8")
        self.assertIn("def main(argv: list[str]) -> int:\n    return runner.main(argv, THIS)\n", source)

    def test_its_handshakes_are_noted_and_not_judged(self):
        self.assertFalse(suite.HANDSHAKES_JUDGED)
        self.assertTrue(runner.HANDSHAKES_JUDGED)


class ReportTests(unittest.TestCase):

    def test_each_windows_cuts_are_said_with_the_writes_beside_them(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "RESULTS", Path(tmp, "results.jsonl")):
            Path(tmp, "results.jsonl").write_text(json.dumps(
                {"id": "sonoff>tasmota:W1tasmota-eboot@erased:deviceoff-5", "verdict": "EXPECTED-BRICK",
                 fault_verdicts.POINTS: True}) + "\n", encoding="utf-8")
            lines = suite.window_report()
        self.assertIn(suite.SECTOR0, lines[0])
        mine = [line for line in lines if "W1tasmota-eboot@erased" in line]
        self.assertTrue(mine and "EXPECTED-BRICK" in mine[0], lines)
        self.assertTrue([line for line in lines if "beside it" in line and "tasmota_head" in line])
