#!/usr/bin/env python3
"""
wire_capture_proxy.py — logging TCP proxy for pinning down the SignalR WebSocket
handshake used by the .NET 10 client.

Listens on 127.0.0.1:5999 (default), relays each connection to the target
(10.0.0.39:5000 by default), and logs:
  * the raw HTTP request sent by the client (request line + headers),
  * the raw HTTP response from the server (status line + headers),
  * every WebSocket frame after a 101 upgrade (both directions):
    direction, opcode, length, and the (truncated) payload.

Usage:
  python3 tools/wire_capture_proxy.py [--listen 127.0.0.1:5999] [--target 10.0.0.39:5000]

Then point the reference client at the proxy:
  dotnet run --project reference/dotnet_client -- http://127.0.0.1:5999/gameHub test <password>
"""

import argparse
import socket
import threading
import time

OPCODE_NAMES = {
    0x0: "CONT",
    0x1: "TEXT",
    0x2: "BINARY",
    0x8: "CLOSE",
    0x9: "PING",
    0xA: "PONG",
}

LOG_LOCK = threading.Lock()


def log(msg: str) -> None:
    with LOG_LOCK:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def receive_until(sock: socket, buf: bytearray) -> bool:
    """Receive until buf contains a full HTTP head (CRCRLF). True if found."""
    while buf.find(b"\r\n\r\n") == -1:
        chunk = sock.recv(65536)
        if not chunk:
            return False
        buf.extend(chunk)
    return True


def split_head(buf: bytearray) -> tuple[bytes, bytes]:
    idx = buf.find(b"\r\n\r\n")
    head = bytes(buf[:idx])
    rest = bytes(buf[idx + 4:])
    del buf[: idx + 4]
    return head, rest


def parse_ws_frame(buf: bytearray) -> tuple[int, bool, bytes, bytes] | None:
    """Parse one complete WebSocket frame off the front of buf.

    Returns (opcode, masked, payload, raw) where raw is the exact on-the-wire
    bytes to forward; None if not enough data is buffered yet.
    """
    if len(buf) < 2:
        return None
    b0, b1 = buf[0], buf[1]
    opcode = b0 & 0x0F
    masked = (b1 & 0x80) != 0
    length = b1 & 0x7F
    pos = 2
    if length == 126:
        if len(buf) < 4:
            return None
        length = int.from_bytes(buf[2:4], "big")
        pos = 4
    elif length == 127:
        if len(buf) < 10:
            return None
        length = int.from_bytes(buf[2:10], "big")
        pos = 10
    mask_key = b""
    if masked:
        if len(buf) < pos + 4:
            return None
        mask_key = bytes(buf[pos:pos + 4])
        pos += 4
    total = pos + length
    if len(buf) < total:
        return None
    masked_payload = bytes(buf[pos:total])
    payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(masked_payload)) if masked \
        else masked_payload
    raw = bytes(buf[:total])
    del buf[:total]
    return opcode, masked, payload, raw


def close_sockets(sockets) -> None:
    for s in sockets:
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            s.close()
        except OSError:
            pass


def one_way_ws(sock: socket, buf: bytearray, label: str, peer: socket) -> None:
    """Receive from sock, log every WS frame, forward the raw frame bytes to peer."""
    try:
        while True:
            if not buf:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf.extend(chunk)
            frame = parse_ws_frame(buf)
            if frame is None:
                continue
            opcode, masked, payload, raw = frame
            log(f"{label} WS {OPCODE_NAMES.get(opcode, hex(opcode))} "
                f"len={len(payload)} masked={masked} :: {payload[:300]!r}")
            peer.sendall(raw)
    except OSError as e:
        log(f"{label} ws relay error: {e}")
    finally:
        try:
            sock.shutdown(socket.SHUT_RD)
        except OSError:
            pass


def relay_ws(client: socket, server: socket, cbuf: bytearray, sbuf: bytearray) -> None:
    threads = [
        threading.Thread(target=one_way_ws, args=(client, cbuf, "C->S", server), daemon=True),
        threading.Thread(target=one_way_ws, args=(server, sbuf, "S->C", client), daemon=True),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


def handle(client: socket, target: tuple[str, int], tag: str) -> None:
    client.settimeout(30)
    log(f"== {tag}: connection from {client.getpeername()} -> {target}")
    try:
        server = socket.create_connection(target, timeout=10)
    except OSError as e:
        log(f"{tag}: cannot reach target: {e}")
        client.close()
        return
    client.settimeout(None)
    server.settimeout(None)

    # 1. Read the client's HTTP head and log it. (craw keeps everything received:
    # head plus any body/frame bytes that arrived in the same segment.)
    cbuf = bytearray()
    if not receive_until(client, cbuf):
        log(f"{tag}: client closed before full head")
        close_sockets((client, server))
        return
    craw = bytes(cbuf)
    chead, _ = split_head(cbuf)
    lines = chead.decode("utf-8", "replace").split("\r\n")
    log(f"{tag}: C->S REQUEST: {lines[0]}")
    for h in lines[1:]:
        log(f"{tag}: C->S header: {h}")
    server.sendall(craw)
    cbuf.clear()  # everything consumed and forwarded

    # 2. Read the server's response head and log it.
    sbuf = bytearray()
    if not receive_until(server, sbuf):
        log(f"{tag}: server closed before full head")
        close_sockets((client, server))
        return
    sraw = bytes(sbuf)
    shead, _ = split_head(sbuf)
    status = shead.decode("utf-8", "replace").split("\r\n")[0]
    log(f"{tag}: S->C RESPONSE: {status}")
    for h in shead.decode("utf-8", "replace").split("\r\n")[1:]:
        log(f"{tag}: S->C header: {h}")
    client.sendall(sraw)
    sbuf.clear()

    # 3. Relay the remainder.
    if " 101 " in status:
        log(f"{tag}: WS upgrade OK — relaying with frame logging")
        relay_ws(client, server, cbuf, sbuf)
    else:
        log(f"{tag}: non-WS response — relaying remainder raw")
        try:
            while True:
                chunk = server.recv(65536)
                if not chunk:
                    break
                client.sendall(chunk)
        except OSError:
            pass
    close_sockets((client, server))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--listen", default="127.0.0.1:5999")
    ap.add_argument("--target", default="10.0.0.39:5000")
    args = ap.parse_args()

    host, port = args.listen.rsplit(":", 1)
    thost, tport = args.target.rsplit(":", 1)

    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind((host, int(port)))
    listener.listen(8)
    log(f"proxy listening on {host}:{port} -> {thost}:{tport}")

    tag = 0
    while True:
        client, _ = listener.accept()
        tag += 1
        threading.Thread(target=handle, args=(client, (thost, int(tport)), f"conn{tag}"),
                         daemon=True).start()


if __name__ == "__main__":
    main()
