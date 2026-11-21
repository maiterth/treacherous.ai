"""Unit tests for SignalRConnection.poll (long-lived watch/sync read loop).

All tests run against in-process TCP servers on 127.0.0.1 (no network, no
dependencies beyond the stdlib), reusing the fake-hub harness from
tests/test_framing.py. Run with:  python3 -m unittest discover
"""

import struct
import threading
import time
import unittest

from tests.test_framing import (
    accept_negotiate,
    listen,
    msg,
    _run_fake_hub,
    server_accept_ws,
    sframe,
)
from treacherous_ai.protocol.websocket import OP_CLOSE, OP_TEXT, read_frame
from treacherous_ai.protocol.signalr import SignalRError, SignalRConnection


class TestSignalRPoll(unittest.TestCase):
    def _connect(self, port, **kw):
        conn = SignalRConnection(f"http://127.0.0.1:{port}/gameHub", **kw)
        conn.connect()
        return conn

    def test_poll_returns_server_invocation(self):
        seen = []
        srv, port = listen()
        server_invoke = {
            "type": 1, "target": "HandleGameEvent", "arguments": [{"x": 1}],
            "invocationId": "9",
        }
        t = threading.Thread(
            target=_run_fake_hub, args=(srv, seen),
            kwargs={"server_invoke": server_invoke}, daemon=True)
        t.start()
        try:
            conn = self._connect(port)
            events = conn.poll(1.0)
        finally:
            conn.close()
            t.join(timeout=5)
            srv.close()
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["target"], "HandleGameEvent")
        self.assertEqual(events[0]["arguments"], [{"x": 1}])
        # the client acked the server->client invocation
        self.assertIn(("client-ack", "9"), seen)

    def test_poll_times_out_silently(self):
        seen = []
        srv, port = listen()
        t = threading.Thread(target=_run_fake_hub, args=(srv, seen), daemon=True)
        t.start()
        try:
            conn = self._connect(port)
            start = time.monotonic()
            events = conn.poll(0.5)
            elapsed = time.monotonic() - start
        finally:
            conn.close()
            t.join(timeout=5)
            srv.close()
        self.assertEqual(events, [])
        self.assertGreaterEqual(elapsed, 0.3)
        self.assertLessEqual(elapsed, 2.5)
        # poll sends no keep-alive of its own (the current server runtime
        # rejects client-initiated {"type":4} pings)
        self.assertNotIn(("client-ping",), seen)

    def test_poll_answers_ping(self):
        seen = []
        srv, port = listen()
        t = threading.Thread(
            target=_run_fake_hub, args=(srv, seen),
            kwargs={"send_ping": True}, daemon=True)
        t.start()
        try:
            conn = self._connect(port)
            events = conn.poll(1.0)
        finally:
            conn.close()
            t.join(timeout=5)
            srv.close()
        self.assertEqual(events, [])
        self.assertIn(("client-ping",), seen)  # answered the protocol ping

    def test_poll_raises_on_close(self):
        def close_hub(sock):
            conn, _ = sock.accept()
            conn.settimeout(10)
            accept_negotiate(conn)
            conn.close()
            conn, _ = sock.accept()
            conn.settimeout(10)
            try:
                server_accept_ws(conn, "/gameHub?id=")
                read_frame(conn)  # {"protocol": "json", "version": 1}
                conn.sendall(sframe(OP_TEXT, msg({}).encode()))
                read_frame(conn)  # {"type": 6}
                conn.sendall(sframe(OP_CLOSE, struct.pack(">H", 1000)))
            finally:
                conn.close()

        srv, port = listen()
        t = threading.Thread(target=close_hub, args=(srv,), daemon=True)
        t.start()
        conn = SignalRConnection(f"http://127.0.0.1:{port}/gameHub")
        try:
            conn.connect()
            with self.assertRaises(SignalRError):
                conn.poll(1.0)
        finally:
            conn.close()  # releases the half-open transport
            t.join(timeout=5)
            srv.close()

    def test_poll_not_connected(self):
        conn = SignalRConnection("http://127.0.0.1:1/gameHub")
        with self.assertRaises(SignalRError):
            conn.poll(0.1)


if __name__ == "__main__":
    unittest.main()
