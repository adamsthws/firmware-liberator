"""An issue's type and labels held to tools/repo/beadwork/rules.json
(tools/repo/beadwork/rules.py, run by tools/repo/bin/bw before bw), with the
names the tests use taken from the lists themselves."""

import json
import re
import shutil
import unittest

from tests.repo.test_beadwork_sync import BW, WRAPPER, FakeCheckout, Sandbox, bw_or_skip, script
from tools.repo.beadwork import rules

RULES = rules.load_rules()
TYPE, AREA, OTHER_AREA = RULES["types"][0], RULES["areas"][0], RULES["areas"][-1]
CROSS = RULES["cross_cutting"][0]
# Not in any list, whatever the lists hold.
UNLISTED = "-".join(RULES["types"] + RULES["areas"] + RULES["cross_cutting"])
# Titles starting with a dash, which bw takes as titles: no -- and no dash and one letter.
TITLES = ("-5 dB gain", "-", "-xy", f"-t={TYPE}")


def checked(*argv):
    return rules.checked(list(argv), RULES)


class CreateTests(unittest.TestCase):
    def test_every_type_and_every_area_is_taken(self):
        for kind in RULES["types"]:
            for area in RULES["areas"]:
                self.assertEqual(checked("create", "t", "-t", kind, "--label", area),
                                 ["create", "--labels", area, "t", "-t", kind])

    def test_a_type_is_needed_and_only_a_listed_one(self):
        for argv in (["create", "t", "--label", AREA], ["create", "t", "--label", AREA, "-t"],
                     ["create", "t", "--type", UNLISTED, "--label", AREA],
                     ["create", "t", "-t", TYPE, "-t", UNLISTED, "--label", AREA]):   # the last counts, as in bw
            with self.subTest(argv=argv), self.assertRaisesRegex(rules.Refused, ", ".join(RULES["types"])):
                checked(*argv)
        self.assertEqual(checked("create", "t", "-t", UNLISTED, "--type", TYPE, "--label", AREA)[:3],
                         ["create", "--labels", AREA])

    def test_an_area_is_needed(self):
        for labels in ([], ["--label", CROSS], ["--labels", ",".join(RULES["cross_cutting"])]):
            with self.subTest(labels=labels), self.assertRaisesRegex(rules.Refused, ", ".join(RULES["areas"])):
                checked("create", "t", "-t", TYPE, *labels)

    def test_a_label_in_no_list_is_refused_however_given(self):
        for labels in (["--label", UNLISTED], ["-l", f"{AREA},{UNLISTED}"], ["--labels", UNLISTED],
                       ["--label", AREA, "--label", f" {UNLISTED} "]):
            with self.subTest(labels=labels), self.assertRaisesRegex(rules.Refused, f"'{UNLISTED}'"):
                checked("create", "t", "-t", TYPE, *labels)

    def test_every_label_goes_to_bw_as_one_labels_after_the_command(self):
        self.assertEqual(checked("-C", "there", "create", "a title", "-t", TYPE, "--label", AREA, "-d", "x\ny",
                                 "-l", f"{CROSS}, {OTHER_AREA}", "--no-color", "--label", CROSS),
                         ["-C", "there", "create", "--labels", f"{AREA},{CROSS},{OTHER_AREA}", "a title",
                          "-t", TYPE, "-d", "x\ny", "--no-color"])

    def test_a_flag_that_is_another_flags_value_is_read_as_bw_reads_it(self):
        # -d takes --label as its description, -C its directory wherever it is.
        self.assertEqual(checked("create", "t", "-d", "--label", "-t", TYPE, "--label", AREA),
                         ["create", "--labels", AREA, "t", "-d", "--label", "-t", TYPE])
        self.assertEqual(checked("create", "t", "-t", TYPE, "-C", "-l", "--label", AREA),
                         ["create", "--labels", AREA, "t", "-t", TYPE, "-C", "-l"])
        with self.assertRaisesRegex(rules.Refused, "type"):
            checked("create", "t", "--x-render-as", "-t", TYPE, "--label", AREA)

    def test_a_label_flag_with_no_label_after_it_is_refused(self):
        for flag in ("--label", "-l", "--labels"):
            with self.subTest(flag=flag), self.assertRaisesRegex(rules.Refused, f"^{flag} needs a label"):
                checked("create", "t", "-t", TYPE, "--label", AREA, flag)

    def test_only_the_flags_listed_are_taken_and_each_value_as_a_word_of_its_own(self):
        for flag in rules.BOOL_FLAGS["create"]:
            with self.subTest(flag=flag):
                self.assertEqual(checked("create", "t", "-t", TYPE, "--label", AREA, flag)[-1], flag)
        for word in ("--no-such-flag", "-x", "-T", "--", "-s"):   # -s is --status, update's alone
            with self.subTest(word=word), self.assertRaisesRegex(rules.Refused, f"takes no flag '{word}'"):
                checked("create", "t", "-t", TYPE, "--label", AREA, word)
        for word in (f"--label={AREA}", f"--type={TYPE}"):
            with self.subTest(word=word), self.assertRaisesRegex(rules.Refused, f"two words, not '{word}'"):
                checked("create", "t", "-t", TYPE, "--label", AREA, word)


    def test_any_other_word_starting_with_a_dash_is_a_title_as_bw_takes_it(self):
        for title in TITLES:
            with self.subTest(title=title):
                self.assertEqual(checked("create", title, "-t", TYPE, "--label", AREA),
                                 ["create", "--labels", AREA, title, "-t", TYPE])


