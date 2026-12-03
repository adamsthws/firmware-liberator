"""The shell scripts that run on your computer keep to what macOS has
(tools/repo/portable_shell.py): its rules, every such script held to them, and
the scripts' help, argument checks and functions run under bash 3.2, macOS's
own, in its official image."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tools.repo import lint, portable_shell

ROOT = Path(__file__).resolve().parents[2]


def tracked_shell_scripts() -> list[str]:
    names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True,
                           text=True).stdout.split("\0")
    return [name for name in names if name and (ROOT / name).is_file() and lint.shell(Path(name))]


class RuleTests(unittest.TestCase):
    def found(self, text):
        return [why for _, why in portable_shell.found_in(text)]

    def test_what_bash_3_2_lacks_is_found(self):
        for line in ("mapfile -t lines < file", "readarray -t a", "declare -A seen", "local -n ref=x",
                     'echo "${name,,}"', 'echo "${name^^}"', 'echo "${x@Q}"', 'echo "${a[-1]}"',
                     "wait -n", "echo $EPOCHSECONDS", "coproc x", "exec {fd}>file", "shopt -s globstar",
                     "[[ -v name ]]", "read -r -t 0.5 x"):
            with self.subTest(line=line):
                self.assertTrue(self.found(line), line)

    def test_an_array_that_may_be_empty_is_expanded_only_where_set(self):
        self.assertTrue(self.found('docker run "${args[@]}" image'))
        self.assertTrue(self.found('for x in "${list[@]}"; do :; done'))
        self.assertTrue(self.found('[[ " ${args[*]} " == *x* ]]'))
        self.assertFalse(self.found('docker run ${args[@]+"${args[@]}"} image'))
        self.assertFalse(self.found('[[ " ${args[*]-} " == *x* ]] && [ ${#args[@]} -gt 0 ]'))
        self.assertFalse(self.found('exec "$@"'))

    def test_gnu_tools_options_are_found(self):
        for line in ("sed -z 's/a/b/' f", "sed -i 's/a/b/' f", "sed -n '2,/x/{/^#/p}' f", "x | sed 's/a\\+//'",
                     "grep -P '\\d' f", "find . -printf '%f\\0'", "ls | xargs -0 -r rm", "stat -c %s f",
                     "date -d yesterday", "realpath -m x", "mktemp \"$f.XXXXXX.part\"", "cp -t dir f",
                     "ln -rs a b", "tar --ignore-failed-read -c f", "rsync -a --ignore-missing-args a b",
                     "x=$(sha256sum < f)", "truncate -s 1024 f", "timeout 5 x", "x | tac",
                     "cores=$(nproc)", "ip -4 route", "cat /proc/meminfo"):
            with self.subTest(line=line):
                self.assertTrue(self.found(line), line)

    def test_what_both_have_is_not(self):
        for line in ("sed -n '2,/x/{/^#/p;}' f", "sed -n 's/^x //p' f", "sed -E 's/a+//' f",
                     "find . -mindepth 1 -maxdepth 1 -print0", "xargs -0 rm", "mktemp \"$f.part.XXXXXX\"",
                     "mktemp -d", "grep -E 'a|b' f", "cp -a a b", "echo --timeout=5", "args+=(--timeout 5)",
                     'docker exec "$NAME" iptables -D x', "shasum -a 256 f", "tar -c -f - --null -T -"):
            with self.subTest(line=line):
                self.assertEqual(self.found(line), [], line)

    def test_a_comment_a_quoted_here_document_and_an_allowed_line_are_passed_over(self):
        self.assertEqual(self.found("# mapfile is bash 4's\necho x  # so is ${x,,}\n"), [])
        self.assertEqual(self.found("python3 - <<'EOF'\nimport sys  # mapfile\nprint('/proc/')\nEOF\necho ok\n"), [])
        self.assertEqual(self.found(f"cores=$(nproc)  # {portable_shell.ALLOWED} - in Linux's container\n"), [])
        self.assertTrue(self.found("python3 - <<'EOF'\nx\nEOF\nmapfile -t a < f\n"))

    def test_each_linux_only_script_is_there(self):
        for name in portable_shell.LINUX_ONLY:
            self.assertTrue((ROOT / name).exists(), f"{name}: in LINUX_ONLY, but gone")

    @unittest.skipIf(shutil.which("git") is None, "no git")
    def test_every_script_that_runs_on_your_computer_keeps_to_them(self):
        found = []
        for name in tracked_shell_scripts():
            if portable_shell.host_side(name):
                text = (ROOT / name).read_text(encoding="utf-8")
                found += [f"{name}:{line}: {why}" for line, why in portable_shell.found_in(text)]
        self.assertEqual(found, [])

    def test_lint_runs_it_on_those_scripts_alone(self):
        linter = next(linter for linter in lint.LINTERS if linter.name == "portable shell")
        self.assertTrue(linter.wants(Path("tools/espressif/emulator/emu.sh")))
        self.assertFalse(linter.wants(Path("tools/espressif/emulator/container/entrypoint.sh")))
        self.assertFalse(linter.wants(Path("tools/repo/copy_checkout.py")))


# The checks run under each bash: W is the checkout, T a folder to write in,
# ESPRESSIF_TAG and BEKENSIM_TAG the images' tags as this computer's bash makes
# them. Every one says what it ran; a failure what it got.
CHECKS = r"""
set -u
failed=0
# expect STATUS TEXT COMMAND...: COMMAND ends with STATUS, saying TEXT.
expect() {
    local status=$1 text=$2 got=0 out
    shift 2
    out=$("$@" 2>&1) || got=$?
    case "$got:$out" in
        "$status:"*"$text"*) echo "ok: $*" ;;
        *) echo "FAIL: $* ended $got (not $status), saying: $(printf '%s' "$out" | head -3)"; failed=1 ;;
    esac
}
for script in tools/espressif/emulator/emu.sh tools/espressif/emulator/unattended-test.sh \
        tools/espressif/emulator/image.sh tools/espressif/emulator/esp8266/esp8266-emu.sh \
        tools/beken/emulator/beken-emu.sh tools/bekensim/image.sh tools/repo/emulator_image.sh \
        tools/repo/emulator-room.sh firmware/helper/esp8266/build.sh website/scripts/preview.sh \
        start.sh liberate.sh; do
    expect 0 "" bash -n "$W/$script"
