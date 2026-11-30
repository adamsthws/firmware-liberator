"""What Sonoff's S61 firmware is helped online with, on either Beken emulator
engine: the home Wi-Fi it is given, when its cloud is started, the trust
anchor it holds and the stub's own CA, the dispatch address it dials, and the
stub's compact JSON. Standard library only (and openssl's command, for the
CA), so the bekensim engine's supervisor, its hooks (stock_hooks.py) and the
device's stub (cloud_stub.py) need none of the Python emulator's Unicorn;
cloud_online.py, the Python engine's hooks, takes them from here.
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))   # the Beken tools
sys.path.insert(0, str(HERE))   # home_wifi, beside it
import home_wifi  # noqa: E402
import stock_points  # noqa: E402

ROOT = Path(os.environ.get("BK_EMU_ROOT", "/opt/beken-emulator"))
DUMP = os.environ.get("AUTOFLASH_BEKEN_EMU_DUMP", str(ROOT/"firmwares/Sonoff_S61s_EUPlug_WBBK_01P_V1.3.bin"))
# The pairing-success trigger, this many seconds into the app's run.
FORCE_AT = float(os.environ.get("FORCE_AT", "34"))
HB = int(os.environ.get("HB", "10"))
SSID = os.environ.get("SSID", home_wifi.SSID).encode(); PW = os.environ.get("PASS", home_wifi.PASSWORD).encode()
COOLKIT_CN = b"CoolKit Root CA ECC"   # the baked-in trust anchor's subject CN, inside its DER
# The longest PEM the firmware parses as a certificate (it passes the length
# with its NUL), and the most of one read to tell CoolKit's anchor; the fork's
# hooks.h names the second HOOKS_READ_AT_MOST, as its der-contains reads.
LONGEST_PEM = 8192
PEM_READ_AT_MOST = 4096

# The dispatch server the firmware dials by default (Points.dispatch_url): a placeholder
# public IP, so it routes off the device's subnet to the gateway (not loopback,
# which the device's own stack would keep). We leave the context untouched and
# redirect this target to the stub below, so nothing reaches the real address.
DISPATCH_IP, DISPATCH_PORT = "8.8.8.8", 80
WS_PORT = 443   # device-facing port dispatch hands back for the IoT WebSocket
_PEM_B, _PEM_E = b"-----BEGIN CERTIFICATE-----", b"-----END CERTIFICATE-----"


class _Compact:   # the S61's embedded JSON parser rejects whitespace between tokens
    @staticmethod
    def dumps(obj, *a, **k): return json.dumps(obj, separators=(",", ":"))
    loads = staticmethod(json.loads)


def compact_json(stub_server) -> None:
    """The stub's JSON (tools/ewelink/stub_cloud/stub_server.py) as the S61
    parses it: no whitespace between tokens."""
    stub_server.json = _Compact()


# --- our own CA + the stub's leaf: the trust-anchor swap material (EC P-256) ---
# Regenerated each run into a temp dir: the swap is applied at runtime, so the CA
# need not persist (unlike the S60, whose firmware is patched once to trust it).
def make_certs(d, ip):
    ca_key, ca_crt = d/"ca.key", d/"ca.crt"
    lf_key, lf_crt, lf_csr = d/"leaf.key", d/"leaf.crt", d/"leaf.csr"
    ext = d/"leaf.ext"; ext.write_text(
        "subjectAltName=DNS:%s,IP:%s\nextendedKeyUsage=serverAuth\n"
        "basicConstraints=critical,CA:FALSE\n" % (ip, ip), encoding="utf-8")
    run = lambda *a: subprocess.run(a, check=True, capture_output=True)
    run("openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(ca_key))
    run("openssl", "req", "-x509", "-new", "-key", str(ca_key), "-sha256", "-days", "36500",
        "-subj", "/O=Autoflash stub/CN=Autoflash stub root CA",
        "-addext", "basicConstraints=critical,CA:TRUE",
        "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-out", str(ca_crt))
    run("openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(lf_key))
    run("openssl", "req", "-new", "-key", str(lf_key), "-subj", "/CN=%s" % ip, "-out", str(lf_csr))
    run("openssl", "x509", "-req", "-in", str(lf_csr), "-CA", str(ca_crt), "-CAkey", str(ca_key),
        "-CAcreateserial", "-days", "36500", "-sha256", "-extfile", str(ext), "-out", str(lf_crt))
    return ca_crt.read_bytes(), str(lf_crt), str(lf_key)


def is_coolkit(buf):
    """Whether the PEM certificate in `buf` is CoolKit's trust anchor."""
    i = buf.find(_PEM_B); j = buf.find(_PEM_E, i)
    if i < 0 or j < 0:
        return False
    try:
        der = base64.b64decode(buf[i+len(_PEM_B):j].replace(b"\r", b"").replace(b"\n", b""))
    except Exception:
        return False
    return COOLKIT_CN in der


def dialling_here(points):
    """`points`, if the firmware's dispatch URL is the address the relay redirects."""
    dialled = urlsplit(points.dispatch_url)
    if (dialled.hostname, dialled.port) != (DISPATCH_IP, DISPATCH_PORT):
        raise stock_points.PointError("dispatch_url", "the firmware dials %s, and the relay here redirects %s:%d"
                                      % (points.dispatch_url, DISPATCH_IP, DISPATCH_PORT))
    return points
