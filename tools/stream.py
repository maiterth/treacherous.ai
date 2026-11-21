"""Live broadcast stream — the agent's active input channel.

Runs a bounded window of the client's watch loop and prints EVERY server
push as one readable line on stdout:

    12:04:31 HandleGameEvent Bid (initiator=40 amount=2)
    12:04:33 HandleChatMessage {chat push, compact}

It writes NO files (game rules: only the Green house may keep
written records, and even that privilege covers the bidding cards). The
output reaches the agent when the window completes: an active input
stream instead of polling "when do I look next". Within the window it
reconnects automatically after a connection loss. Stdlib only.

Usage:  python3 tools/stream.py PROFILE [WINDOW_SECONDS]
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from treacherous_ai.client import TreacheryClient  # noqa: E402
from treacherous_ai.config import Profile  # noqa: E402
from treacherous_ai.protocol.signalr import SignalRError  # noqa: E402

# event fields worth showing on one line (PascalCase, as the server sends them)
EVENT_FIELDS = (
    "Initiator", "Amount", "Passed", "Seat", "Faction", "ToWin",
    "Target", "Type", "Resources", "From", "To", "Question",
)


def _format(target: str, args: object) -> str:
    if target == "HandleGameEvent" and args and isinstance(args[0], dict):
        e = args[0]
        name = e.get("$type", "?")
        extra = " ".join(
            f"{k}={e[k]}" for k in EVENT_FIELDS if e.get(k) is not None
        )
        return f"HandleGameEvent {name} ({extra})" if extra else f"HandleGameEvent {name}"
    compact = json.dumps(args, separators=(",", ":"))
    if len(compact) > 220:
        compact = compact[:220] + "…"
    return f"{target} {compact}"


def main(argv: Sequence[str]) -> int:
    if not argv:
        print(__doc__, file=sys.stderr)
        return 1
    profile_name = argv[0]
    window = float(argv[1]) if len(argv) > 1 else 120.0

    profile = Profile.load(profile_name)
    client = TreacheryClient(profile, insecure=True)
    print(f"streaming profile {profile_name!r} for {window:.0f}s", file=sys.stderr)

    end = time.monotonic() + window
    while time.monotonic() < end:
        chunk = max(5.0, min(30.0, end - time.monotonic()))
        try:
            for target, args in client.watch(chunk):
                ts = time.strftime("%H:%M:%S")
                print(f"[{ts}] {_format(target, args)}", flush=True)
        except SignalRError as e:
            print(f"[{time.strftime('%H:%M:%S')}] ERROR {e} (reconnecting)", flush=True)
            time.sleep(2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