done

# Help, and what the arguments are checked for, before anything runs.
expect 2 "emu.sh --stub-cloud" bash "$W/tools/espressif/emulator/emu.sh" --bogus
expect 2 "cannot be combined with --cloud" bash "$W/tools/espressif/emulator/emu.sh" --stub-cloud --cloud
expect 2 "--instance needs a number, 1-99" bash "$W/tools/espressif/emulator/emu.sh" --instance 100
expect 2 "unattended-test.sh --readout" bash "$W/tools/espressif/emulator/unattended-test.sh" \
    --fresh --timeout=5 --readout --bogus
expect 2 "beken-emu.sh dump" bash "$W/tools/beken/emulator/beken-emu.sh" --bogus
expect 2 "--instance needs a number, 1-99" bash "$W/tools/beken/emulator/beken-emu.sh" --instance 100 device
expect 2 "--fresh is for device" bash "$W/tools/beken/emulator/beken-emu.sh" --fresh run
expect 2 "wpa2, mixed or wpa3" bash "$W/tools/beken/emulator/beken-emu.sh" --wifi-security open device
expect 2 "--instance is not for test" bash "$W/tools/beken/emulator/beken-emu.sh" --instance 3 test
expect 2 "esp8266-emu.sh" bash "$W/tools/espressif/emulator/esp8266/esp8266-emu.sh" --help
expect 2 "--instance needs a number, 1-99" bash "$W/tools/espressif/emulator/esp8266/esp8266-emu.sh" --instance 0 run
expect 2 "--fresh is for device" bash "$W/tools/espressif/emulator/esp8266/esp8266-emu.sh" --fresh run
expect 2 "image.sh tag" bash "$W/tools/espressif/emulator/image.sh"
expect 2 "image.sh tag" bash "$W/tools/bekensim/image.sh" bogus
expect 2 "usage:" bash "$W/firmware/helper/esp8266/build.sh"
# Each image's tag, the same under either bash: the one published.
expect 0 "$ESPRESSIF_TAG" bash "$W/tools/espressif/emulator/image.sh" tag
expect 0 "$BEKENSIM_TAG" bash "$W/tools/bekensim/image.sh" tag

# The emulators' shared functions, Docker a stand-in saying what it was asked.
mkdir -p "$T/bin"
printf '#!/bin/sh\necho "docker $*" >> "%s/calls"\ncase "$1 $2" in "ps -q") cat "%s/running" ;; esac\n' "$T" "$T" > "$T/bin/docker"
chmod +x "$T/bin/docker"
room() { (set -euo pipefail; PATH="$T/bin:$PATH"; . "$W/tools/repo/emulator-room.sh"; "$@"); }
expect 0 "wpa3" room wifi_security_kind wpa3
expect 2 "needs a kind" room wifi_security_kind ""
expect 0 "" room instance_number 99
expect 2 "needs a number, 1-99" room instance_number 07
expect 2 "needs a number, 1-99" room instance_number 100
printf 'MemAvailable: %s kB\n' 2048000 > "$T/meminfo"; echo "0.5 1 1 1/100 1" > "$T/loadavg"
expect 0 "" env AUTOFLASH_EMULATOR_MEMINFO="$T/meminfo" AUTOFLASH_EMULATOR_LOADAVG="$T/loadavg" \
    bash -c 'set -euo pipefail; . "$0"; wait_for_room 350' "$W/tools/repo/emulator-room.sh"
