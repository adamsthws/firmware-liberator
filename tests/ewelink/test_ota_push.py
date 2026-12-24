"""The upgrade command sent again when a device has lost it."""

import functools
import hashlib
import http.client
import io
import socket
import struct
import threading
import time
import unittest
import urllib.request
from unittest import mock

from tools.ewelink import ota_push
from tools.ewelink.ota_push import Resending

BACK = {"action": "sysmsg", "params": {"online": True}}
AWAY = {"action": "sysmsg", "params": {"online": False}}


class ResendingTests(unittest.TestCase):
    def test_a_device_back_that_asks_for_nothing_has_lost_it(self):
        # Seen on the real cloud: offline as it fetched, a power cut, back online
        # and nothing more asked for, with a run waiting out its two minutes.
        watch = Resending(100.0)
        watch.heard(AWAY, 101.0)
        watch.heard(BACK, 130.0)
        self.assertFalse(watch.lost(125.0, 130.0 + ota_push.RESEND_SETTLE - 1))
        self.assertTrue(watch.lost(125.0, 130.0 + ota_push.RESEND_SETTLE))

    def test_a_device_back_and_fetching_is_left_alone(self):
        # It may say it is online with its download under way.
        watch = Resending(100.0)
        watch.heard(BACK, 101.0)
        self.assertFalse(watch.lost(102.0, 101.0 + ota_push.RESEND_SETTLE))
        self.assertFalse(watch.lost(102.0, 102.0 + ota_push.RESEND_QUIET - 1))

    def test_a_device_away_is_waited_for_however_long(self):
        watch = Resending(100.0)
        watch.heard(AWAY, 101.0)
        self.assertFalse(watch.lost(0.0, 1000.0))

    def test_a_device_that_fetched_part_is_not_sent_it_again_until_it_is_back(self):
        # Seen on the S61: cut off part way, the device said nothing of going
        # offline; sent again after 45 s quiet, it was still starting, a send wasted.
        watch = Resending(100.0)
        self.assertFalse(watch.lost(110.0, 110.0 + ota_push.RESEND_QUIET + 60))
        watch.heard(BACK, 200.0)
        self.assertTrue(watch.lost(110.0, 200.0 + ota_push.RESEND_SETTLE))

    def test_a_device_online_all_along_that_never_asks_has_lost_it(self):
        # A command gone down a connection eWeLink had not yet let go of.
        watch = Resending(100.0)
        self.assertFalse(watch.lost(0.0, 100.0 + ota_push.RESEND_QUIET - 1))
        self.assertTrue(watch.lost(0.0, 100.0 + ota_push.RESEND_QUIET))


class OfflineWaitTests(unittest.TestCase):
    def test_a_device_away_its_five_minutes_after_a_send_cut_off_is_waited_for(self):
        # Seen on the real cloud: offline about 300 s after a stopped send, then
        # back once it restarted by itself; waited for 180 s, the run gave up first.
        looks = iter([{"online": False}] * 30 + [{"online": True}])   # back after 310 s
        device = ota_push.until_online({"online": False}, lambda: next(looks), sleep=lambda _: None,
                                       say=lambda _: None)
        self.assertTrue(device["online"])


class LastAskedTests(unittest.TestCase):
    def test_a_request_counts_as_the_device_asking(self):
        server = ota_push.FirmwareServer(("127.0.0.1", 0), b"x" * 64, "127.0.0.1", say=lambda _: None, live=False)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.assertEqual(server.last_asked, 0.0)
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/user1.bin", timeout=5) as answer:
            answer.read()
        self.assertGreater(server.last_asked, 0.0)


class DroppedRequestTests(unittest.TestCase):
    def test_a_request_the_device_drops_is_one_line_not_a_traceback_on_the_screen(self):
        # Seen in the Beken fault suite: the device's Wi-Fi gone a moment as it
        # downloads, its connection reset part way through a request.
        said = []
        server = ota_push.FirmwareServer(("127.0.0.1", 0), b"x" * 64, "127.0.0.1", say=said.append, live=False)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        screen = io.StringIO()
        with mock.patch("sys.stderr", screen):
            client = socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5)
            client.sendall(b"GET /user1.bin HTTP/1.1\r\nRange: bytes=0-")
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))   # a reset, not a close
            client.close()
            for _ in range(50):
                if said:
                    break
                time.sleep(0.05)
        self.assertEqual(screen.getvalue(), "")
        self.assertEqual(len(said), 1)
        self.assertRegex(said[0], r"^  \[127\.0\.0\.1\] request dropped: ConnectionResetError")