class UpdateAndLabelTests(unittest.TestCase):
    def test_update_takes_only_a_listed_type(self):
        self.assertEqual(checked("update", "bw-1", "-t", TYPE), ["update", "bw-1", "-t", TYPE])
        self.assertEqual(checked("update", "bw-1", "-p", "1"), ["update", "bw-1", "-p", "1"])
        with self.assertRaisesRegex(rules.Refused, ", ".join(RULES["types"])):
            checked("update", "bw-1", "--type", UNLISTED)
        self.assertEqual(checked("update", "bw-1", "--json"), ["update", "bw-1", "--json"])
        for word in ("--label", "-l", "--no-such-flag"):
            with self.subTest(word=word), self.assertRaisesRegex(rules.Refused, f"takes no flag '{word}'"):
                checked("update", "bw-1", word, AREA)

    def test_updates_first_word_is_the_id_never_a_flag(self):
        # As bw reads it: the ID is -d, and -t sets the type.
        with self.assertRaisesRegex(rules.Refused, ", ".join(RULES["types"])):
            checked("update", "-d", "-t", UNLISTED)

    def test_label_adds_only_a_listed_label_and_takes_any_off(self):
        for argv in (["label", "bw-1", f"+{AREA}", f"+{CROSS}", "--json"], ["label", "bw-1", OTHER_AREA],
                     ["label", "bw-1", f"-{UNLISTED}"], ["label", "bw-1", "-beadwork-upgrade"]):
            self.assertEqual(checked(*argv), argv)
        for added in (f"+{UNLISTED}", UNLISTED, "+beadwork-upgrade"):
            with self.subTest(added=added), self.assertRaisesRegex(rules.Refused, ", ".join(RULES["cross_cutting"])):
                checked("label", "bw-1", f"+{AREA}", added)

    def test_help_and_every_other_command_are_left_as_they_are(self):
        for argv in (["create", "--help"], ["update", "bw-1", "-h", "-t", UNLISTED], ["list", "--label", UNLISTED],
                     ["--no-color", "create", "t"], []):
            self.assertEqual(checked(*argv), argv)


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class WrapperTests(unittest.TestCase):
    def setUp(self):
        self.checkout = FakeCheckout(self)
        script(self.checkout.installed, "printf '[%s]' \"$@\"\n")

    def test_a_refusal_is_one_line_naming_what_is_allowed_and_bw_never_runs(self):
        for argv, allowed in ((["create", "t", "--label", AREA], RULES["types"]),
                              (["create", "t", "-t", TYPE], RULES["areas"]),
                              (["update", "bw-1", "-t", UNLISTED], RULES["types"]),
                              (["label", "bw-1", f"+{UNLISTED}"], RULES["areas"] + RULES["cross_cutting"])):
            with self.subTest(argv=argv):
                done = self.checkout.run(*argv)
                self.assertEqual((done.returncode, done.stdout), (rules.REFUSED, ""))
                self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
                for name in allowed:
                    self.assertIn(name, done.stderr)
                self.assertIn(rules.GUIDE, done.stderr)

    def test_bw_is_given_every_word_as_it_was_but_the_labels(self):
        done = self.checkout.run("create", "a 'title' $HOME", "-t", TYPE, "--label", AREA, "-d", "two\nlines\n")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout, f"[create][--labels][{AREA}][a 'title' $HOME][-t][{TYPE}][-d][two\nlines\n]")
        self.assertEqual(self.checkout.run("label", "bw-1", f"+{AREA}").stdout, f"[label][bw-1][+{AREA}]")

    def test_the_main_checkout_is_found_once(self):
        # Where bw is installed, and where the Python rules.py runs with is.
        ran, git = self.checkout.top.parent / "ran", self.checkout.bin / "git"
        git.unlink()
        script(git, f'echo "$*" >> "{ran}"\nexec "{shutil.which("git")}" "$@"\n')
        done = self.checkout.run("create", "t", "-t", TYPE, "--label", AREA)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(ran.read_text(encoding="utf-8").splitlines()), 1)