expect 0 "" env AUTOFLASH_EMULATOR_ROOM_WAIT=0 bash -c '. "$0"; wait_for_room 350' "$W/tools/repo/emulator-room.sh"
: > "$T/running"
expect 0 "" room eval 'NETWORK=net OWN_NETWORK=0; home_network_stop'
printf 'abc\ndef' > "$T/running"
expect 0 "" room eval 'NETWORK=net OWN_NETWORK=0; home_network_stop'
expect 0 "docker stop -t 30 abc def" cat "$T/calls"
printf 'one\n' > "$T/one"; printf 'two\n' > "$T/two"
expect 0 "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855  -" room sha256_each < /dev/null
expect 0 "$(cd "$T" && sha256sum one two)" room eval 'cd "$T" && printf "one\0two\0" | sha256_each'
expect 0 "3:a b||c" room eval 'got=(); read_into got < <(printf "a b\n\nc"); echo "${#got[@]}:${got[0]}|${got[1]}|${got[2]}"'
expect 0 "2:a|b" room eval 'got=(); read_into got "" < <(printf "a\0b\0"); echo "${#got[@]}:${got[0]}|${got[1]}"'
expect 0 "0:" room eval 'got=(); read_into got < /dev/null; echo "${#got[@]}:"'
mkdir -p "$T/files"; : > "$T/files/kept"; ln -s nowhere "$T/files/link"
expect 0 "kept,link," room eval 'printf "kept\0gone\0link\0" | readable_files "$T/files" | tr "\0" ,'
: > "$T/calls"; printf 'abc\n' > "$T/running"
expect 0 "" room eval 'NETWORK=net; stop_network_containers'
expect 0 "docker stop -t 30 abc" cat "$T/calls"

# The emulators' container started with nothing to add: no terminal, no options.
: > "$T/calls"
expect 0 "" bash -c "set -euo pipefail
    $(sed -n '/^emulator_container() {/,/^}/p' "$W/tools/repo/emulator-room.sh")
    ROOT=$T IMAGE=img PATH=$T/bin:\$PATH
    emulator_container -c pass; true" < /dev/null
expect 0 "docker run --rm -i --entrypoint python --user" cat "$T/calls"
# And the Beken emulator's, its tool given no settings.
: > "$T/calls"
expect 0 "" bash -c "set -euo pipefail
    $(sed -n '/^emulator_container() {/,/^}/p' "$W/tools/repo/emulator-room.sh")
    $(sed -n '/^container() {/,/^}/p' "$W/tools/beken/emulator/beken-emu.sh")
    ROOT=$T FIRMWARES=$T/firmwares IMAGE=img PUBLIC_DUMP=dump.bin PATH=$T/bin:\$PATH
    container -c pass; true" < /dev/null
expect 0 "docker run --rm -i --entrypoint python -v $T/firmwares:/opt/beken-emulator/firmwares:ro" cat "$T/calls"
: > "$T/calls"
expect 0 "" bash -c "set -euo pipefail
    $(sed -n '/^in_image() {/,/^}/p' "$W/tools/espressif/emulator/esp8266/esp8266-emu.sh")
    ensure() { :; }
    ROOT=$T IMAGE=img DEVICE=dev PATH=$T/bin:\$PATH
    in_image bekensim x" < /dev/null
expect 0 "docker run --rm --init --name dev --network none" cat "$T/calls"
exit "$failed"
"""


def run_checks(bash: list[str], checkout: str, temp: str) -> subprocess.CompletedProcess:
    tags = {f"{name.upper()}_TAG": subprocess.run(["bash", str(ROOT / script), "tag"], check=True,
                                                  capture_output=True, text=True).stdout.strip()
            for name, script in (("espressif", "tools/espressif/emulator/image.sh"),
                                 ("bekensim", "tools/bekensim/image.sh"))}
    return subprocess.run([*bash, "-c", CHECKS], capture_output=True, text=True, timeout=300,
                          env={**os.environ, **tags, "W": checkout, "T": temp, "AUTOFLASH_EMU_NO_STATS": "1"})


def docker_works() -> bool:
    if shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "version"], capture_output=True, timeout=30).returncode == 0


@unittest.skipIf(shutil.which("bash") is None or shutil.which("sha256sum") is None, "no bash or sha256sum")
class ThisBashTests(unittest.TestCase):
    """The checks themselves, under this computer's bash: they hold here."""

    def test_the_checks_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            done = run_checks(["bash"], str(ROOT), temp)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


@unittest.skipUnless(shutil.which("bash") and shutil.which("sha256sum") and docker_works(), "no Docker")
class Bash32Tests(unittest.TestCase):
    """The same checks under bash 3.2 (portable_shell.BASH_3_2: its image's
    tools are BusyBox's, neither GNU's nor BSD's)."""

    def test_the_checks_pass_under_bash_3_2(self):
        with tempfile.TemporaryDirectory() as temp:
            user = ["-u", f"{os.getuid()}:{os.getgid()}"] if hasattr(os, "getuid") else []
            done = run_checks(["docker", "run", "--rm", *user, "-v", f"{ROOT}:/work:ro", "-v", f"{temp}:/t",
                               "-e", "ESPRESSIF_TAG", "-e", "BEKENSIM_TAG", "-e", "AUTOFLASH_EMU_NO_STATS",
                               "-e", "W=/work", "-e", "T=/t", portable_shell.BASH_3_2, "bash"], "/work", "/t")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("ok: bash -n /work/tools/espressif/emulator/emu.sh", done.stdout)


if __name__ == "__main__":
    unittest.main()
