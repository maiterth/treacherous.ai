"""SignalR wire protocol client for the treachery.online hub (stdlib-only).

Protocol (captured from the .NET 10 client against the live server 2026-08-19,
see DESIGN.md):

  1. POST {hub}/negotiate?negotiateVersion=1  -> {"connectionId": ..., ...}
     (30x redirects are followed manually, max 3 hops; the finally used
     base URL is remembered for step 2)
  2. WebSocket upgrade: {hub_path}?id={connectionId} or
     ?connectionToken={token} — which one the server accepts depends on the
     runtime (.NET 10.0.11: ?id=, 10.0.14: ?connectionToken=). Try
     WS_URL_VARIANTS in order, a fresh negotiate per attempt; only an upgrade
     404 moves to the next variant.
  3. text frames carry 0x1E-terminated JSON messages, in order:
       C: {"protocol":"json","version":1}   S: {}
       C: {"type":6}                        (handshake request)
  4. invocations: {"type":1,"invocationId":"N","target":..,"arguments":[..]}
       -> completions: {"type":3,"invocationId":"N","result":..} (or "error")
  5. server->client calls are acked with {"type":3,"invocationId":..}
  6. keep-alive: answer server pings ({"type":4}); never initiate pings
     (rejected by the current server runtime); long-lived modes heartbeat
     (RequestHeartbeat) instead.
  7. before closing: C: {"type":7}, S: {"type":7}, WS close 1000.

Intended use is single-threaded (turn-based CLI or one watch loop).
"""

from __future__ import annotations

import json
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Optional
from urllib.parse import urlparse, urljoin

from .websocket import ConnectionClosed, WebSocket, WebSocketError

RECORD_SEPARATOR = b"\x1e"

MSG_INVOCATION = 1
MSG_STREAM_ITEM = 2
MSG_COMPLETION = 3
MSG_PING = 4
MSG_HANDSHAKE_REQUEST = 6
MSG_HANDSHAKE_RESPONSE = 7

# WebSocket upgrade URL variants, tried in order (fresh negotiate per attempt).
# "id" first: the .NET 10.0.11 server accepts it on the first attempt, and the
# 10.0.14 server 404s it and accepts "connectionToken" on the second.
WS_URL_VARIANTS = ("id", "connectionToken")


class SignalRError(Exception):
    """SignalR protocol / transport error."""


class ReadTimeout(TimeoutError):
    """The read would block past the deadline (not a connection error)."""


