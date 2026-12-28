"""The go-ahead before a converted device's first write (tools/autoflash/handover.py)."""
import unittest
from unittest import mock

from tools.autoflash import errors, failures, handover, join, output, prompts


class ConsentTests(unittest.TestCase):
    """Only the word itself goes ahead, and q stops; anything else is asked again."""

    def consent(self, *replies):
        from unittest import mock
        import tools.autoflash.prompts as prompts
        self.asked = []
        answers = iter(replies)

        def answer(prompt):
            self.asked.append(prompt)
            return next(answers)
        with mock.patch("builtins.input", side_effect=answer), \
             mock.patch.object(prompts, "_emit"), mock.patch.object(output, "say"):
            return prompts.require_word(prompts.CONSENT_WORD)

    def test_the_go_ahead_is_asked_once_in_a_run(self):
        # Seen: X1 tried again by itself asked for it again, and Enter stopped the run.
        from types import SimpleNamespace
        from unittest import mock
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get))   # the S60's, proven
        with mock.patch.object(prompts, "require_word", return_value=True) as asked, \
             mock.patch.object(prompts, "warning_box"):
            handover.consent_to_leave(ctx, "Tasmota")
            handover.consent_to_leave(ctx, "Tasmota")
        self.assertEqual(asked.call_count, 1)

    def test_refused_it_quits_before_going_on(self):
        # The runner records that nothing was written (runner._execute).
        from types import SimpleNamespace
        ctx = SimpleNamespace(state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get))
        with mock.patch.object(prompts, "require_word", side_effect=prompts.Declined("q")), \
             mock.patch.object(prompts, "warning_box"), self.assertRaises(prompts.Declined):
            handover.consent_to_leave(ctx, "Tasmota")
        self.assertFalse(getattr(ctx, "consented", False))

    def test_proceed_in_any_case_goes_ahead(self):
        for reply in ("PROCEED", "proceed", " Proceed "):
            with self.subTest(reply=reply):
                self.assertTrue(self.consent(reply))

    def test_anything_else_is_asked_again_rather_than_stopping(self):
        # An Enter or a y pressed by habit gets a second chance.
        for reply in ("y", "yes", "proceed now", "procede", ""):
            with self.subTest(reply=reply):
                self.assertTrue(self.consent(reply, "proceed"))
                self.assertEqual(len(self.asked), 2)
                self.assertIn("(q to quit):", self.asked[1])   # how to quit, as at every question
        with mock.patch.object(output, "question", wraps=output.question) as laid_out:
            self.consent("", "PROCEED")
        self.assertEqual(laid_out.call_args.args[0], "Only the TYPED word PROCEED is accepted")

    def test_q_stops(self):
        for reply in ("q", "quit", "Q"):
            with self.subTest(reply=reply):
                with self.assertRaises(prompts.Declined):
                    self.consent("y", reply)

    def test_ctrl_c_there_stops_at_once_as_at_every_question(self):
        # Read as any question is: a Ctrl-C there is not a first press of
        # one during work, whose notice could never be taken away again.
        import signal
        from tools.autoflash import interrupt

        def press(prompt):
            interrupt._on_interrupt(signal.SIGINT, None)
        interrupt.forget_first()
        with mock.patch("builtins.input", side_effect=press), mock.patch.object(interrupt, "_say") as said, \
                self.assertRaises(KeyboardInterrupt):
            prompts.require_word(prompts.CONSENT_WORD)
        said.assert_not_called()
        self.assertFalse(interrupt.pending())


