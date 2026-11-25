"""Where an Espressif device was left, when a run starts
(tools/autoflash/routes/espressif/source.py): past S1 or not, on Tasmota's
own safeboot, or on firmware an earlier release ran part way; and every way
on from a converted device."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import errors, output, records, runs
from tools.autoflash.routes import espressif
from tools.autoflash.routes.espressif import source as espressif_source
from tools.autoflash.state import ATTEMPTED, RunState


class EveryWayOnTests(unittest.TestCase):
    """Every device ends with ESPHome's bootloader: every way on from a
    converted device sends the helper, which writes it (D5) first."""

    def test_every_way_on_writes_esphomes_bootloader_first(self):
        for running in ("tasmota", "esphome", "safeboot", "committed", "untemplated"):
            for firmware in ("tasmota", "esphome", "sonoff"):
                steps = [step for step, _, _ in espressif.steps_for(firmware, running)]
                if not steps or (running in ("safeboot", "committed", "untemplated") and firmware == "tasmota"):
                    continue   # nothing to move, or Tasmota put right where it is
                with self.subTest(running=running, firmware=firmware):
                    self.assertEqual(steps[1:3], ["X3" if running == "esphome" else "L2", "D5"])


class PastS1Tests(unittest.TestCase):
    """A device left on Tasmota's safeboot is past S1 if this computer's run
    of it got there; on firmware an earlier release ran part way, it is no
    route's."""

    def source(self, earlier, safeboot=False, version="15.6.0(safeboot)", running="midway", other_device=(),
               damaged=()):
        from types import SimpleNamespace

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        kept = []
        for index, (done, *_) in enumerate(earlier):
            run = root / f"run{index}"
            run.mkdir(parents=True)
            state = RunState.open(run)
            for step in done:
                # "X3!": stopped before it wrote anything; "X3?": stopped, maybe
                # after; "S1~": cut off as it ran.
                if step.endswith("~"):
                    state.mark(step[:-1], ATTEMPTED)
                elif step.endswith(("!", "?")):
                    state.mark(step[:-1], "failed", **({"nothing_written": True} if step[-1] == "!" else {}))
                else:
                    state.mark(step, "done")
            if index in damaged:
                (run / "autoflash-state.json").write_text("{not json", encoding="utf-8")
            kept.append(run)
        now = root / "now"
        now.mkdir()
        ctx = SimpleNamespace(dir=now, state=RunState.open(now), evidence=now / "live",
                              device=SimpleNamespace(is_safeboot=lambda: safeboot, firmware_version=lambda: version))
        ctx.state.set_input("device_mac", "12:34:56:ab:cd:ef")
        macs = {run: "12:34:56:ab:cd:01" if index in other_device else "12:34:56:ab:cd:ef"
                for index, run in enumerate(kept)}
        with mock.patch.object(runs, "run_directories", return_value=kept), \
             mock.patch.object(records, "mac_of_run", side_effect=macs.get), \
             mock.patch.object(output, "say"):
            return espressif_source.past_the_commit(ctx, running)

    def earlier_part_way(self, *args, **kwargs):
        with self.assertRaises(errors.Abort) as raised:
            self.source(*args, **kwargs)
        self.assertEqual(str(raised.exception), espressif_source.EARLIER_PART_WAY)

    def test_a_run_past_s1_that_did_not_finish(self):
        self.assertEqual(self.source([(["D5", "S1"],)]), "committed")
        self.assertEqual(self.source([(["D5", "S1~"],)]), "committed")   # cut off as it wrote its table
        self.assertEqual(self.source([(["D5", "S1", "F2"],)], running="untemplated"), "committed")

    def test_tasmotas_own_safeboot_is_on_tasmotas_layout(self):
        # Seen asked on Reddit: an ESPHome factory image uploaded through
        # Tasmota's page wrote over its Tasmota: Tasmota's safeboot from then
        # on, which goes on as Tasmota does.
        tasmotas = "15.6.0(release-safeboot)"
        self.assertEqual(self.source([], safeboot=True, version=tasmotas), "safeboot")
        self.assertEqual(self.source([], safeboot=True, version="15.6.0 (development-safeboot)"), "safeboot")
        # Converted here, and finished: Tasmota's own safeboot all the same.
        self.assertEqual(self.source([(["S1", "F2", "F4", "H1"],)], safeboot=True, version=tasmotas), "safeboot")
        # Past S1 on this computer's record: official Tasmota first.
        self.assertEqual(self.source([(["D5", "S1"],)], safeboot=True, version=tasmotas), "committed")

    def test_firmware_an_earlier_release_ran_part_way_is_no_routes(self):
        # The startup firmware, built here, says "(safeboot)"; the mover, the
        # interim Tasmota: found as part way, with no run of this release's
        # past S1 to say otherwise.
        self.earlier_part_way([], safeboot=True, version="15.6.0(safeboot)")
        self.earlier_part_way([], safeboot=True, version="")
        self.earlier_part_way([])
        # That release's commit, its record read: no route of this one's.
        self.earlier_part_way([(["E1", "E2", "E3"],)])
        self.earlier_part_way([(["S1", "F2", "F4", "H1"],)])   # finished

    def test_only_this_devices_runs_count(self):
        self.earlier_part_way([(["S1"],)], other_device=(0,))
        self.assertEqual(self.source([(["S1"],), (["X3"],)], other_device=(1,)), "committed")

    def test_the_latest_run_that_wrote_decides(self):
        self.earlier_part_way([(["S1"],), (["X3"],)])
        # One that wrote nothing - stopped at X3, finding no update service -
        # does not hide the one before.
        self.assertEqual(self.source([(["S1"],), (["X3!"],)]), "committed")
        self.assertEqual(self.source([(["S1"],), ([],)]), "committed")
        self.earlier_part_way([(["S1"],), (["X3?"],)])
        # One that cannot be read is passed over.
        self.assertEqual(self.source([(["S1"],), (["X3"],)], damaged=(1,)), "committed")

    def test_a_tasmota_without_its_template_goes_on_as_tasmota(self):
        # Seen: a converted device that had lost its template, taken for part
        # way, was sent an ESPHome update and waited 4 minutes for an update
        # service no Tasmota has (firmware-liberator discussion #8).
        self.assertEqual(self.source([(["S1", "F2", "F4", "H1"],)], running="untemplated"), "untemplated")
        self.assertEqual(self.source([], running="untemplated"), "untemplated")
        for firmware in ("esphome", "sonoff"):
            self.assertEqual(espressif.steps_for(firmware, "untemplated"), espressif.steps_for(firmware, "tasmota"))
        self.assertEqual([step for step, _, _ in espressif.steps_for("tasmota", "untemplated")], ["A5", "F4"])

    def test_tasmota_and_esphome_are_what_they_say(self):
        for running in ("tasmota", "esphome", "installer"):
            self.assertEqual(self.source([(["S1"],)], running=running), running)


if __name__ == "__main__":
    unittest.main()
