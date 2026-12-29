"""pin_trace.py: a device's output pins followed on its control port, the
device's time with each look."""

import io
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tools.beken.emulator import device_state, pin_trace


class Bekensim:
    """A control port that answers each look with the next of `looks`, a list
    for each start, and is gone after a start's last."""

    def __init__(self, port_file, starts):
        self.port_file, self.starts = port_file, starts
        self.asked = []
        self.listener = socket.create_server(("127.0.0.1", 0))
        port_file.write_text(f"{self.listener.getsockname()[1]}\n", encoding="utf-8")
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        for looks in self.starts:
            conn, _ = self.listener.accept()
            with conn, conn.makefile("rw", encoding="utf-8") as lines:
                for us, high in looks:
                    for answer in (f"instructions=5 us={us} resets=0", f"high={high:#x} enabled=0xffff"):
                        self.asked.append(lines.readline())
                        lines.write(f"ok {answer}\n")
                        lines.flush()
        self.listener.close()


class FollowTests(unittest.TestCase):
    def test_each_look_is_the_devices_time_and_its_pins_and_a_gone_device_said_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            port_file = Path(tmp, "control-port")
            device = Bekensim(port_file, [[(1_000, 0), (3_000, 1 << 26)], [(28_000, 1 << 24)]])
            said = []
            with mock.patch.object(pin_trace, "CONTROL_PORT_FILE", str(port_file)):
                pin_trace.follow(said.append, lambda: said[-1:] == [pin_trace.NONE] and len(said) > 4)
        self.assertEqual(said, ["1000 0", "3000 4000000", "-", "28000 1000000", "-"])
        self.assertEqual(device.asked, ["status\n", "outputs\n"] * 3)

    def test_the_port_is_read_where_the_device_names_it(self):
        self.assertEqual(Path(pin_trace.CONTROL_PORT_FILE).name, device_state.CONTROL_PORT)


class TraceTests(unittest.TestCase):
    def test_the_looks_come_from_the_devices_container_a_list_for_each_start(self):
        process = mock.Mock(stdout=io.StringIO("54000000 1000000\n54004000 1000000\n-\n28000 0\n30000 4000000\n"))
        with mock.patch.object(pin_trace.subprocess, "Popen", return_value=process) as popen:
            with pin_trace.Trace("autoflash-beken-emu-4") as trace:
                trace.join(30)
        self.assertEqual(popen.call_args.args[0], ["docker", "exec", "-i", "autoflash-beken-emu-4", "python3", "-I", "-u",
                                                   "/work/tools/beken/emulator/pin_trace.py"])
        self.assertTrue(pin_trace.__file__.endswith(pin_trace.IN_CONTAINER.removeprefix("/work")), "this file, run there")
        self.assertEqual(trace.since(0), [[(54.0, 1 << 24), (54.004, 1 << 24)], [(0.028, 0), (0.03, 1 << 26)]])
        self.assertEqual(trace.since(4), [[(0.03, 1 << 26)]])
        self.assertEqual(trace.mark(), 4)
        process.stdin.close.assert_called_once_with()   # which ends it there

    def test_a_start_not_seen_to_end_is_told_by_the_devices_time(self):
        self.assertEqual(pin_trace.starts([(9.0, 1), (0.03, 0), (0.04, 0)]), [[(9.0, 1)], [(0.03, 0), (0.04, 0)]])
        self.assertEqual(pin_trace.starts([None]), [])


if __name__ == "__main__":
    unittest.main()
