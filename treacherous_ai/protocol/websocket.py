"""Minimal RFC 6455 WebSocket client (stdlib-only).

Supports what treacherous.online needs:
  * ws:// and wss:// URLs,
  * masked client frames with 7/16/64-bit payloads,
  * fragmented messages (continuation frames),
  * ping/pong (auto-reply), close handshake,
  * timeouts on connect and on receive,
 * optional unverified TLS (`insecure`, for local dev certificates).
"""

from __future__ import annotations

import base64
import hashlib
import os
import socket
import ssl
import struct
from dataclasses import dataclass, field
from typing import Optional
from urllib.parse import urlparse

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONTINUATION = 0x0
OP_TEXT = 0x1
OP_BINARY = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA

MAX_MESSAGE = 64 * 1024 * 1024


class WebSocketError(Exception):
    """Any WebSocket protocol / transport error."""


class ConnectionClosed(WebSocketError):
    """The connection was closed (cleanly or not)."""

    def __init__(self, code: int = 1006, reason: str = ""):
        super().__init__(f"connection closed (code={code} reason={reason!r})")
        self.code = code
        self.reason = reason


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    data = bytearray()
    while len(data) < n:
        try:
            chunk = sock.recv(n - len(data))
        except socket.timeout as e:
            raise WebSocketError(f"timeout while reading ({e})") from e
        if not chunk:
            raise ConnectionClosed(1006, "connection reset while reading frame")
        data.extend(chunk)
    return bytes(data)


def read_frame(sock: socket.socket) -> tuple[bool, int, bool, bytes]:
    """Read one frame. Returns (fin, opcode, masked, payload)."""
    b0, b1 = _recv_exact(sock, 2)
    fin = (b0 & 0x80) != 0
    opcode = b0 & 0x0F
    masked = (b1 & 0x80) != 0
    length = b1 & 0x7F
    if length == 126:
        length = struct.unpack(">H", _recv_exact(sock, 2))[0]
    elif length == 127:
        length = struct.unpack(">Q", _recv_exact(sock, 8))[0]
    if length > MAX_MESSAGE:
        raise WebSocketError(f"frame too large: {length}")
    mask = _recv_exact(sock, 4) if masked else b""
    payload = _recv_exact(sock, length)
    if masked:
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
    return fin, opcode, masked, payload