class OwnUpdateServerTests(unittest.TestCase):
    """What a device's own update from a URL is served with
    (routes/esp8266/own_update.py): headers of its own, to that device alone,
    once, each request kept with how it went."""

    NAME = "autoflash/token/image.bin"
    MAC = "12:34:56:ab:cd:ef"
    IMAGE = bytes(range(256)) * 512   # over several pieces

    def serve(self, image=IMAGE, **options):
        self.said = []
        server = ota_push.FirmwareServer(("127.0.0.1", 0), image, "127.0.0.1", say=self.said.append, live=False,
                                         names=(self.NAME,), **options)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server

    def ask(self, server, path=f"/{NAME}", **headers):
        """The status, headers and body of an HTTP/1.0 request, as an
        ESP8266's update makes it, closed once read."""
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5) as client:
            lines = "".join(f"{name.replace('_', '-')}: {value}\r\n" for name, value in headers.items())
            client.sendall(f"GET {path} HTTP/1.0\r\n{lines}\r\n".encode())
            reply = http.client.HTTPResponse(client)
            reply.begin()
            return reply.status, reply.headers, reply.read()

    def over(self, server):
        for request in server.requests:
            self.assertTrue(request.ended.wait(5))
        return [(r.path, r.status, r.sent, r.size, r.closed) for r in server.requests]

    def test_its_headers_go_with_the_file_whose_path_holds_folders(self):
        status, headers, body = self.ask(self.serve(headers={"x-MD5": "0" * 32}))
        self.assertEqual((status, headers["x-MD5"], body), (200, "0" * 32, self.IMAGE))

    def test_served_once_a_second_request_is_not_found_and_each_is_kept(self):
        server = self.serve(once=True)
        self.assertEqual(self.ask(server)[2], self.IMAGE)
        self.assertEqual(self.ask(server)[0], 404)
        self.assertEqual(self.ask(server, f"/{self.NAME}.gz")[0], 404)
        size = len(self.IMAGE)
        self.assertEqual(self.over(server), [(f"/{self.NAME}", 200, size, size, True), (f"/{self.NAME}", 404, 0, 0, False),
                                             (f"/{self.NAME}.gz", 404, 0, 0, False)])
        self.assertEqual([r.whole for r in server.requests], [True, False, False])

    def test_what_has_gone_is_told_as_it_begins_and_after_each_piece(self):
        told = []
        server = self.serve(once=True, moved=lambda sent, size: told.append((sent, size)))
        self.ask(server)
        self.over(server)
        size = len(self.IMAGE)
        self.assertEqual(told, [(min(sent, size), size) for sent in range(0, size + ota_push.PIECE, ota_push.PIECE)])

    def test_a_request_not_found_does_not_use_up_the_one_serving(self):
        server = self.serve(once=True)
        self.assertEqual(self.ask(server, "/another")[0], 404)
        self.assertEqual(self.ask(server)[0], 200)

    def test_without_once_it_is_served_each_time_as_the_stock_updater_asks(self):
        server = self.serve()
        self.assertEqual([self.ask(server)[0] for _ in range(2)], [200, 200])

    def test_one_that_says_another_hardware_address_is_refused(self):
        server = self.serve(once=True, mac=self.MAC)
        self.assertEqual(self.ask(server, x_ESP8266_STA_MAC="12:34:56:00:00:01")[::2], (403, b""))
        # The device's own, however written, is still to be served.
        self.assertEqual(self.ask(server, x_ESP8266_STA_MAC=self.MAC.upper())[0], 200)
        self.assertEqual([status for _, status, *_ in self.over(server)], [403, 200])

    def test_one_that_says_no_hardware_address_is_told_by_its_address_alone(self):
        self.assertEqual(self.ask(self.serve(mac=self.MAC))[0], 200)

    def test_a_download_cut_part_way_is_kept_as_not_whole(self):
        server = self.serve(bytes(4 * 1024 * 1024), once=True)
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5) as client:
            client.sendall(f"GET /{self.NAME} HTTP/1.0\r\n\r\n".encode())
            client.recv(1024)
            client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        (_, status, sent, size, closed), = self.over(server)
        self.assertEqual((status, size, closed), (200, 4 * 1024 * 1024, False))
        self.assertLess(sent, size)
        self.assertFalse(server.requests[0].whole)

    def test_a_server_stopped_part_way_cuts_the_transfer_there(self):
        # Seen in the emulator: Ctrl-C part way through, the run ending over
        # some seconds more, and the image went whole and was installed.
        size = 4 * 1024 * 1024
        server = self.serve(bytes(size), once=True)
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5) as client:
            client.sendall(f"GET /{self.NAME} HTTP/1.0\r\n\r\n".encode())
            got = len(client.recv(1024))
            server.shutdown()
            while piece := client.recv(65536):
                got += len(piece)
        self.assertLess(got, size)
        self.assertFalse(self.over(server)[0][-1])
        self.assertFalse(server.requests[0].whole)

    def test_one_that_never_closes_is_waited_for_no_longer_than_the_stall(self):
        # Its power cut as the last of it arrived: sent whole, never closed.
        server = self.serve(b"x" * 64, once=True, stall=0.2)
        with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=5) as client:
            client.sendall(f"GET /{self.NAME} HTTP/1.0\r\n\r\n".encode())
            client.recv(1024)
            self.assertEqual(self.over(server), [(f"/{self.NAME}", 200, 64, 64, False)])


