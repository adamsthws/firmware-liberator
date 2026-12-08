"""The Claude Code plugin the dev container's managed settings
(.devcontainer/claude-managed-settings.json) turn on, bw-peek, which draws bw's
tickets: held at one commit, so that what runs is what was read, set up to run,
and on in the container only."""

import json
import unittest
from pathlib import Path

from tools.repo.beadwork import claude_hooks

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = json.loads((ROOT / ".devcontainer" / "claude-managed-settings.json").read_text(encoding="utf-8"))
PROJECT_SETTINGS = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
MARKETPLACE = "bw-peek"


class BwPeekTests(unittest.TestCase):
    def test_its_marketplace_is_pinned_to_a_full_commit_of_its_github_repository(self):
        # The plugin is in the marketplace's repository (its source is "./"), so one commit holds both.
        source = SETTINGS["extraKnownMarketplaces"][MARKETPLACE]["source"]
        self.assertEqual(source["source"], "github")
        self.assertRegex(source["repo"], r"^[\w.-]+/[\w.-]+$")
        self.assertRegex(source["ref"], r"^[0-9a-f]{40}$")   # a branch or tag would move on its own

    def test_the_plugin_is_enabled_from_that_marketplace(self):
        self.assertIs(SETTINGS["enabledPlugins"][f"{MARKETPLACE}@{MARKETPLACE}"], True)
        for name in SETTINGS["enabledPlugins"]:
            marketplace = name.split("@", 1)[1]
            self.assertIn(marketplace, SETTINGS["extraKnownMarketplaces"], name)

    def test_the_setting_that_lets_it_run_its_hooks_is_set_where_the_alert_for_its_absence_looks(self):
        self.assertEqual(SETTINGS["env"], {claude_hooks.FUNCTION_HOOKS: "1"})

    def test_the_project_settings_turn_none_of_it_on_so_a_session_on_your_computer_loads_nothing(self):
        for key in ("env", "extraKnownMarketplaces", "enabledPlugins"):
            self.assertNotIn(key, PROJECT_SETTINGS)
        self.assertEqual(set(SETTINGS), {"env", "extraKnownMarketplaces", "enabledPlugins"})

    def test_a_pin_the_weekly_issue_follows_is_the_one_set(self):
        from tools.repo.upstream_integration import judge
        self.assertEqual(judge.settings_pins(), [(SETTINGS["extraKnownMarketplaces"][MARKETPLACE]["source"]["repo"],
                                                  SETTINGS["extraKnownMarketplaces"][MARKETPLACE]["source"]["ref"])])


if __name__ == "__main__":
    unittest.main()