@dataclass
class WebSocket:
    """A connectable WebSocket client endpoint (connect, send, recv, close)."""

    url: str
    connect_timeout: float = 10.0
    recv_timeout: float = 30.0
    insecure: bool = False
    sock: Optional[socket.socket] = field(default=None, repr=False)
    _closed: bool = field(default=False, repr=False)

    # ------------------------------------------------------------------ connect

    def connect(self, extra_headers: Optional[list[tuple[str, str]]] = None) -> None:
        parts = urlparse(self.url)
        if parts.scheme not in ("ws", "wss"):
            raise WebSocketError(f"unsupported URL scheme: {parts.scheme}")
        host = parts.hostname or "localhost"
        port = parts.port or (443 if parts.scheme == "wss" else 80)
        path = parts.path or "/"
        if parts.query:
            path += "?" + parts.query

        raw = socket.create_connection((host, port), timeout=self.connect_timeout)
        if parts.scheme == "wss":
            ctx = ssl.create_default_context()
            if self.insecure:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            self.sock = ctx.wrap_socket(raw, server_hostname=host)
        else:
            self.sock = raw
        self.sock.settimeout(self.recv_timeout)

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        lines = [
            f"GET {path} HTTP/1.1",
            f"Host: {host}:{port}",
            "Upgrade: websocket",
            "Connection: Upgrade",
            f"Sec-WebSocket-Key: {key}",
            "Sec-WebSocket-Version: 13",
        ]
        lines.extend(f"{k}: {v}" for k, v in (extra_headers or []))
        self.sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("ascii"))

        buf = b""
        while b"\r\n\r\n" not in buf:
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout as e:
                raise WebSocketError(f"timeout on WebSocket upgrade ({e})") from e
            if not chunk:
                raise ConnectionClosed(1006, "upgrade response aborted")
            buf += chunk
        head, _rest = buf.split(b"\r\n\r\n", 1)
        status_line = head.decode("iso-8859-1").split("\r\n")[0]
        if " 101 " not in status_line:
            raise WebSocketError(f"upgrade rejected: {status_line}")
        expected_accept = base64.b64encode(
            hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        headers = {
            h.split(":", 1)[0].strip().lower(): h.split(":", 1)[1].strip()
            for h in head.decode("iso-8859-1").split("\r\n")[1:]
            if ":" in h
        }
        if headers.get("sec-websocket-accept") != expected_accept:
            raise WebSocketError(f"bad Sec-WebSocket-Accept: {headers.get('sec-websocket-accept')}")

    @property
    def closed(self) -> bool:
        return self._closed

    # ------------------------------------------------------------------- frames

    def send_text(self, data: str) -> None:
        self._send(OP_TEXT, data.encode("utf-8"))

    def send_bytes(self, data: bytes) -> None:
        self._send(OP_BINARY, data)

    def _send(self, opcode: int, payload: bytes) -> None:
        if self._closed or self.sock is None:
            raise ConnectionClosed()
        self._send_raw(opcode, payload)

    def _send_raw(self, opcode: int, payload: bytes) -> None:
        """Send a frame even while closing (used by close() itself)."""
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < (1 << 16):
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        try:
            self.sock.sendall(header + mask + masked)
        except OSError as e:
            raise ConnectionClosed(1006, str(e)) from e

    def send_ping(self, payload: bytes = b"") -> None:
        self._send(OP_PING, payload)

    def send_pong(self, payload: bytes = b"") -> None:
        self._send(OP_PONG, payload)

    def close(self, code: int = 1000, reason: str = "") -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._send_raw(OP_CLOSE, struct.pack(">H", code) + reason.encode("utf-8"))
            if self.sock is not None:
                self.sock.settimeout(2.0)
                try:
                    while True:
                        _fin, opcode, _m, _p = read_frame(self.sock)
                        if opcode == OP_CLOSE:
                            break
                except (WebSocketError, TimeoutError, OSError):
                    pass
        except WebSocketError:
            pass
        finally:
            if self.sock is not None:
                try:
                    self.sock.close()
                except OSError:
                    pass
                self.sock = None

    def recv_message(self) -> tuple[int, bytes]:
        """Receive one (possibly fragmented) data message.

        Auto-answers pings; raises ConnectionClosed on close frames.
        Returns (opcode [TEXT|BINARY], payload).
        """
        if self.sock is None:
            raise ConnectionClosed()
        first_opcode: Optional[int] = None
        fragments: list[bytes] = []
        total = 0
        while True:
            fin, opcode, _masked, payload = read_frame(self.sock)
            if opcode == OP_PING:
                self.send_pong(payload)
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_CLOSE:
                code = struct.unpack(">H", payload[:2])[0] if len(payload) >= 2 else 1005
                reason = payload[2:].decode("utf-8", "replace")
                self._closed = True
                raise ConnectionClosed(code, reason)
            if opcode == OP_CONTINUATION:
                if first_opcode is None:
                    raise WebSocketError("continuation frame before data frame")
                total += len(payload)
                if total > MAX_MESSAGE:
                    raise WebSocketError("message too large")
                fragments.append(payload)
                if fin:
                    return first_opcode, b"".join(fragments)
            else:  # OP_TEXT or OP_BINARY
                first_opcode = opcode
                if len(payload) > MAX_MESSAGE:
                    raise WebSocketError("message too large")
                if fin:
                    return first_opcode, payload
                fragments = [payload]
                total = len(payload)