class FilePerNameTests(unittest.TestCase):
    """An ESP8266 device is offered a file for each app slot, each linked for
    its own, and fetches only the one for the slot it is not running from."""

    def serve(self, files):
        server = ota_push.FirmwareServer(("127.0.0.1", 0), files, "127.0.0.1", say=lambda _: None, live=False)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        return server

    def fetch(self, server, name):
        before = server.bytes_served
        with urllib.request.urlopen(f"http://127.0.0.1:{server.server_address[1]}/{name}", timeout=5) as answer:
            body = answer.read()
        # Counted once each piece is out, which can be just after it arrives here.
        for _ in range(100):
            if server.bytes_served == before + len(body):
                break
            time.sleep(0.01)
        return body

    def test_each_name_is_served_its_own_file(self):
        server = self.serve({"user1.bin": b"1" * 64, "user2.bin": b"2" * 80})
        self.assertEqual(self.fetch(server, "user2.bin"), b"2" * 80)
        self.assertEqual(self.fetch(server, "user1.bin"), b"1" * 64)

    def test_the_file_fetched_is_the_one_counted(self):
        server = self.serve({"user1.bin": b"1" * 64, "user2.bin": b"2" * 80})
        self.assertEqual(server.fetched(), (0, 80))
        self.fetch(server, "user2.bin")
        self.assertEqual(server.fetched(), (80, 80))
        self.assertTrue(ota_push.fetched_whole(server))

    def test_one_file_under_two_names_is_one_file(self):
        # An ESP32 device's file, the same under user1.bin and user2.bin: a
        # range asked by either name counts toward the same file.
        server = self.serve({"user1.bin": bytes(range(64)), "user2.bin": bytes(range(64))})
        self.fetch(server, "user1.bin")
        self.assertEqual(server.fetched(), (64, 64))
        self.assertEqual(ota_push.files_of(b"x", ("a.bin", "b.bin")), {"a.bin": b"x", "b.bin": b"x"})

    def test_the_command_names_each_file_with_its_own_digest(self):
        cloud = FakeCloud([])
        device = {"deviceid": "1000000000", "apikey": "a", "online": True, "params": {"fwVersion": "3.8.2"},
                  "extra": {"model": "M"}}
        files = {"user1.bin": b"1" * 64, "user2.bin": b"2" * 80}
        with mock.patch.object(ota_push, "get_devices", return_value=[device]), \
                mock.patch.object(ota_push, "select_device", return_value=device), \
                mock.patch.object(ota_push, "app_socket", return_value=cloud), \
                mock.patch.object(ota_push, "wait_for_turn", return_value=False):
            delivered = ota_push.deliver(
                account=ota_push.Account(lambda: ("eu", {"at": "t"})), device_id="1000000000", firmware=files,
                version="9", listen_ip="127.0.0.1", listen_port=0, device_ip="127.0.0.1", wait=0.3,
                say=lambda _line: None, live=False)
        entries = cloud.sent[0]["params"]["binList"]
        self.assertEqual([entry["name"] for entry in entries], ["user1.bin", "user2.bin"])
        self.assertEqual([entry["digest"] for entry in entries],
                         [hashlib.sha256(files[name]).hexdigest() for name in ("user1.bin", "user2.bin")])
        self.assertFalse(delivered.complete)
        # Of the file it fetches; none fetched, the largest it may.
        self.assertEqual((delivered.bytes_served, delivered.size), (0, 80))

    def deliver_served(self, files, **served):
        """deliver() as autoflash calls it, the command it sends and the
        files its server serves: none fetched."""
        cloud, servers, made = FakeCloud([]), [], ota_push.FirmwareServer
        device = {"deviceid": "1000000000", "apikey": "a", "online": True, "params": {"fwVersion": "3.8.2"},
                  "extra": {"model": "M"}}

        def server(*args, **kwargs):
            servers.append(made(*args, **kwargs))
            return servers[-1]

        with mock.patch.object(ota_push, "get_devices", return_value=[device]), \
                mock.patch.object(ota_push, "select_device", return_value=device), \
                mock.patch.object(ota_push, "app_socket", return_value=cloud), \
                mock.patch.object(ota_push, "wait_for_turn", return_value=False), \
                mock.patch.object(ota_push, "FirmwareServer", side_effect=server):
            ota_push.deliver(
                account=ota_push.Account(lambda: ("eu", {"at": "t"})), device_id="1000000000", firmware=files,
                version="9", listen_ip="127.0.0.1", listen_port=0, device_ip="127.0.0.1", wait=0.3,
                say=lambda _line: None, live=False, **served)
        return [entry["digest"] for entry in cloud.sent[0]["params"]["binList"]], servers[0].files

    def test_served_other_bytes_the_command_still_names_the_files_digests(self):
        # autoflash's --simulate-bad-image B2 on an ESP8266: the device is
        # told to expect the good files, and fetches others.
        files = {"user1.bin": b"1" * 64, "user2.bin": b"2" * 80}
        spoilt = {"user1.bin": b"1" * 63 + b"x", "user2.bin": b"2" * 79 + b"x"}
        good = [hashlib.sha256(files[name]).hexdigest() for name in ("user1.bin", "user2.bin")]
        self.assertEqual(self.deliver_served(files, served=spoilt), (good, spoilt))
        # Not given, what is served is what the digests are of.
        self.assertEqual(self.deliver_served(files), (good, files))

    def test_a_delivery_says_how_big_the_file_it_fetched_is(self):
        server = self.serve({"user1.bin": b"1" * 64, "user2.bin": b"2" * 80})
        self.fetch(server, "user1.bin")
        self.assertEqual(server.fetched(), (64, 64), "user1.bin's, not the largest")


