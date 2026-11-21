"""Protocol-level regression tests for the SignalR connection layer.

Covers the pass-1 review fixes:
  * F4: close() must not block ~30 s on a half-dead server,
  * F5: a handshake response carrying an error must be surfaced,
  * F9: negotiate must follow a relative redirect and fail cleanly when the
        response lacks connectionId.

All tests run against in-process TCP servers on 127.0.0.1 (no network, no
dependencies beyond the stdlib), reusing the fake-server helpers from
tests/test_framing.py. Run with:  python3 -m unittest discover
"""

import json
import struct
import threading
import time
import unittest

from tests.test_framing import (
    accept_negotiate,
    listen,
    msg,
    server_accept_ws,
    sframe,
)
from treacherous_ai.protocol.signalr import SignalRError, SignalRConnection
from treacherous_ai.protocol.websocket import (
    OP_CLOSE,
    OP_TEXT,
    ConnectionClosed,
    WebSocketError,
    read_frame,
)


def _read_http_request(conn) -> None:
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += conn.recv(4096)


class TestCloseTimeout(unittest.TestCase):
    def test_close_prompt_when_server_never_answers_handshake(self):
        def hub(sock):
            """Accept the type-7 close handshake but never respond (half-dead)."""
            conn, _ = sock.accept()
            conn.settimeout(10)
            accept_negotiate(conn)
            conn.close()
            conn, _ = sock.accept()
            conn.settimeout(10)
            server_accept_ws(conn, "/gameHub?id=")
            read_frame(conn)  # {"protocol": "json", "version": 1}
            conn.sendall(sframe(OP_TEXT, msg({}).encode()))
            # never sends the {"type": 7} handshake response; it only answers
            # the eventual WS close frame
            try:
                while True:
                    _fin, op, _m, _p = read_frame(conn)
                    if op == OP_CLOSE:
                        conn.sendall(sframe(OP_CLOSE, struct.pack(">H", 1000)))
                        break
            except (WebSocketError, ConnectionClosed, OSError):
                pass
            finally:
                conn.close()

        srv, port = listen()
        t = threading.Thread(target=hub, args=(srv,), daemon=True)
        t.start()
        conn = SignalRConnection(f"http://127.0.0.1:{port}/gameHub")
        try:
            conn.connect()
            start = time.monotonic()
            conn.close()
            elapsed = time.monotonic() - start
        finally:
            t.join(timeout=5)
            srv.close()
        # Without the real socket bind this blocks ~30 s (the connect timeout).
        self.assertLess(elapsed, 5.0)


class TestHandshakeError(unittest.TestCase):
    def test_handshake_response_error_is_raised(self):
        def hub(sock):
            conn, _ = sock.accept()
            conn.settimeout(10)
            accept_negotiate(conn)
            conn.close()
            conn, _ = sock.accept()
            conn.settimeout(10)
            server_accept_ws(conn, "/gameHub?id=")
            read_frame(conn)  # {"protocol": "json", "version": 1}
            conn.sendall(sframe(OP_TEXT, msg({}).encode()))
            read_frame(conn)  # {"type": 6}
            conn.sendall(sframe(OP_TEXT, msg({"type": 7, "error": "boom"}).encode()))
            conn.close()

        srv, port = listen()
        t = threading.Thread(target=hub, args=(srv,), daemon=True)
        t.start()
        conn = SignalRConnection(f"http://127.0.0.1:{port}/gameHub")
        try:
            conn.connect()
            with self.assertRaises(SignalRError) as ctx:
                conn.invoke("Connect")
            self.assertIn("handshake error: boom", str(ctx.exception))
        finally:
            conn.close()  # releases the half-open transport
            t.join(timeout=5)
            srv.close()


class TestNegotiate(unittest.TestCase):
    def test_relative_redirect_followed(self):
        seen = []

        def hub(sock):
            # first negotiate: 307 with a RELATIVE Location (legal per RFC 7231)
            conn, _ = sock.accept()
            conn.settimeout(10)
            seen.append(("negotiate", 1))
            _read_http_request(conn)
            conn.sendall(
                b"HTTP/1.1 307 Temporary Redirect\r\n"
                b"Location: /gameHub/negotiate?negotiateVersion=1\r\n\r\n"
            )
            conn.close()
            # the followed-up negotiate: normal 200 payload
            conn, _ = sock.accept()
            conn.settimeout(10)
            seen.append(("negotiate", 2))
            accept_negotiate(conn)
            conn.close()
            # websocket upgrade + handshake + echo invocations
            conn, _ = sock.accept()
            conn.settimeout(10)
            server_accept_ws(conn, "/gameHub?id=", seen)
            buf = bytearray()

            def feed(chunk):
                buf.extend(chunk)
                while b"\x1e" in buf:
                    raw = bytes(buf[: buf.index(b"\x1e")])
                    del buf[: buf.index(b"\x1e") + 1]
                    yield json.loads(raw)

            def send(obj):
                conn.sendall(sframe(OP_TEXT, msg(obj).encode()))

            try:
                while True:
                    try:
                        _fin, op, _m, payload = read_frame(conn)
                    except (WebSocketError, ConnectionClosed):
                        break
                    if op == OP_CLOSE:
                        seen.append(("ws-close",))
                        break
                    for m in feed(payload):
                        if m == {"protocol": "json", "version": 1}:
                            send({})
                        elif m.get("type") == 1 and m.get("invocationId") is not None:
                            send({
                                "type": 3,
                                "invocationId": m["invocationId"],
                                "result": {"echo": m["target"]},
                            })
                        elif m.get("type") == 7:
                            send({"type": 7})
                            conn.sendall(sframe(OP_CLOSE, struct.pack(">H", 1000)))
                            break
            finally:
                conn.close()

        srv, port = listen()
        t = threading.Thread(target=hub, args=(srv,), daemon=True)
        t.start()
        conn = SignalRConnection(f"http://127.0.0.1:{port}/gameHub")
        try:
            conn.connect()
            result = conn.invoke("Connect")
        finally:
            conn.close()
            t.join(timeout=5)
            srv.close()
        self.assertEqual(result["echo"], "Connect")
        # the relative Location was followed: two negotiate requests in total
        self.assertEqual(
            [s for s in seen if s[0] == "negotiate"],
            [("negotiate", 1), ("negotiate", 2)],
        )

    def test_missing_connection_id_raises(self):
        def hub(sock):
            conn, _ = sock.accept()
            conn.settimeout(10)
            _read_http_request(conn)
            body = json.dumps({
                "negotiateVersion": 1,
                "connectionToken": "tok",
                "availableTransports": [
                    {"transport": "WebSockets", "transferFormats": ["Text", "Binary"]},
                ],
            }).encode()
            conn.sendall(
                b"HTTP/1.1 200 OK\r\n"
                b"Content-Type: application/json\r\n"
                + b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
            )
            conn.close()

        srv, port = listen()
        t = threading.Thread(target=hub, args=(srv,), daemon=True)
        t.start()
        conn = SignalRConnection(f"http://127.0.0.1:{port}/gameHub")
        try:
            with self.assertRaises(SignalRError) as ctx:
                conn.connect()
            self.assertIn("connectionId", str(ctx.exception))
        finally:
            conn.close()
            t.join(timeout=5)
            srv.close()


if __name__ == "__main__":
    unittest.main()
