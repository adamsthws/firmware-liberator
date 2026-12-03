"""The line the stub logs for each TLS handshake and the pattern that reads it
back: one contract, written by stub_server.py and read by the fault suites
(fault_verdicts.handshakes). Stdlib only, as the stub is."""

import re

# Each TLS handshake's time, accept to done, as the log says it: in the
# device's own seconds where the stub is given its clock (Stub.device_seconds,
# an emulated device's), else the wall's. A firmware's connect timer runs on
# the device's time: Sonoff's S61's allows its websocket 20 s, handshake
# included. A handshake that fails says how long it went on, then why
# (Handler.handle).
HANDSHAKE = "TLS handshake {seconds:.1f} s of the {clock}'s time"
HANDSHAKE_ENDED = "TLS handshake ended after {seconds:.1f} s of the {clock}'s time"
HANDSHAKE_LINE = re.compile(r"^\S+ (?P<peer>[\d.]+):\d+ TLS handshake (?P<ended>ended after )?"
                            r"(?P<seconds>[\d.]+) s of the (?P<clock>device|wall)'s time", re.M)
