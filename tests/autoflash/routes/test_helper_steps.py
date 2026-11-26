"""tools/autoflash/routes/helper_steps.py: what every family's steps through
the helper share - here, the restart into what it wrote."""
import unittest
from unittest import mock

from tools.autoflash import helper_protocol, output
from tools.autoflash.routes import helper_steps


class RestartHelperTests(unittest.TestCase):
    def restart(self, *answers, unattended=False):
        """How many times the helper was asked, what the person was told, and
        whether the restart began."""
        helper = mock.Mock()
        helper.restart.side_effect = list(answers)
        with mock.patch.object(helper_steps.time, "sleep"), mock.patch.object(output, "log_only"), \
                mock.patch.object(helper_steps.prompts, "UNATTENDED", unattended), \
                mock.patch.object(output, "asking_to_switch_now", wraps=output.asking_to_switch_now) as asking, \
                mock.patch.object(output, "tell") as told:
            began = helper_steps.restart_helper(helper, "ESPHome")
        self.switch_asked = asking.called
        return helper.restart.call_count, [call.args[0] for call in told.call_args_list], began

    def test_restarted_or_its_answer_lost_it_is_asked_once(self):
        self.assertEqual(self.restart("Restarting into ota_0 at 0x00020000.\n"), (1, [], True))
        self.assertEqual(self.restart(helper_protocol.NoAnswer("no answer")), (1, [], True))

    def test_its_own_failure_to_begin_is_asked_again_unasked(self):
        failed = helper_protocol.HelperError("The Wi-Fi details did not clear: not restarting.")
        self.assertEqual(self.restart(failed, "Restarting into ota_0 at 0x00020000.\n"), (2, [], True))

    NOT_BEGUN = ((helper_protocol.Refused("The next start would be this bridge again"),),
                 (helper_protocol.HelperError("did not clear"),) * helper_steps.RESTART_TRIES)

    def test_refused_or_failing_every_time_the_person_is_asked_to_switch_it_now_and_told_it_did_not_begin(self):
        for answers in self.NOT_BEGUN:
            with self.subTest(answers=answers):
                asked, told, began = self.restart(*answers)
                self.assertEqual(asked, len(answers))
                self.assertFalse(began)
                self.assertEqual(len(told), 1)
                self.assertIn("did not restart", told[0])
                self.assertIn("switch the device off and on now to start ESPHome. This waits for it.", told[0])
                self.assertTrue(self.switch_asked, "asked as the run waits on it, as a person is")

    def test_unattended_with_nobody_to_ask_the_run_stops_at_once(self):
        for answers in self.NOT_BEGUN:
            with self.subTest(answers=answers), self.assertRaises(helper_steps.Abort) as stopped:
                self.restart(*answers, unattended=True)
            self.assertIn("the installer did not restart into ESPHome", str(stopped.exception))
            self.assertIn("switch the device off and on, which starts it, then run this again", str(stopped.exception))


if __name__ == "__main__":
    unittest.main()