class LostUpdateTests(unittest.TestCase):
    """A device still held by an update cut off part way is waited for, once."""

    def send(self, *outcomes):
        from types import SimpleNamespace
        inputs = {"device_ip": "192.0.2.50", "device_kind": "sonoff-s60"}
        ctx = SimpleNamespace(state=SimpleNamespace(input=inputs.get, require_address=lambda: "192.0.2.50"),
                              esphome_password=None, esphome_key=None)
        with mock.patch.object(handover.esphome_ota, "upload", side_effect=outcomes) as upload, \
                mock.patch.object(handover, "wait_out_lost_update") as waited, \
                mock.patch.object(output, "progress_clear"):
            try:
                self.took = handover.send_as_esphome_update(ctx, b"image", "ESPHome 1")
            finally:
                self.uploads, self.waits = upload.call_count, waited.call_count

    def test_it_waits_for_the_lost_update_and_sends_again(self):
        self.send(handover.esphome_ota.Busy("its update service did not answer"), None)
        self.assertEqual((self.uploads, self.waits), (2, 1))

    def test_still_held_after_the_wait_none_of_it_was_sent(self):
        # For a step that sends it again (routes/resend.py) to send it again,
        # not look for what it never sent.
        busy = handover.esphome_ota.Busy("its update service did not answer")
        with self.assertRaises(handover.UpdateNotSent) as stopped:
            self.send(busy, busy)
        self.assertEqual((self.uploads, self.waits), (2, 1))
        self.assertEqual(stopped.exception.reason, "its update service did not answer")

    def test_the_wait_outlasts_the_devices_own(self):
        clock = iter(range(5000, 6000))
        with mock.patch.object(handover.time, "monotonic", side_effect=lambda: next(clock)), \
                mock.patch.object(handover.time, "sleep"), mock.patch.object(output, "tell"), \
                mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"):
            handover.wait_out_lost_update()
        self.assertGreater(next(clock) - 5000, handover.esphome_ota.DEVICE_DATA_TIMEOUT)

    def test_the_time_sending_leaves_out_the_time_a_question_took(self):
        # For the report: how long the device was busy, not the person.
        with mock.patch.object(handover.time, "monotonic", side_effect=[0.0, 100.0, 112.34]), \
                mock.patch.object(handover.unlock, "ask") as ask:
            self.send(handover.esphome_ota.NeedsPassword(False), None)
        self.assertEqual(self.took, 12.3)
        self.assertEqual(ask.call_args.args[1].secret, handover.errors.ESPHOME_UPDATE_PASSWORD)


class SentAsUpdateTests(unittest.TestCase):
    """An update ESPHome refused, or whose answer was lost, is said as a step
    that sends it again tells them apart (routes/resend.py); anything else
    stops the run as before."""

    def sent(self, raised):
        from types import SimpleNamespace
        ctx = SimpleNamespace(state=SimpleNamespace(input={}.get, require_address=lambda: "192.0.2.50"),
                              esphome_password=None, esphome_key=None)
        with mock.patch.object(handover.unlock, "esphome_port", return_value=3232), \
                mock.patch.object(handover.esphome_ota, "upload", side_effect=raised), \
                self.assertRaises(errors.Abort) as stopped:
            handover.send_as_esphome_update(ctx, b"image", "the installer")
        return stopped.exception

    def test_a_refusal_carries_its_reason_and_reads_as_not_taken(self):
        stopped = self.sent(handover.esphome_ota.Refused("finishing: finishing the update failed"))
        self.assertIsInstance(stopped, handover.UpdateRefused)
        self.assertEqual(stopped.reason, "finishing: finishing the update failed")
        self.assertEqual(str(stopped), "the device did not take the installer, refusing it: finishing: finishing "
                                       "the update failed")
        self.assertEqual((failures.class_of(stopped), failures.classify(str(stopped))), ("not-taken", "not-taken"))

    def test_none_of_it_sent_is_told_from_a_cut(self):
        stopped = self.sent(handover.esphome_ota.Unsent("its update service could not be reached (refused)"))
        self.assertIsInstance(stopped, handover.UpdateNotSent)
        self.assertEqual(stopped.reason, "its update service could not be reached (refused)")

    def test_a_cut_is_told_apart(self):
        for raised in (handover.esphome_ota.Cut("the device closed the connection at block at 8192"),
                       ConnectionResetError("reset"), TimeoutError("timed out")):
            with self.subTest(raised=raised):
                stopped = self.sent(raised)
                self.assertIsInstance(stopped, handover.UpdateCut)
                self.assertEqual(stopped.reason, str(raised))

    def test_anything_else_is_none_of_them(self):
        stopped = self.sent(handover.esphome_ota.OTAError("unsupported ESPHome update protocol 9"))
        self.assertNotIsInstance(stopped, handover.UpdateFailed)


class EsphomeUpdateTransferTests(unittest.TestCase):
    """An update sent to ESPHome as a reading of the signal weighs it: ESPHome
    gives it up only after a silence, so one block, not the whole."""

    def test_its_whole_size_guarded_block_by_block(self):
        transfer = handover.esphome_update(1_700_000)
        self.assertEqual(transfer.size, 1_700_000)
        self.assertEqual(transfer.timeout, handover.esphome_ota.DEVICE_DATA_TIMEOUT)
        self.assertEqual(transfer.guarded, handover.esphome_ota.BLOCK)

    def test_a_weak_reading_goes_on_unless_almost_nothing_gets_through(self):
        transfer = handover.esphome_update(1_700_000)
        for signal in (-76, -90, -96, -99):
            with self.subTest(signal=signal):
                self.assertFalse(join.too_weak(signal, transfer))
        self.assertTrue(join.too_weak(-100, transfer))


if __name__ == "__main__":
    unittest.main()
