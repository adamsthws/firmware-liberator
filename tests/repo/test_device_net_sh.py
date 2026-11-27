"""device-net.sh, every emulated device's container made its home router:
its network, its DHCP and DNS, the device's own network's tunnel, and its
eWeLink, with stand-ins for the commands it runs as root."""

import os
import shutil
import subprocess
import tempfile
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
                 engine=None):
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
                # ESP8266's stub runs on (or stops, "dies"), and answers its port
                # (or not).
                "python3": record + "touch %s/ca.crt %s/leaf.crt %s/leaf.key\n" % (state, state, state)
                + 'case "$*" in\n'
                  '  *stub_server.py*) [ "$FAKE_STUB" = dies ] && exit 1; [ "$FAKE_STUB" = answers ] && exec sleep 1; exec sleep 15 ;;\n'
                  '  *create_connection*) [ "$FAKE_STUB" = answers ] || exit 1 ;;\n'
                  'esac\n',
            }
            for name, text in fakes.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
                Path(tmp, name).chmod(0o755)
            done = subprocess.run(["bash", str(DEVICE_NET)], capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}",
                                       "DEVICE_NET_RUN": str(Path(tmp, "run")), "DEVICE_STATE": str(state),
                                       "HOST_UID": "1000", "HOST_GID": "1000",
                                       **({"DEVICE_ENGINE": engine} if engine else {}),
                                       **({"DEVICE_WIFI_SECURITY": security} if security else {}),
                                       **({"DEVICE_FAMILY": "esp8266", "DEVICE_FLASH": "/state/flash.bin",
                                           "DEVICE_SSID": "home-wifi", "DEVICE_PASSWORD": "made-up-password",
                                           "DEVICE_CONTROL_PORT": "7000", "DEVICE_OTP_MAC": "12:34:56:e3:8e:04",
                                           "FAKE_STUB": esp8266}
                                          if esp8266 else {})})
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

    def test_a_beken_device_is_device_py_or_on_bekensim_its_supervisor(self):
        for engine, supervisor in ((None, "/device.py --state"), ("python", "/device.py --state"),
                                   ("bekensim", "/device_bekensim.py --state")):
            done, calls = self.commands(engine=engine)
            self.assertEqual(done.returncode, 0, done.stderr)
            runs = [line for line in calls.splitlines() if line.startswith("setpriv ") and "--state" in line]
            self.assertEqual(len(runs), 2, calls)   # the flash made, then the device run
            for line in runs:
                self.assertIn(supervisor, line, engine)
            self.assertIn("--prepare", runs[0])
            self.assertIn("--own-tap tap1", runs[1])

    def test_a_beken_devices_access_point_kind_reaches_bekensim_alone(self):
        # DEVICE_WIFI_SECURITY, the one path for both families (bekensim
        # --wifi-security): the Python engine's access point has no other kind.
        done, calls = self.commands(engine="bekensim", security="wpa3")
        self.assertEqual(done.returncode, 0, done.stderr)
        run = [line for line in calls.splitlines() if line.startswith("setpriv ") and "--state" in line][-1]
        self.assertIn("/device_bekensim.py --state", run)
        self.assertIn("--wifi-security wpa3", run)
        done, calls = self.commands(security="wpa3")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("DEVICE_WIFI_SECURITY is the bekensim engine's", done.stderr)
        self.assertNotIn("device.py --state", calls)

    def test_a_network_not_a_24_is_refused(self):
        done, calls = self.commands("10.0.0.5/16")
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("br0", calls)


    def test_an_esp8266_device_starts_once_its_stub_answers(self):
        done, calls = self.commands(esp8266="answers")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = calls.splitlines()
        stub = next(i for i, line in enumerate(lines) if "stub_server.py" in line)
        asked = next(i for i, line in enumerate(lines) if "create_connection" in line)
        device = next(i for i, line in enumerate(lines) if line.startswith("setpriv") and "bekensim" in line)
        self.assertLess(stub, asked)
        self.assertLess(asked, device)
        self.assertIn("--otp-mac 12:34:56:e3:8e:04", lines[device])
        self.assertNotIn("--wifi-security", lines[device])        # WPA2, bekensim's own default

    def test_an_esp8266_devices_access_point_advertises_the_kind_given(self):
        done, calls = self.commands(esp8266="answers", security="wpa3")
        self.assertEqual(done.returncode, 0, done.stderr)
        device = next(line for line in calls.splitlines() if line.startswith("setpriv") and "bekensim" in line)
        self.assertIn("--wifi-pass made-up-password --net-tap", device)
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
        self.assertNotIn("bekensim", calls)

    def test_an_esp8266_device_whose_stub_never_answers_is_not_started(self):
        done, calls = self.commands(esp8266="silent")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("did not answer on 198.18.61.1:80", done.stderr)
        self.assertNotIn("bekensim", calls)


if __name__ == "__main__":
    unittest.main()
