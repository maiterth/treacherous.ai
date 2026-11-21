"""Unit tests for the ws framing and SignalR protocol layers.

All tests run against in-process TCP servers on 127.0.0.1 (no network, no
dependencies beyond the stdlib). Run with:  python3 -m unittest discover
"""

import base64
import contextlib
import hashlib
import json
import socket
import struct
import threading
import unittest

from treacherous_ai.protocol.websocket import (
    OP_CLOSE,
    OP_CONTINUATION,
    OP_PING,
    OP_PONG,
    OP_TEXT,
    ConnectionClosed,
    WebSocket,
    WebSocketError,
    read_frame,
)
from treacherous_ai.protocol.signalr import SignalRError, SignalRConnection

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


# --------------------------------------------------------------------- helpers


def listen():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(16)
    return s, s.getsockname()[1]


def accept_negotiate(conn):
    """Answer a /negotiate request like the real hub does."""
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += conn.recv(4096)
    text = buf.decode()
    assert "/gameHub/negotiate?negotiateVersion=1" in text, f"unexpected: {text!r}"
    body = json.dumps({
        "negotiateVersion": 1,
        "connectionId": "test-connection-id",
        "connectionToken": "test-token",
        "availableTransports": [
            {"transport": "WebSockets", "transferFormats": ["Text", "Binary"]},
        ],
    }).encode()
    conn.sendall(
        b"HTTP/1.1 200 OK\r\n"
        b"Content-Type: application/json\r\n"
        b"Cache-Control: no-cache\r\n"
        + b"Content-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body
    )


def server_accept_ws(conn, expected_path, seen=None):
    buf = b""
    while b"\r\n\r\n" not in buf:
        buf += conn.recv(4096)
    head, _ = buf.split(b"\r\n\r\n", 1)
    text = head.decode()
    first = text.split("\r\n")[0]
    assert expected_path in first, f"unexpected request: {first}"
    key = [l.split(": ", 1)[1].strip() for l in text.split("\r\n")
           if l.lower().startswith("sec-websocket-key")][0]
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    conn.sendall(
        (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
        ).encode()
    )
    if seen is not None:
        seen.append(("upgrade", first))
    return key


def sframe(opcode, payload=b"", fin=True):
    header = bytes([(0x80 if fin else 0) | opcode])
    n = len(payload)
    if n < 126:
        header += bytes([n])
    elif n < (1 << 16):
        header += bytes([126]) + struct.pack(">H", n)
    else:
        header += bytes([127]) + struct.pack(">Q", n)
    return header + payload


def msg(obj):
    return json.dumps(obj, separators=(",", ":")) + "\x1e"


