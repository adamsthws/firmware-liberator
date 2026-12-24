"""An image sent again until it is taken (tools/autoflash/routes/resend.py),
the one loop F2, L2, X3 and W2 share: what it sends, restarts, tells and stops
with, the sends and the device stood in for. The steps' own tests hold each
step to it."""
import io
import time
import unittest
import urllib.error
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

    def run_loop(self, outcomes, found, restart=True, back=True, restarted=True,
                 otherwise=None):
        """until_taken with each send raising `outcomes` in turn (None: its
        answer came), every one after them answered, and the look after each
        finding `found` in turn (an exception raised): what it returned, how
        many sends, the restarts (each seen to restart where `restarted`,
        each answering again after where `back`)."""
        outcomes, found, self.sends, restarts = list(outcomes), list(found), 0, mock.Mock()
        self.order = []

        def send():
            self.sends += 1
            self.order.append("send")
            if outcomes and (outcome := outcomes.pop(0)):
                raise outcome

        def look():
            self.order.append("look")
            if isinstance(found[0], BaseException):
                raise found.pop(0)
            return found.pop(0)

        def restarting():
            self.order.append("restart")
            return restarted

        def answering():
            self.order.append("back")
            return back
        restarts.side_effect = restarting
        taker = resend.Taker("ESPHome", "the installer", resend.RUNS_AS_BEFORE, restarts if restart else None,
                             answering if restart else None)
        return resend.until_taken(taker, send, look, otherwise), restarts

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
        restarts.assert_called_once_with()
        self.assertEqual(self.order, ["send", "restart", "back", "send", "look"])
        self.assertEqual(self.told(), ["    ESPHome refused the installer (Not enough space): restarting it and "
                                       "sending again (2 of 3)."])

    def test_a_cut_is_looked_for_as_a_send_taken(self):
        (found, sends), restarts = self.run_loop([ConnectionResetError("reset")], ["the installer"])
        self.assertEqual((found, sends), ("the installer", 1))
        restarts.assert_not_called()

    def test_cut_and_still_there_it_is_restarted_before_the_next_send(self):
        # The taker answering still: the error a cut latches cleared first,
        # not met as a refusal by the next send.
        cut = handover.UpdateCut("cut", "cut")
        (_, sends), restarts = self.run_loop([cut], [None, "the installer"])
        self.assertEqual((sends, self.sends), (2, 2))
        restarts.assert_called_once_with()
        self.assertEqual(self.order, ["send", "look", "restart", "back", "send", "look"])
        self.assertEqual(self.told(), ["    Still on ESPHome, the upload cut part way: restarting it and sending "
                                       "again (2 of 3)."])

    def test_taken_and_still_there_it_is_sent_again_unrestarted(self):
        (_, sends), restarts = self.run_loop([], [None, "the installer"])
        self.assertEqual(sends, 2)
        restarts.assert_not_called()
        self.assertEqual(self.told(), ["    Still on ESPHome: sending the installer again (2 of 3)."])

    def test_a_firmware_with_no_restart_is_sent_again_as_it_is_after_a_cut(self):
        # ESPHome holds its update service till a cut one's wait is over,
        # then takes the next.
        (_, sends), _ = self.run_loop([handover.UpdateCut("cut", "cut"), handover.UpdateRefused("refused", "no slot")],
                                      [None, "the installer"], restart=False)
        self.assertEqual((sends, self.sends), (3, 3))

    def test_a_refusal_after_a_cut_counts(self):
        (_, sends), restarts = self.run_loop([handover.UpdateCut("cut", "cut"), UploadRefused("Not enough space")],
                                             [None, "the installer"])
        self.assertEqual((sends, self.sends), (3, 3))
        self.assertEqual(restarts.call_count, 2)

    def test_cut_and_unseen_it_is_restarted_and_looked_for_again(self):
        # The device answering as nothing after the cut: restarted (or
        # switched off and on by the person), then found where it came back
        # - not waited for as the taker, which it may not come back as.
        unseen = resend.Unseen("nothing answered")
        (found, sends), restarts = self.run_loop([ConnectionResetError("reset")], [unseen, "the installer"])
        self.assertEqual((found, sends, self.sends), ("the installer", 1, 1))
        self.assertEqual(self.order, ["send", "look", "restart", "look"])
        restarts.assert_called_once_with()
        self.assertEqual(self.told(), ["    Neither the installer nor ESPHome answers: restarting the device and "
                                       "looking again."])

    def test_restarted_for_the_look_and_back_on_the_taker_it_is_sent_again_unrestarted(self):
        # That restart cleared what the cut latched.
        (_, sends), restarts = self.run_loop([ConnectionResetError("reset")],
                                             [resend.Unseen("nothing answered"), None, "the installer"])
        self.assertEqual(sends, 2)
        restarts.assert_called_once_with()
        self.assertEqual(self.order, ["send", "look", "restart", "look", "send", "look"])

    def test_not_seen_to_restart_for_the_look_it_is_restarted_before_the_next_send(self):
        # Asked, it never went: what the cut latched is there still.
        (_, sends), restarts = self.run_loop([ConnectionResetError("reset")],
                                             [resend.Unseen("nothing answered"), None, "the installer"],
                                             restarted=False)
        self.assertEqual(sends, 2)
        self.assertEqual(self.order, ["send", "look", "restart", "look", "restart", "back", "send", "look"])

    def test_unseen_after_the_restart_too_the_run_stops_on_it(self):
        again = resend.Unseen("nothing answered within 5 minutes")
        with self.assertRaises(resend.Unseen) as stopped:
            self.run_loop([ConnectionResetError("reset")], [resend.Unseen("first"), again])
        self.assertIs(stopped.exception, again)
        self.assertEqual(self.order, ["send", "look", "restart", "look"])

    def test_unseen_with_a_way_of_the_steps_own_it_is_found_that_way(self):
        # L2 and X3: helper.reach, which asks for the installer's network.
        (found, sends), restarts = self.run_loop([ConnectionResetError("reset")],
                                                 [resend.Unseen("first"), resend.Unseen("not at home")],
                                                 otherwise=lambda: "reached on its network")
        self.assertEqual((found, sends), ("reached on its network", 1))
        restarts.assert_called_once_with()
        (found, _), _ = self.run_loop([ConnectionResetError("reset")], [resend.Unseen("not at home")],
                                      restart=False, otherwise=lambda: "reached on its network")
        self.assertEqual(found, "reached on its network")

    def test_taken_and_unseen_it_is_not_restarted(self):
        # Its answer come, the device took it, and is on its way: found the
        # step's own way, or the run stops, as before the restart for a look.
        (found, _), restarts = self.run_loop([], [resend.Unseen("not at home")],
                                             otherwise=lambda: "reached on its network")
        self.assertEqual(found, "reached on its network")
        restarts.assert_not_called()
        with self.assertRaisesRegex(resend.Unseen, "^nothing answered$"):
            self.run_loop([], [resend.Unseen("nothing answered")])
        self.assertEqual(self.order, ["send", "look"])

    def test_unseen_where_nothing_restarts_it_the_run_stops_at_once(self):
        with self.assertRaisesRegex(resend.Unseen, "^nothing answered$"):
            self.run_loop([ConnectionResetError("reset")], [resend.Unseen("nothing answered")], restart=False)
        self.assertEqual(self.order, ["send", "look"])

    def test_giving_up_after_a_refusal_or_a_cut_it_restarts_the_taker_first(self):
        # So an upload by hand (F2's last resort), or the next run's first
        # send, meets no error the last one latched.
        with self.assertRaises(resend.GaveUp):
            self.run_loop([UploadRefused("Not enough space")] * resend.SENDS, [])
        self.assertEqual(self.order, ["send", "restart", "back"] * resend.SENDS)
        self.assertEqual(self.told()[-1], "    ESPHome refused the installer (Not enough space): restarting it.")
        with self.assertRaises(resend.GaveUp):
            self.run_loop([ConnectionResetError("reset")] * resend.SENDS, [None] * resend.SENDS)
        self.assertEqual(self.order, ["send", "look", "restart", "back"] * resend.SENDS)
        self.assertEqual(self.told()[-1], "    Still on ESPHome, the upload cut part way: restarting it.")
        with self.assertRaises(resend.GaveUp):
            self.run_loop([], [None] * resend.SENDS)
        self.assertEqual(self.order, ["send", "look"] * resend.SENDS, "taken, nothing latched")

    def test_not_answering_again_once_restarted_it_gives_up_for_a_last_resort(self):
        refusal = UploadRefused("Not enough space")
        with self.assertRaisesRegex(resend.GaveUp, r"^ESPHome did not answer again after it was restarted\. It runs "
                                                   "as it did before$") as stopped:
            self.run_loop([refusal], [], back=False)
        self.assertIs(stopped.exception.__cause__, refusal)
        self.assertEqual(self.sends, 1)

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

    def test_an_error_page_in_the_answers_place_is_said_as_one(self):
        page = urllib.error.HTTPError("http://192.0.2.50/u2", 500, "Internal Server Error", {}, io.BytesIO())
        with mock.patch.object(output, "say") as said:
            self.run_loop([page], ["the installer"])
        said.assert_called_once_with("    The upload was answered with an error (500 Internal Server Error): ESPHome "
                                     "may have taken it.")

    def test_refused_on_the_last_send_it_stops_saying_why(self):
        with self.assertRaises(errors.Abort) as stopped:
            self.run_loop([UploadRefused("Not enough space")] * resend.SENDS, [])
        self.assertEqual(str(stopped.exception), "ESPHome did not take the installer, sent 3 times, refusing it the "
                                                 "last (Not enough space). It runs as it did before")

    def test_one_known_not_to_have_come_whole_is_sent_again_with_no_look_for_it(self):
        # An ESP8266's Tasmota, which fetches it from this computer: what it
        # has part of it drops, so the minute's look would find nothing.
        cut = handover.UpdateNotWhole("cut", "100 of 200 bytes sent")
        (_, sends), _ = self.run_loop([cut], ["the installer"])
        self.assertEqual((sends, self.order), (2, ["send", "restart", "back", "send", "look"]))
        self.assertEqual(self.told(), ["    ESPHome did not get all of the installer (100 of 200 bytes sent): "
                                       "restarting it and sending again (2 of 3)."])
        with self.assertRaisesRegex(resend.GaveUp, "^ESPHome did not take the installer, sent 3 times, the last cut "
                                                   "part way \\(100 of 200 bytes sent\\)\\. It runs as it did before$"):
            self.run_loop([cut] * resend.SENDS, [])
        self.assertNotIn("look", self.order)

    def test_never_taken_it_stops_after_sends(self):
        with self.assertRaisesRegex(errors.Abort, "^ESPHome did not take the installer, sent 3 times\\. It runs as it "
                                                  "did before$"):
            self.run_loop([handover.UpdateCut("cut", "cut"), UploadRefused("Not enough space")] * 10, [None] * 10)
        self.assertEqual(self.sends, resend.SENDS)

    def test_giving_up_it_says_why_the_last_send_failed_for_a_last_resort(self):
        # GaveUp, an Abort: caught where a step has a last resort (F2's
        # upload by hand), with the last send's error.
        cut = handover.UpdateCut("cut", "cut")
        with self.assertRaises(resend.GaveUp) as stopped:
            self.run_loop([cut] * resend.SENDS, [None] * resend.SENDS)
        self.assertIs(stopped.exception.__cause__, cut)
        with self.assertRaises(resend.GaveUp) as stopped:
            self.run_loop([], [None] * resend.SENDS)
        self.assertIsNone(stopped.exception.__cause__)
        refusal = UploadRefused("Not enough space")
        with self.assertRaises(resend.GaveUp) as stopped:
            self.run_loop([refusal] * resend.SENDS, [])
        self.assertIs(stopped.exception.__cause__, refusal)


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

    def test_after_a_send_still_there_is_none_and_neither_unseen(self):
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.50"))
        with mock.patch.object(resend, "looked_for", side_effect=["installer", resend.STILL, None, "installer",
                                                                  resend.STILL]) as looked:
            self.assertEqual(resend.after_send(ctx, len, 150, "waiting", None, "not seen"), "installer")
            self.assertIsNone(resend.after_send(ctx, len, 150, "waiting", None, "not seen"))
            with self.assertRaisesRegex(resend.Unseen, "^not seen$"):
                resend.after_send(ctx, len, 150, "waiting", None, "not seen")
            # Given what it finds once the device answers: that, unless still.
            self.assertEqual(resend.after_send(ctx, len, 150, "waiting", None, "not seen", then=lambda: "reached"),
                             "reached")
            self.assertIsNone(resend.after_send(ctx, len, 150, "waiting", None, "not seen", then=lambda: "reached"))
        looked.assert_called_with(ctx, len, 150, "waiting", None)

    def test_with_no_time_it_looks_once(self):
        self.assertEqual(self.look(lambda now, _address: None, within=0), (None, 0.0))
        self.assertEqual(len(self.looks), 1)


if __name__ == "__main__":
    unittest.main()
