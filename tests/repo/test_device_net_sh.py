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

    def commands(self, address="198.18.61.130/24", then=None):
        with tempfile.TemporaryDirectory() as tmp:
            calls = Path(tmp, "calls")
            state = Path(tmp, "state")
            state.mkdir()
            record = '#!/bin/sh\necho "$(basename "$0") $*" >> %s\n' % calls
            fakes = {
                "ip": record + "case \"$*\" in\n"
                      "  '-4 -o address show dev eth0') echo '2: eth0    inet %s brd x scope global eth0';;\n"
                      "esac\n" % address,
                "iptables": record, "dnsmasq": record, "setpriv": record, "chown": record,
                # The stub makes its CA, which device-net.sh waits for.
                "python3": record + "touch %s/ca.crt %s/leaf.crt %s/leaf.key\n" % (state, state, state),
            }
            for name, text in fakes.items():
                Path(tmp, name).write_text(text, encoding="utf-8")
                Path(tmp, name).chmod(0o755)
            done = subprocess.run(["bash", str(DEVICE_NET)], capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}",
                                       "DEVICE_NET_RUN": str(Path(tmp, "run")), "DEVICE_STATE": str(state),
                                       "HOST_UID": "1000", "HOST_GID": "1000"})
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

    def test_a_network_not_a_24_is_refused(self):
        done, calls = self.commands("10.0.0.5/16")
        self.assertNotEqual(done.returncode, 0)
        self.assertNotIn("br0", calls)


if __name__ == "__main__":
    unittest.main()