class TestWebSocketFraming(unittest.TestCase):
    @contextlib.contextmanager
    def _with_server(self, server_fn):
        srv, port = listen()
        holder = {}

        def run():
            conn, _ = srv.accept()
            holder["conn"] = conn
            try:
                server_fn(conn)
            finally:
                conn.close()

        t = threading.Thread(target=run, daemon=True)
        t.start()
        try:
            yield f"ws://127.0.0.1:{port}/", holder, t
        finally:
            t.join(timeout=5)
            srv.close()

    def test_frame_sizes(self):
        for size in [0, 1, 125, 126, 65530, 70000]:
            payload = (b"abcdefghijk" * ((size // 11) + 1))[:size]

            def server(conn, payload=payload):
                server_accept_ws(conn, "GET /")
                fin, op, masked, data = read_frame(conn)
                assert fin and op == 0x2 and masked
                assert data == payload, f"size {size}: got {len(data)}"

            with self._with_server(server) as (url, holder, _t):
                ws = WebSocket(url)
                ws.connect()
                ws.send_bytes(payload)
                ws.close()

    def test_fragmentation(self):
        def server(conn):
            server_accept_ws(conn, "GET /")
            read_frame(conn)  # client hello
            conn.sendall(sframe(OP_TEXT, b"hello ", fin=False))
            conn.sendall(sframe(OP_CONTINUATION, b"world", fin=True))

        with self._with_server(server) as (url, _holder, _t):
            ws = WebSocket(url)
            ws.connect()
            ws.send_text("hi")
            op, data = ws.recv_message()
            self.assertEqual(op, OP_TEXT)
            self.assertEqual(data, b"hello world")
            ws.close()

    def test_auto_pong(self):
        seen = []

        def server(conn):
            server_accept_ws(conn, "GET /", seen)
            read_frame(conn)  # client hello
            conn.sendall(sframe(OP_PING, b"pingpayload"))
            _fin, op, _m, data = read_frame(conn)
            seen.append(("pong", op, data))
            conn.close()  # client's blocked recv will see the reset

        with self._with_server(server) as (url, _holder, _t):
            ws = WebSocket(url, recv_timeout=5.0)
            ws.connect()
            ws.send_text("hi")
            with self.assertRaises(ConnectionClosed):
                ws.recv_message()  # auto-pong, then connection reset
        self.assertIn(("pong", OP_PONG, b"pingpayload"), seen)

    def test_close_frame(self):
        def server(conn):
            server_accept_ws(conn, "GET /")
            read_frame(conn)  # client hello
            conn.sendall(sframe(OP_CLOSE, struct.pack(">H", 1001) + b"bye"))

        with self._with_server(server) as (url, _holder, _t):
            ws = WebSocket(url)
            ws.connect()
            ws.send_text("hi")
            with self.assertRaises(ConnectionClosed) as ctx:
                ws.recv_message()
            self.assertEqual(ctx.exception.code, 1001)
            self.assertEqual(ctx.exception.reason, "bye")


def _run_fake_hub(server_sock, seen, server_invoke=None, send_ping=False):
    """Scripted treachery.online-style hub. Records everything in `seen`.

    Accepts two connections: negotiate (HTTP), then the WebSocket upgrade.
    """
    conn, _ = server_sock.accept()
    conn.settimeout(10)
    accept_negotiate(conn)
    conn.close()

    conn, _ = server_sock.accept()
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
            if op == OP_PING:
                conn.sendall(sframe(OP_PONG, payload))
                continue
            if op == OP_CLOSE:
                seen.append(("ws-close",))
                break
            for m in feed(payload):
                if m == {"protocol": "json", "version": 1}:
                    seen.append(("protocol",))
                    send({})
                elif m.get("type") == 6:
                    seen.append(("handshake",))
                    if server_invoke:
                        send(server_invoke)
                    if send_ping:
                        send({"type": 4})
                elif m.get("type") == 1 and m.get("invocationId") is not None:
                    seen.append(("invoke", m["target"], tuple(m["arguments"])))
                    send({
                        "type": 3,
                        "invocationId": m["invocationId"],
                        "result": {"echo": m["target"], "args": m["arguments"]},
                    })
                elif m.get("type") == 4:
                    seen.append(("client-ping",))
                elif m.get("type") == 3:
                    seen.append(("client-ack", m.get("invocationId")))
                elif m.get("type") == 7:
                    seen.append(("handshake-response",))
                    send({"type": 7})
                    conn.sendall(sframe(OP_CLOSE, struct.pack(">H", 1000)))
                    break  # keep reading: expect the client's close frame
    finally:
        conn.close()


class TestSignalR(unittest.TestCase):
    def _connect(self, port, **kw):
        conn = SignalRConnection(f"http://127.0.0.1:{port}/gameHub", **kw)
        conn.connect()
        return conn

    def test_handshake_and_invoke(self):
        seen = []
        srv, port = listen()
        t = threading.Thread(target=_run_fake_hub, args=(srv, seen), daemon=True)
        t.start()
        try:
            conn = self._connect(port)
            result = conn.invoke("Connect")
            self.assertEqual(result["echo"], "Connect")
            result2 = conn.invoke("RequestLogin", 186, "test", "hash")
            self.assertEqual(result2["args"], [186, "test", "hash"])
            conn.close()
        finally:
            t.join(timeout=5)
            srv.close()
        kinds = [s[0] for s in seen]
        self.assertEqual(
            kinds,
            ["upgrade", "protocol", "handshake", "invoke", "invoke",
             "handshake-response", "ws-close"],
        )

    def test_server_invocation_ack(self):
        seen = []
        srv, port = listen()
        server_invoke = {
            "type": 1, "target": "HandleGameEvent", "arguments": [{"$type": "Bid"}, 3],
            "invocationId": "srv1",
        }
        t = threading.Thread(
            target=_run_fake_hub, args=(srv, seen),
            kwargs={"server_invoke": server_invoke, "send_ping": True}, daemon=True)
        t.start()
        handled = []
        try:
            conn = self._connect(port)
            conn.on("HandleGameEvent", lambda *a: handled.append(a))
            conn.invoke("Connect")
            events = conn.poll_events()
            self.assertEqual(events[0]["target"], "HandleGameEvent")
            self.assertEqual(handled, [({"$type": "Bid"}, 3)])
            conn.close()
        finally:
            t.join(timeout=5)
            srv.close()
        kinds = [s[0] for s in seen]
        self.assertIn("client-ping", kinds)          # answered the protocol ping
        self.assertIn(("client-ack", "srv1"), seen)  # acked the server invocation

    def test_server_protocol_error(self):
        """A hub answering the protocol message with an error must be surfaced."""

        def bad_hub(sock):
            conn, _ = sock.accept()
            conn.settimeout(10)
            accept_negotiate(conn)
            conn.close()
            conn, _ = sock.accept()
            conn.settimeout(10)
            server_accept_ws(conn, "/gameHub?id=")
            read_frame(conn)  # protocol message
            conn.sendall(sframe(OP_TEXT, msg({"error": "unsupported protocol"}).encode()))
            conn.close()

        srv, port = listen()
        t = threading.Thread(target=bad_hub, args=(srv,), daemon=True)
        t.start()
        conn = SignalRConnection(f"http://127.0.0.1:{port}/gameHub")
        try:
            with self.assertRaises(SignalRError):
                conn.connect()
        finally:
            conn.close()  # release the half-open transport
            t.join(timeout=5)
            srv.close()


if __name__ == "__main__":
    unittest.main()