@dataclass
class SignalRConnection:
    """A connection to a SignalR hub (negotiate -> websocket -> hub calls)."""

    hub_url: str  # e.g. http://10.0.0.39:5000/gameHub
    connect_timeout: float = 10.0
    recv_timeout: float = 30.0
    insecure: bool = False   # accept untrusted TLS certs (local dev server)

    ws: Optional[WebSocket] = field(default=None, repr=False)
    _base_url: Optional[str] = field(default=None, repr=False)  # set by negotiate()
    connection_id: Optional[str] = None
    _invocation_counter: int = 0
    _pending: dict = field(default_factory=dict, repr=False)   # invocationId -> {"result":..,"error":..}
    _message_buffer: bytearray = field(default_factory=bytearray, repr=False)
    _handlers: dict = field(default_factory=dict, repr=False)
    events: list = field(default_factory=list, repr=False)     # server->client invocations
    _last_traffic: float = field(default_factory=time.monotonic, repr=False)
    _closed: bool = field(default=False, repr=False)

    # ----------------------------------------------------------------- connect

    def _base(self) -> str:
        parts = urlparse(self.hub_url)
        return f"{parts.scheme}://{parts.netloc}{parts.path}"

    def _negotiate_opener(self) -> Optional[urllib.request.OpenerDirector]:
        """Opener for negotiate requests (unverified TLS when `insecure`)."""
        if not self.insecure:
            return None
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))

    def negotiate(self) -> dict:
        """POST negotiate, following 30x redirects manually (max 3 hops).

        urllib does not follow a cross-port redirect of a POST itself, so the
        (dev-server) 307 to the https port is chased by hand. The base URL
        actually used is remembered on `self._base_url` so connect() builds
        the WebSocket URL for the redirected host:port and scheme.
        """
        opener = self._negotiate_opener()
        url = self._base() + "/negotiate?negotiateVersion=1"
        for _ in range(4):  # the request itself + up to 3 redirect hops
            req = urllib.request.Request(
                url,
                data=b"",
                method="POST",
                headers={
                    "X-Requested-With": "XMLHttpRequest",
                    "Accept": "*/*",
                    "User-Agent": "treacherous-ai/0.0.1",
                },
            )
            try:
                target = opener.open if opener is not None else urllib.request.urlopen
                with target(req, timeout=self.connect_timeout) as resp:
                    payload = resp.read()
            except urllib.error.HTTPError as e:
                location = e.headers.get("Location") if e.headers is not None else None
                # Release the response body: since Python 3.13 an unclosed
                # HTTPError wraps a tempfile and warns at GC time.
                e.close()
                if e.code in (301, 302, 303, 307, 308) and location:
                    # A relative Location is legal (RFC 7231); make it
                    # absolute against the URL that produced the redirect.
                    url = urljoin(url, location)
                    continue
                raise SignalRError(f"negotiate failed: HTTP {e.code} {e.reason}") from e
            except urllib.error.URLError as e:
                raise SignalRError(f"negotiate failed: {e.reason}") from e
            parts = urlparse(url)
            path = parts.path
            if path.endswith("/negotiate"):  # remember the hub base, not the negotiate URL
                path = path[: -len("/negotiate")]
            self._base_url = f"{parts.scheme}://{parts.netloc}{path}"
            return json.loads(payload.decode("utf-8"))
        raise SignalRError(f"negotiate failed: too many redirects (last: {url})")

    def connect(self) -> None:
        last_error: Optional[SignalRError] = None
        for variant in WS_URL_VARIANTS:
            # Fresh negotiate per attempt: the token is tied to the
            # negotiated connection.
            neg = self.negotiate()
            connection_id = neg.get("connectionId")
            if connection_id is None:
                raise SignalRError("negotiate response lacks 'connectionId'")
            self.connection_id = connection_id
            value = connection_id if variant == "id" else neg.get("connectionToken")
            if value is None:
                last_error = SignalRError(f"negotiate response lacks {variant!r}")
                continue

            parts = urlparse(self._base_url)
            ws_scheme = "wss" if parts.scheme == "https" else "ws"
            path = parts.path.rstrip("/")
            ws = WebSocket(
                f"{ws_scheme}://{parts.netloc}{path}?{variant}={value}",
                connect_timeout=self.connect_timeout,
                recv_timeout=self.recv_timeout,
                insecure=self.insecure,
            )
            try:
                ws.connect(extra_headers=[("X-Requested-With", "XMLHttpRequest")])
            except WebSocketError as e:
                if ws.sock is not None:
                    try:
                        ws.sock.close()
                    except OSError:
                        pass
                    ws.sock = None
                if "404" in str(e):
                    # Upgrade rejected as "no such connection" -> next variant.
                    last_error = SignalRError(f"websocket upgrade failed: {e}")
                    continue
                raise SignalRError(f"websocket upgrade failed: {e}") from e
            self.ws = ws
            break
        else:
            raise last_error or SignalRError("websocket upgrade failed: no usable URL variant")

        self.send_message({"protocol": "json", "version": 1})
        # The server answers the protocol selection with "{}" (option object).
        answer = self._read_message()
        if isinstance(answer, dict) and answer.get("error"):
            raise SignalRError(f"protocol negotiation error: {answer['error']}")
        self.send_message({"type": MSG_HANDSHAKE_REQUEST})

    @property
    def closed(self) -> bool:
        return self._closed

    # ------------------------------------------------------------------ sending

    def send_message(self, msg: dict) -> None:
        self.ws.send_text(json.dumps(msg, separators=(",", ":")) + "\x1e")
        self._last_traffic = time.monotonic()

    def _next_invocation_id(self) -> str:
        self._invocation_counter += 1
        return str(self._invocation_counter)

    # ------------------------------------------------------------------ reading

    def _read_message(self) -> dict:
        """Read (and buffer) one 0x1E-terminated JSON message from the stream."""
        while True:
            idx = self._message_buffer.find(RECORD_SEPARATOR)
            if idx != -1:
                raw = bytes(self._message_buffer[:idx])
                del self._message_buffer[: idx + 1]
                self._last_traffic = time.monotonic()
                return json.loads(raw.decode("utf-8"))
            if self.ws is None or self.ws.closed:
                raise ConnectionClosed(1006, "connection closed")
            try:
                _op, payload = self.ws.recv_message()
            except WebSocketError as e:
                # our WebSocket client raises WebSocketError("timeout while reading ...")
                if "timeout" in str(e).lower():
                    raise ReadTimeout() from e
                raise
            self._message_buffer.extend(payload)

    def dispatch_message(self, msg: dict) -> None:
        """Handle one message: completions, pings, server invocations, handshake."""
        mtype = msg.get("type")
        if mtype == MSG_COMPLETION:
            inv_id = msg.get("invocationId")
            if inv_id in self._pending:
                self._pending[inv_id] = {"result": msg.get("result"), "error": msg.get("error")}
        elif mtype == MSG_PING:
            self.send_message({"type": MSG_PING})
        elif mtype == MSG_INVOCATION:
            target = msg.get("target")
            args = msg.get("arguments", [])
            self.events.append({"target": target, "arguments": args, "time": time.time()})
            handler = self._handlers.get(target)
            if handler is not None:
                try:
                    handler(*args)
                except Exception:  # keep the connection alive on handler errors
                    pass
            if msg.get("invocationId") is not None:
                self.send_message({"type": MSG_COMPLETION, "invocationId": msg["invocationId"]})
        elif mtype == MSG_HANDSHAKE_RESPONSE:
            if msg.get("error"):
                raise SignalRError(f"handshake error: {msg['error']}")

    # --------------------------------------------------------------- invocations

    def invoke(self, target: str, *args: Any, timeout: float = 15.0) -> Any:
        """Call a hub method and return its result (raises SignalRError on error)."""
        if self.ws is None or self._closed:
            raise SignalRError("not connected")
        inv_id = self._next_invocation_id()
        self._pending[inv_id] = None
        self.send_message(
            {"type": MSG_INVOCATION, "invocationId": inv_id, "target": target, "arguments": list(args)}
        )
        deadline = time.monotonic() + timeout
        # Setting ws.recv_timeout alone does not bound the real socket recv
        # (only connect() applies it), so bind the socket timeout per
        # iteration (the poll() pattern) and restore it on the way out.
        sock = self.ws.sock
        old_timeout = sock.gettimeout() if sock is not None else None
        try:
            while True:
                entry = self._pending.get(inv_id)
                if entry is not None:
                    del self._pending[inv_id]
                    if entry.get("error") is not None:
                        raise SignalRError(f"{target} failed: {entry['error']}")
                    return entry["result"]
                if time.monotonic() > deadline:
                    raise SignalRError(f"timeout waiting for {target} to complete")
                # read one message; bound the underlying recv so we re-check the deadline.
                if self.ws is not None:
                    self.ws.recv_timeout = max(0.2, min(1.0, deadline - time.monotonic()))
                if sock is not None:
                    sock.settimeout(self.ws.recv_timeout)
                try:
                    self.dispatch_message(self._read_message())
                except ReadTimeout:
                    continue
                except ConnectionClosed as e:
                    raise SignalRError(f"connection lost while waiting for {target}: {e}") from e
        finally:
            if sock is not None and old_timeout is not None:
                sock.settimeout(old_timeout)

    # ------------------------------------------------------------------- events

    def on(self, target: str, handler: Callable) -> None:
        """Register a handler for hub->client calls with the given target."""
        self._handlers[target] = handler

    def poll_events(self) -> list:
        """Drain and return server->client invocations received so far."""
        out, self.events = self.events, []
        return out

    def poll(self, timeout: float) -> list:
        """Block up to `timeout` seconds, dispatching every message received.

        Returns the server->client invocations seen during the window, in
        order (each is a dict {"target", "arguments", "time"}). Registered
        handlers run as messages are dispatched; server invocations are
        acked; server pings are answered. Sends no keep-alive of its own:
        the server keep-alives the connection itself; long-lived client
        modes use RequestHeartbeat (a client-initiated {"type":4} ping is
        rejected by the current server runtime — see DESIGN.md).

        Raises SignalRError if the connection is not open or is lost.
        Intended for long-lived modes (watch/sync); one-shot calls use invoke().
        """
        if self.ws is None or self._closed:
            raise SignalRError("not connected")
        deadline = time.monotonic() + timeout
        collected = []
        # WebSocket only applies its timeout in connect(); setting the
        # recv_timeout attribute alone does not bound the socket recv, so bind
        # the real socket timeout here and restore it on the way out.
        sock = self.ws.sock
        old_timeout = sock.gettimeout() if sock is not None else None
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self.ws.recv_timeout = max(0.2, min(remaining, 1.0))
                if sock is not None:
                    sock.settimeout(self.ws.recv_timeout)
                try:
                    msg = self._read_message()
                except ReadTimeout:
                    continue
                except ConnectionClosed as e:
                    raise SignalRError(f"connection lost during poll: {e}") from e
                self.dispatch_message(msg)
                collected.extend(self.poll_events())
        finally:
            if sock is not None and old_timeout is not None:
                sock.settimeout(old_timeout)
        return collected

    # -------------------------------------------------------------------- close

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.ws is not None and not self.ws.closed:
                self.send_message({"type": MSG_HANDSHAKE_RESPONSE})
                # Wait briefly for the server's handshake response, then close.
                # WebSocket only applies recv_timeout in connect(), so bind the
                # real socket timeout here (without it a half-dead server would
                # hold this on the 30 s connect timeout) and restore it.
                sock = self.ws.sock
                old_timeout = sock.gettimeout() if sock is not None else None
                if sock is not None:
                    sock.settimeout(2.0)
                try:
                    while True:
                        msg = self._read_message()
                        if msg.get("type") == MSG_HANDSHAKE_RESPONSE:
                            break
                except (ReadTimeout, ConnectionClosed, WebSocketError, OSError):
                    pass
                finally:
                    if sock is not None and old_timeout is not None:
                        sock.settimeout(old_timeout)
                self.ws.close(1000)
        except (SignalRError, WebSocketError, OSError):
            pass
        finally:
            # The server may have closed first (ws.closed is then True and
            # ws.close() above was skipped) — release the socket either way.
            if self.ws is not None and self.ws.sock is not None:
                try:
                    self.ws.sock.close()
                except OSError:
                    pass
                self.ws.sock = None
            self.ws = None
