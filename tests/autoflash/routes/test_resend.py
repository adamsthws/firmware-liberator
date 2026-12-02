"""An image sent again until it is taken (tools/autoflash/routes/resend.py),
the one loop L2, X3 and W2 share: what it sends, restarts, tells and stops
with, the sends and the device stood in for. The steps' own tests hold each
step to it."""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import errors, handover, output
from tools.autoflash.device import UploadRefused
from tools.autoflash.routes import resend


class UntilTakenTests(unittest.TestCase):

    def setUp(self):
        for name in ("say", "tell"):
            patch = mock.patch.object(output, name)
            patch.start()
            self.addCleanup(patch.stop)

    def run_loop(self, outcomes, found, restart=True, last_refused=lambda reason: ""):
        """until_taken with each send raising `outcomes` in turn (None: its
        answer came), every one after them answered, and the look after each
        finding `found` in turn: what it returned, how many sends, the
        restarts."""
        outcomes, found, self.sends, restarts = list(outcomes), list(found), 0, mock.Mock()

        def send():
            self.sends += 1
            if outcomes and (outcome := outcomes.pop(0)):
                raise outcome
        taker = resend.Taker("ESPHome", "the installer", resend.RUNS_AS_BEFORE, restarts if restart else None)
        return resend.until_taken(taker, send, lambda: found.pop(0), last_refused), restarts

    def told(self):
        return [str(c.args[0]) for c in output.tell.call_args_list]

    def test_taken_at_once_it_is_found_and_one_send_counted(self):
        (found, sends), restarts = self.run_loop([], ["the installer"])
        self.assertEqual((found, sends, self.sends), ("the installer", 1, 1))
        restarts.assert_not_called()

    def test_a_firmware_that_clears_a_refusal_itself_is_sent_again_without_a_restart(self):
        (_, sends), _ = self.run_loop([handover.UpdateRefused("refused", "no slot")], ["the installer"],
                                      restart=False)
        self.assertEqual(sends, 2)
        self.assertEqual(self.told(), ["    ESPHome refused the installer (no slot): sending again (2 of 3)."])

    def test_one_that_latches_it_is_restarted_first_given_the_refusal(self):
        refusal = UploadRefused("Not enough space")
        (_, sends), restarts = self.run_loop([refusal], ["the installer"])
        restarts.assert_called_once_with(refusal)
        self.assertEqual(self.told(), ["    ESPHome refused the installer (Not enough space): restarting it and "
                                       "sending again (2 of 3)."])

    def test_a_cut_is_looked_for_as_a_send_taken(self):
        (found, sends), restarts = self.run_loop([ConnectionResetError("reset")], ["the installer"])
        self.assertEqual((found, sends), ("the installer", 1))
        restarts.assert_not_called()

    def test_the_refusal_straight_after_a_cut_is_not_counted(self):
        (_, sends), restarts = self.run_loop([handover.UpdateCut("cut", "cut"), UploadRefused("Not enough space")],
                                             [None, "the installer"])
        self.assertEqual((sends, self.sends), (2, 3))
        restarts.assert_called_once()
        self.assertIn("    ESPHome refused the installer (Not enough space), as it may refuse the send after one cut "
                      "part way: not counting that send, restarting it and sending again (2 of 3).", self.told())

    def test_a_firmware_that_latches_no_refusal_counts_the_one_after_a_cut(self):
        # ESPHome holds its update service till a cut one's wait is over,
        # then takes the next: a refusal then is one of its own.
        (_, sends), _ = self.run_loop([handover.UpdateCut("cut", "cut"), handover.UpdateRefused("refused", "no slot")],
                                      [None, "the installer"], restart=False)
        self.assertEqual((sends, self.sends), (3, 3))

    def test_none_of_it_sent_it_is_sent_again_unlooked_for(self):
        (found, sends), restarts = self.run_loop([handover.UpdateNotSent("failed: busy", "busy")], ["the installer"])
        self.assertEqual((found, sends, self.sends), ("the installer", 2, 2))
        restarts.assert_not_called()
        self.assertEqual(self.told(), ["    None of the installer reached ESPHome (busy): sending again (2 of 3)."])
        with self.assertRaisesRegex(errors.Abort, "^ESPHome did not take the installer, sent 3 times, none of the "
                                                  "last reaching it \\(busy\\)\\. It runs as it did before$"):
            self.run_loop([handover.UpdateNotSent("failed: busy", "busy")] * resend.SENDS, [])

    def test_a_cut_is_said_in_its_own_words_not_its_steps(self):
        with mock.patch.object(output, "say") as said:
            self.run_loop([handover.UpdateCut("sending the installer to the device failed: reset", "reset")],
                          ["the installer"])
        said.assert_called_once_with("    The upload's answer did not come (reset): ESPHome may have taken it.")

    def test_refused_on_the_last_send_it_stops_with_what_is_added(self):
        with self.assertRaises(errors.Abort) as stopped:
            self.run_loop([UploadRefused("Not enough space")] * resend.SENDS, [],
                          last_refused=lambda reason: f". Said: {reason}")
        self.assertEqual(str(stopped.exception), "ESPHome did not take the installer, sent 3 times, refusing it the "
                                                 "last (Not enough space). It runs as it did before. Said: Not enough "
                                                 "space")

    def test_never_taken_it_stops_after_sends_and_uncounted_at_most(self):
        with self.assertRaisesRegex(errors.Abort, "^ESPHome did not take the installer, sent 3 times and refused 2 "
                                                  "more after a cut, not counted\\. It runs as it did before$"):
            self.run_loop([handover.UpdateCut("cut", "cut"), UploadRefused("Not enough space")] * 10, [None] * 10)
        self.assertEqual(self.sends, resend.SENDS + resend.UNCOUNTED_AT_MOST)


