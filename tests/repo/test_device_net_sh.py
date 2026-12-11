"""device-net.sh, every emulated device's container made its home router:
its network, its DHCP and DNS, the device's own network's tunnel, and its
eWeLink, with stand-ins for the commands it runs as root."""

import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEVICE_NET = ROOT / "tools" / "repo" / "device-net.sh"


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class DeviceNetRouterTests(unittest.TestCase):
    """device-net.sh makes the container the device's home router: .1 on the
    network, the device's pool where Docker hands out nothing, and every
    connection the device makes off the network sent to the stub there."""

    def commands(self, address="198.18.61.130/24", then=None, esp8266=None, record=True, security=None,
                 stub_wait=None):
        with tempfile.TemporaryDirectory() as tmp:
            calls = Path(tmp, "calls")
            state = Path(tmp, "state")
            state.mkdir()
            if record:
                (state / "stub-device.json").write_text("{}", encoding="utf-8")
            record = '#!/bin/sh\necho "$(basename "$0") $*" >> %s\n' % calls
            fakes = {
                "ip": record + "case \"$*\" in\n"
                      "  '-4 -o address show dev eth0') echo '2: eth0    inet %s brd x scope global eth0';;\n"
                      "esac\n" % address,
                "iptables": record, "dnsmasq": record, "setpriv": record, "chown": record,
                # The stub makes its CA, which device-net.sh waits for. The
                # ESP8266's stub stops at once ("dies"), or runs until it is
                # stopped - saying so in stub-stopped - or the test ends; it
                # answers its port once it is up ("answers"), or never
                # ("silent"). An ask not answered takes 0.3 s, as on a busy
                # computer; one answered is recorded as "answered".
                "python3": record + "touch %s/ca.crt %s/leaf.crt %s/leaf.key\n" % (state, state, state)
                + 'case "$*" in\n'
                  '  *stub_server.py*) [ "$FAKE_STUB" = dies ] && exit 1\n'
                  '    trap "touch {tmp}/stub-stopped; exit 0" TERM\n'
                  '    [ "$FAKE_STUB" = answers ] && touch {tmp}/stub-up\n'
                  '    while [ -d {tmp} ]; do sleep 1 & wait $!; done ;;\n'
                  '  *create_connection*) [ -f {tmp}/stub-up ] || {{ sleep 0.3; exit 1; }}\n'
                  '    echo answered >> {calls} ;;\n'
                  'esac\n'.format(tmp=tmp, calls=calls),
            }
            for name, text in fakes.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
                Path(tmp, name).chmod(0o755)
            done = subprocess.run(["bash", str(DEVICE_NET)], capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}",
                                       "DEVICE_NET_RUN": str(Path(tmp, "run")), "DEVICE_STATE": str(state),
                                       "HOST_UID": "1000", "HOST_GID": "1000",
                                       **({"DEVICE_WIFI_SECURITY": security} if security else {}),
                                       **({"DEVICE_STUB_WAIT": stub_wait} if stub_wait else {}),
                                       **({"DEVICE_FAMILY": "esp8266", "DEVICE_FLASH": "/state/flash.bin",
                                           "DEVICE_SSID": "home-wifi", "DEVICE_PASSWORD": "made-up-password",
                                           "DEVICE_CONTROL_PORT": "7000", "DEVICE_OTP_MAC": "12:34:56:e3:8e:04",
                                           "FAKE_STUB": esp8266}
                                          if esp8266 else {})})
            # A stub the script gave up on is stopped: up to 5 s for the
            # stand-in's word.
            self.stub_stopped = False
            for _ in range(50 if esp8266 == "silent" else 0):
                self.stub_stopped = Path(tmp, "stub-stopped").exists()
                if self.stub_stopped:
                    break
                time.sleep(0.1)
            if then is not None:
                Path(tmp, "run", "leases").write_text("1 12:34:56:ab:cd:ef 198.18.61.50 device *\n", encoding="utf-8")
                calls.write_text("", encoding="utf-8")
                subprocess.run(["sh", str(Path(tmp, "run", "router")), *then], capture_output=True, timeout=30,
                               env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"})
                self.leases = Path(tmp, "run", "leases").read_text(encoding="utf-8")
            return done, calls.read_text(encoding="utf-8") if calls.exists() else ""

    def test_the_router_starts_again_forgetting_the_devices_address(self):
        # As a router may, when a device restarts: the fault suite's readdress.
        done, calls = self.commands(then=["55"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--dhcp-range=198.18.61.55,198.18.61.59,", calls)
        self.assertEqual(self.leases, "")

    def test_the_router_starts_again_with_a_pool_below_the_devices_address(self):
        # dnsmasq gives a device the address its MAC hashes to: one at .57
        # moves only to a pool that leaves .57 out.
        done, calls = self.commands(then=["50", "54"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--dhcp-range=198.18.61.50,198.18.61.54,", calls)
        self.assertEqual(self.leases, "")

    def test_the_container_is_the_devices_router_and_cloud(self):
        done, calls = self.commands()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ip address add 198.18.61.1/24 dev br0", calls)
        dnsmasq = next(line for line in calls.splitlines() if line.startswith("dnsmasq "))
        self.assertIn("--dhcp-range=198.18.61.50,198.18.61.59,", dnsmasq)
        self.assertIn("--dhcp-option=option:router,198.18.61.1", dnsmasq)
        self.assertIn("--address=/#/198.18.61.1", dnsmasq)
        self.assertIn("-s 198.18.61.48/28 ! -d 198.18.61.0/24 -j DNAT --to-destination 198.18.61.1", calls)
        self.assertIn("--bind 198.18.61.1", calls)

    def test_what_the_device_sends_the_whole_network_is_not_sent_to_the_router(self):
        # Its mDNS answers to 224.0.0.251, as a broadcast, reach every computer
        # on its Wi-Fi: rewritten for the router, Home Assistant never found it.
        done, calls = self.commands()
        self.assertEqual(done.returncode, 0, done.stderr)
        rules = [line for line in calls.splitlines() if line.startswith("iptables -t nat -A PREROUTING")]
        dnat = next(i for i, rule in enumerate(rules) if "-j DNAT" in rule)
        for group in ("224.0.0.0/4", "255.255.255.255"):
            with self.subTest(group=group):
                kept = [i for i, rule in enumerate(rules) if f"-d {group} -j RETURN" in rule]
                self.assertTrue(kept and kept[0] < dnat, rules)

    def test_the_devices_own_network_is_bridged_into_the_tunnel_with_no_address(self):
        done, calls = self.commands()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("ip link add own0 type vxlan id 42 group 239.255.42.1 dev br0 dstport 4789", calls)
        self.assertIn("ip link set tap1 master br1", calls)
        self.assertIn("ip link set own0 master br1", calls)
        self.assertNotIn("dev br1", calls.replace("master br1", ""))
        self.assertIn("--own-tap tap1", calls)

    def test_a_beken_devices_supervisor_is_device_bekensim(self):
        done, calls = self.commands()
        self.assertEqual(done.returncode, 0, done.stderr)
        runs = [line for line in calls.splitlines() if line.startswith("setpriv ") and "--state" in line]
        self.assertEqual(len(runs), 2, calls)   # the flash made, then the device run
        for line in runs:
            self.assertIn("/device_bekensim.py --state", line)
        self.assertIn("--prepare", runs[0])
        self.assertIn("--own-tap tap1", runs[1])
        self.assertNotIn("--wifi-security", runs[1])        # WPA2, bekensim's own default

    def test_a_beken_devices_access_point_advertises_the_kind_given(self):
        # DEVICE_WIFI_SECURITY, the one path for both families (bekensim --wifi-security).
        done, calls = self.commands(security="wpa3")
        self.assertEqual(done.returncode, 0, done.stderr)
        run = [line for line in calls.splitlines() if line.startswith("setpriv ") and "--state" in line][-1]
        self.assertIn("/device_bekensim.py --state", run)
        self.assertIn("--wifi-security wpa3", run)

    def test_a_network_not_a_24_is_refused(self):
        done, calls = self.commands("10.0.0.5/16")
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("br0", calls)


    def test_an_esp8266_device_starts_once_its_stub_answers(self):
        done, calls = self.commands(esp8266="answers")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = calls.splitlines()
        stub = next(i for i, line in enumerate(lines) if "stub_server.py" in line)
        device = next(i for i, line in enumerate(lines) if line.startswith("setpriv") and "esp8266/device.py" in line)
        # The last ask before the device, the one answered: the stub, started
        # in the background, may log after the script's first asks.
        asked = max(i for i, line in enumerate(lines[:device]) if "create_connection" in line)
        self.assertLess(stub, asked)
        self.assertLess(asked, device)
        self.assertEqual(lines.count("answered"), 2)    # the wait's, then the check's: no more once answered
        self.assertIn("--otp-mac 12:34:56:e3:8e:04", lines[device])
        self.assertNotIn("--wifi-security", lines[device])        # WPA2, bekensim's own default

    def test_an_esp8266_devices_access_point_advertises_the_kind_given(self):
        done, calls = self.commands(esp8266="answers", security="wpa3")
        self.assertEqual(done.returncode, 0, done.stderr)
        device = next(line for line in calls.splitlines() if line.startswith("setpriv") and "esp8266/device.py" in line)
        self.assertIn("--password made-up-password --otp-mac", device)
        self.assertIn("--wifi-security wpa3", device)

    def test_an_esp8266_devices_stub_takes_the_record_there_is(self):
        _, calls = self.commands(esp8266="answers")
        self.assertIn("--device-json", next(line for line in calls.splitlines() if "stub_server.py" in line))
        done, calls = self.commands(esp8266="answers", record=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("--device-json", next(line for line in calls.splitlines() if "stub_server.py" in line))

    def test_an_esp8266_device_whose_stub_stops_is_not_started(self):
        done, calls = self.commands(esp8266="dies")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("the device's eWeLink stub stopped as it started", done.stderr)
        self.assertNotIn("esp8266/device.py", calls)

    def test_an_esp8266_device_whose_stub_never_answers_is_not_started(self):
        done, calls = self.commands(esp8266="silent", stub_wait="3")   # not the 30 s a device has
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("did not answer on 198.18.61.1:80 in 3 s", done.stderr)
        self.assertNotIn("esp8266/device.py", calls)
        self.assertTrue(self.stub_stopped)
        # Asked for 3 s by the clock, not a number of times: each ask here
        # takes 0.3 s and the script sleeps 0.1 s between them, so 3 s holds
        # at most 9 asks, the last check's included, where 100 counted out
        # (and the check) are 101, however long the budget.
        asks = sum("create_connection" in line for line in calls.splitlines())
        self.assertLess(asks, 20)


if __name__ == "__main__":
    unittest.main()