class FakeCloud:
    """The app's connection: `script` the messages it brings, one to a look."""
    def __init__(self, script):
        self.script = list(script)
        self.sent = []

    def send_json(self, message):
        self.sent.append(message)

    def receive_json(self, timeout):
        if self.script:
            message = self.script.pop(0)
            if message is not None:
                return message
        raise socket.timeout

    def close(self):
        pass


class SendingAgainTests(unittest.TestCase):
    def send(self, script, firmware=b"x" * 64, abandoned=lambda: False, turn=lambda _why: False, **limits):
        cloud = self.cloud = FakeCloud(script)
        said, self.events = [], []
        device = {"deviceid": "1000000000", "apikey": "a", "online": True, "params": {"fwVersion": "1.2.0"},
                  "extra": {"model": "M"}}
        settings = {"RESEND_SETTLE": 0.0, "RESEND_QUIET": 3600.0, "RESEND_WAIT": 0.3} | limits
        with mock.patch.object(ota_push, "get_devices", return_value=[device]), \
                mock.patch.object(ota_push, "select_device", return_value=device), \
                mock.patch.object(ota_push, "app_socket", return_value=cloud) as self.app_socket, \
                mock.patch.object(ota_push, "wait_for_turn", side_effect=turn), \
                mock.patch.multiple(ota_push, **settings):
            delivered = ota_push.deliver(
                account=ota_push.Account(lambda: ("eu", {"at": "t"})), device_id="1000000000",
                firmware=firmware, version="9", listen_ip="127.0.0.1", listen_port=0, device_ip="127.0.0.1",
                wait=0.6, say=said.append, live=False,
                event=lambda name, **fields: self.events.append((name, fields)), abandoned=abandoned)
        return delivered, cloud, said

    def test_a_device_back_gets_the_command_again_up_to_the_limit(self):
        _, cloud, said = self.send([AWAY, BACK, None, AWAY, BACK, None, AWAY, BACK])
        self.assertEqual(len(cloud.sent), ota_push.COMMAND_SENDS)
        self.assertEqual({message["action"] for message in cloud.sent}, {"upgrade"})
        self.assertIn("upgrade command sent again (attempt 2 of 3).", " ".join(said))
        # As the fault suites follow it (autoflash output.EVENTS).
        self.assertEqual(self.events, [("phase", {"phase": "serving"}), ("resent", {"attempt": 2}),
                                       ("resent", {"attempt": 3})])

    def test_in_the_fault_suite_every_command_waits_for_the_runs_own_turn(self):
        # Seen on the real cloud: a run whose turn had ended sent its command
        # again once "the device" was back on eWeLink - the next turn's device,
        # every emulated device being the same eWeLink device - which left
        # eWeLink for five minutes to fetch an installer no one served it.
        turns = []

        def turn(why):
            turns.append((why, len(self.cloud.sent)))
            return True
        _, cloud, _ = self.send([AWAY, BACK, None, AWAY, BACK, None, AWAY, BACK], turn=turn)
        self.assertEqual(turns, [("send", 0), ("send", 1), ("send", 2)])
        self.assertEqual(len(cloud.sent), ota_push.COMMAND_SENDS)
        # A socket opened afresh after each wait, which may have been long.
        self.assertEqual(self.app_socket.call_count, ota_push.COMMAND_SENDS)

    def test_a_device_that_asked_while_its_run_waited_for_a_turn_is_not_sent_it_again(self):
        servers = []
        real = ota_push.FirmwareServer

        def server(*args, **kwargs):
            servers.append(real(*args, **kwargs))
            return servers[-1]

        def turn(_why):
            if servers:
                servers[0].last_asked = time.monotonic()   # it fetched meanwhile
            return True
        with mock.patch.object(ota_push, "FirmwareServer", side_effect=server):
            _, cloud, said = self.send([AWAY, BACK, None, AWAY, BACK], turn=turn)
        self.assertEqual(len(cloud.sent), 1)
        self.assertNotIn("sent again", " ".join(said))

    def test_serving_stops_once_the_tool_that_started_it_has_gone(self):
        # Seen in the fault suite: the tool killed as it started its server, the
        # server went on alone, holding its port, with no one to answer to.
        delivered, cloud, said = self.send([AWAY, BACK, None, AWAY, BACK], abandoned=lambda: True)
        self.assertIn("The tool that started this has gone: stopped serving.", " ".join(said))
        self.assertEqual(len(cloud.sent), 1)   # never sent again
        self.assertEqual(delivered.bytes_served, 0)

    def test_a_device_that_stays_away_is_sent_it_once(self):
        _, cloud, _ = self.send([AWAY])
        self.assertEqual(len(cloud.sent), 1)

    def test_a_send_again_refused_does_not_end_the_wait(self):
        delivered, cloud, _ = self.send([AWAY, BACK, None, {"sequence": "any", "error": 503}])
        self.assertGreaterEqual(len(cloud.sent), 2)
        self.assertIsNone(delivered.error)

    def test_the_first_send_refused_ends_it(self):
        with mock.patch.object(ota_push.time, "time", return_value=1.0):
            delivered, cloud, _ = self.send([{"sequence": "1000", "error": 504}])
        self.assertIn("rejected", delivered.error)
        self.assertEqual(len(cloud.sent), 1)


    def test_a_device_waited_for_online_is_checked_as_it_came_back(self):
        # Checked as eWeLink listed it offline - the version it said last -
        # then waited for: one back on another version was sent all the same.
        cloud = FakeCloud([])
        away = {"deviceid": "1000000000", "apikey": "a", "online": False, "params": {"fwVersion": "1.2.0"},
                "extra": {"model": "M"}}
        back = {**away, "online": True, "params": {"fwVersion": "1.3.0"}}

        def check(device, _model):
            if device["params"]["fwVersion"] != "1.2.0":
                raise ota_push.EwelinkError(f"Device reports {device['params']['fwVersion']}; refusing")
        with mock.patch.object(ota_push, "get_devices", return_value=[away]), \
                mock.patch.object(ota_push, "select_device", side_effect=[away, back]), \
                mock.patch.object(ota_push, "app_socket", return_value=cloud), \
                mock.patch.object(ota_push, "wait_for_turn", return_value=False), \
                mock.patch.object(ota_push, "until_online",
                                  functools.partial(ota_push.until_online, sleep=lambda _seconds: None)):
            delivered = ota_push.deliver(
                account=ota_push.Account(lambda: ("eu", {"at": "t"})), device_id="1000000000",
                firmware=b"x" * 64, version="9", listen_ip="127.0.0.1", listen_port=0, device_ip="127.0.0.1",
                wait=0.3, check_device=check, say=lambda _line: None, live=False)
        self.assertEqual(cloud.sent, [])
        self.assertFalse(delivered.sent)
        self.assertEqual(delivered.error, "Device reports 1.3.0; refusing")


if __name__ == "__main__":
    unittest.main()