class LookedForTests(unittest.TestCase):
    """The look after each send, on either chip family: what the device
    answers as, or the firmware sent to there still, a while on. Time passes
    only as it sleeps."""

    def look(self, answers, still_there=None, within=150.0, address="192.0.2.50"):
        clock, self.looks = [0.0], []

        def sleep(seconds):
            clock[0] += seconds
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: address))

        def answering(found):
            self.looks.append(clock[0])
            return answers(clock[0], found)
        with mock.patch.object(time, "sleep", side_effect=sleep), \
                mock.patch.object(time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"):
            return resend.looked_for(ctx, answering, within, "waiting", still_there), clock[0]

    def test_what_it_answers_as_is_found(self):
        self.assertEqual(self.look(lambda now, _address: "installer" if now >= 30 else None), ("installer", 30.0))

    def test_still_on_what_it_was_sent_to_a_while_on_it_is_still(self):
        found, at = self.look(lambda now, _address: None, still_there=lambda address: address == "192.0.2.50")
        self.assertEqual(found, resend.STILL)
        self.assertGreater(at, resend.STILL_THERE_AFTER)
        self.assertLess(at, resend.STILL_THERE_AFTER + 5, "not the whole wait")

    def test_on_what_it_was_sent_to_before_then_is_not_still(self):
        # The firmware sent to answers a moment before it restarts into what
        # it took: still only STILL_THERE_AFTER into the look.
        found, _ = self.look(lambda now, _address: "installer" if now >= 45 else None, still_there=lambda _a: True)
        self.assertEqual(found, "installer")

    def test_neither_by_the_end_is_none(self):
        self.assertEqual(self.look(lambda now, _address: None, still_there=lambda _a: False), (None, 150.0))

    def test_not_found_on_the_network_its_answers_are_asked_all_the_same(self):
        # A helper's own network, up where it could not join the home one.
        found, _ = self.look(lambda now, address: "its own network" if address is None else None,
                             still_there=lambda _a: True, address=None)
        self.assertEqual(found, "its own network")

    def test_with_no_time_it_looks_once(self):
        self.assertEqual(self.look(lambda now, _address: None, within=0), (None, 0.0))
        self.assertEqual(len(self.looks), 1)


if __name__ == "__main__":
    unittest.main()