# A word bw knows as no flag.
PROBE = "--no-such-flag"


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class PinnedBwTests(unittest.TestCase):
    """The pinned bw takes the --labels the labels are given to it as, and
    reads each flag rules.py lists as rules.py does: a tripwire for an update
    of bw that reads one differently, which could let a type or label past."""

    def setUp(self):
        bw_or_skip()
        self.box = Sandbox(self)
        self.where = self.box.checkout("a", first=True)

    def test_an_issue_created_through_the_wrapper_has_its_type_and_labels(self):
        box, where = self.box, self.where
        box.run(where, "sh", WRAPPER, "create", "t", "-t", TYPE, "--label", AREA, "--label", CROSS)
        [issue] = json.loads(box.bw(where, "list", "--json"))
        self.assertEqual((issue["type"], sorted(issue["labels"])), (TYPE, sorted([AREA, CROSS])))
        refused = box.run(where, "sh", WRAPPER, "create", "u", "-t", TYPE, check=False)
        self.assertEqual(refused.returncode, rules.REFUSED)
        self.assertEqual(len(json.loads(box.bw(where, "list", "--json"))), 1)

    def unknown(self, command, first, *words):
        """The flag the pinned bw calls unknown in `bw COMMAND FIRST WORDS`,
        run with --dry-run, so nothing is made; None where it calls none so."""
        done = self.box.run(self.where, BW, command, "--dry-run", first, *words, check=False)
        found = re.search(r"unknown flag: (\S+)", done.stderr)
        return found and found.group(1)

    def test_bw_reads_each_flag_as_rules_py_does(self):
        issue = self.box.create(self.where, "t")
        before = self.box.tip(self.where)
        for command, first in (("create", "t"), ("update", issue)):
            for flag in rules.VALUE_FLAGS[command]:
                with self.subTest(command=command, takes_a_value=flag):
                    self.assertIsNone(self.unknown(command, first, flag, PROBE))
            for flag in rules.BOOL_FLAGS[command]:
                with self.subTest(command=command, takes_no_value=flag):
                    self.assertEqual(self.unknown(command, first, flag, PROBE), PROBE)
            with self.subTest(command=command, flag=PROBE):
                self.assertEqual(self.unknown(command, first, PROBE), PROBE)
        for title in TITLES:
            with self.subTest(title=title):
                done = self.box.run(self.where, BW, "create", "--dry-run", title, check=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertRegex(done.stdout, f"^created \\S+: {re.escape(title)}$")
        # bw show has none of these flags, so names the long one each stands for.
        for short, long in rules.SHORT.items():
            with self.subTest(short=short):
                self.assertEqual(self.unknown("show", issue, short), long)
        self.assertEqual(self.box.tip(self.where), before, "a dry run made a commit")


if __name__ == "__main__":
    unittest.main()
