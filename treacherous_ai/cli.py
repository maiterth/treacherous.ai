"""Turn-based command-line interface for treacherous.ai.

Usage:  python3 -m treacherous_ai [GLOBAL FLAGS] COMMAND [ARGS ...]

Global flags (before the subcommand): --profile NAME (env
TREACHEROUS_PROFILE, default "default"), --json, --insecure (TLS for the
local dev cert; also env TREACHEROUS_INSECURE=1).

Exit codes: 0 ok; 1 usage/config/client error; 2 server rejected the `do`
event (REJECTED line on stderr); 3 connection/protocol error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Sequence

from . import config
from .client import GameCallError, TreacheryClient
from .config import ConfigError, Profile
from .protocol.signalr import SignalRError
from .protocol.websocket import WebSocketError


class _UsageError(Exception):
    """Argparse usage error (mapped to exit 1 by main)."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # noqa: A003 - argparse API
        self.print_usage(sys.stderr)
        raise _UsageError(message)


def build_parser() -> _Parser:
    parser = _Parser(
        prog="treacherous_ai",
        description="AI-operable turn-based client for treachery.online",
    )
    parser.add_argument(
        "--profile",
        default=None,
        help="profile name (default: $TREACHEROUS_PROFILE or 'default')",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print raw JSON instead of the human rendering where useful",
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="accept an untrusted TLS certificate (local dev server)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("set-url", help="set the server URL for this profile")
    p.add_argument("url")

    p = sub.add_parser("register", help="create an account (one-shot password)")
    p.add_argument("--user", required=True)
    p.add_argument("--password", required=True)
    p.add_argument("--email", required=True)
    p.add_argument("--player-name", default=None)

    p = sub.add_parser("login", help="log in (one-shot --user/--password supported)")
    p.add_argument("--user", default=None)
    p.add_argument("--password", default=None)

    sub.add_parser("verify", help="verify the stored token (GetLoginInfo)")

    p = sub.add_parser("games", help="list games / server status")
    p.add_argument("--scope", choices=("none", "active", "all"), default="all")

    p = sub.add_parser("join", help="join a game (GAME_ID defaults to profile.gameId)")
    p.add_argument("game_id", nargs="?", default=None)
    p.add_argument("--seat", type=int, default=-1)

    p = sub.add_parser("create", help="create a game")
    p.add_argument("name")

    p = sub.add_parser("observe", help="observe a game")
    p.add_argument("game_id", nargs="?", default=None)

    p = sub.add_parser("reconnect", help="reconnect to the game as a player")
    p.add_argument("game_id", nargs="?", default=None)

    sub.add_parser("leave", help="leave the current game")
    sub.add_parser("close", help="close the current game (host-only)")

    p = sub.add_parser("state", help="public summary of the current game")
    p.add_argument(
        "--raw-out",
        default=None,
        help="write the parsed raw state JSON to FILE (must be outside players/)",
    )
    p.add_argument(
        "--dump",
        default=None,
        metavar="DIR",
        help="write state.json / participation.json / gameinfo.json into DIR "
        "(input for stateview; must be outside players/)",
    )

    p = sub.add_parser("events", help="the game's event history")
    p.add_argument("--last", type=int, default=None)
    p.add_argument("--from", dest="from_nr", type=int, default=0)
    p.add_argument("--full", action="store_true")

    sub.add_parser("diff", help="events since the last state/events/diff")

    p = sub.add_parser("chat", help="send an in-game chat message")
    p.add_argument("text")

    p = sub.add_parser("gchat", help="send a global chat message")
    p.add_argument("text")

    p = sub.add_parser("do", help="send a game event: do TARGET EVENT_JSON")
    p.add_argument("target")
    p.add_argument("event_json")

    p = sub.add_parser("watch", help="stream events live for N seconds")
    p.add_argument("--duration", type=float, default=60.0)

    p = sub.add_parser("sync", help="short keep-alive window that buffers chat")
    p.add_argument("--duration", type=float, default=10.0)
    return parser


# ------------------------------------------------------------------ rendering


def _render_event_line(e: dict, full: bool) -> str:
    if e["redacted"]:
        return f"{e['nr']}. {e['type']} (redacted)"
    line = f"{e['nr']}. {e['type']}"
    if e.get("time") is not None:
        line += f" {e['time']}"
    if full and e.get("payload") is not None:
        line += " " + json.dumps(e["payload"], separators=(",", ":"))
    return line


def _print_events(rendered: list[dict], full: bool, profile: Profile) -> None:
    for e in rendered:
        print(_render_event_line(e, full))
    for entry in profile.read_chat():
        message = entry.get("message") or {}
        print(f"  chat[{entry.get('kind')}] {message.get('body', '')}")


def _write_raw_out(path: str, raw: dict) -> None:
    """Write the raw state JSON to FILE — never under players/ (privacy)."""
    target = Path(path).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    # Resolve BOTH sides: a symlinked repo path must not fail the check open
    # (raw state is every player's hidden info).
    players = config.PLAYERS_DIR.resolve()
    resolved = target.resolve()
    if resolved == players or players in resolved.parents:
        raise ConfigError(f"refusing to write raw state under players/: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")


def _write_dump(
    dir_path: str, raw: dict, participation: dict, gameinfo: dict
) -> list[Path]:
    """Write the stateview input files into DIR — never under players/
    (state.json is every player's hidden info, same as --raw-out)."""
    target = Path(dir_path).expanduser()
    if not target.is_absolute():
        target = Path.cwd() / target
    players = config.PLAYERS_DIR.resolve()
    resolved = target.resolve()
    if resolved == players or players in resolved.parents:
        raise ConfigError(f"refusing to write state dump under players/: {target}")
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for name, payload in (
        ("state.json", raw),
        ("participation.json", participation),
        ("gameinfo.json", gameinfo),
    ):
        path = target / name
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written


# --------------------------------------------------------------------- main


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except _UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    insecure = args.insecure or os.environ.get("TREACHEROUS_INSECURE") == "1"
    try:
        profile = Profile.load(args.profile)
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    client = TreacheryClient(profile, insecure=insecure)

    try:
        return _dispatch(args, client, profile)
    except _UsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except ConfigError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    except GameCallError as e:
        # Server rejections from `do` are handled (and mapped to exit 2)
        # inside the do branch; anything else is a client/config error.
        print(f"error: {e}", file=sys.stderr)
        return 1
    except SignalRError as e:
        print(f"connection error: {e}", file=sys.stderr)
        return 3
    except WebSocketError as e:
        print(f"connection error: {e}", file=sys.stderr)
        return 3


def _dispatch(args: Any, client: TreacheryClient, profile: Profile) -> int:
    cmd = args.command

    if cmd == "set-url":
        profile.url = args.url
        profile.save()
        print(profile.url)
        return 0

    if cmd == "register":
        info = client.register(
            args.user, args.password, args.email,
            args.player_name if args.player_name is not None else args.user,
        )
        print(json.dumps(info) if args.json else f"registered {info.get('playerName')} (userId {info.get('userId')})")
        return 0

    if cmd == "login":
        info = client.login(user_name=args.user, password=args.password)
        print(json.dumps(info) if args.json else f"logged in as {info.get('playerName')} (userId {info.get('userId')})")
        return 0

    if cmd == "verify":
        info = client.verify()
        print(json.dumps(info) if args.json else f"ok — {info.get('playerName')} (userId {info.get('userId')})")
        return 0

    if cmd == "games":
        status = client.games(scope=args.scope)
        if args.json:
            print(json.dumps(status))
            return 0
        for key in ("runningGames", "ownGames", "scheduledGames"):
            games = status.get(key) or []
            if not games:
                continue
            print(f"{key}: {len(games)}")
            for g in games:
                print(
                    f"  {g.get('gameId')}  {g.get('name')}"
                    f"  phase={g.get('phase')} turn={g.get('turn')}"
                    f"  players={g.get('nrOfPlayers')} bots={g.get('nrOfBots')}"
                )
        seen = status.get("recentlySeenUsers")
        if seen is not None:
            print(f"recentlySeenUsers: {seen}")
        return 0

    if cmd == "join":
        info = client.join(args.game_id, seat=args.seat)
        print(json.dumps(info) if args.json else f"joined {info.get('gameId')} ({info.get('gameName')})")
        return 0

    if cmd == "create":
        info = client.create(args.name)
        print(json.dumps(info) if args.json else f"created {info.get('gameId')} ({info.get('gameName')})")
        return 0

    if cmd == "observe":
        info = client.observe(args.game_id)
        print(json.dumps(info) if args.json else f"observing {info.get('gameId')} ({info.get('gameName')})")
        return 0

    if cmd == "reconnect":
        info = client.reconnect(args.game_id)
        print(json.dumps(info) if args.json else f"reconnected to {info.get('gameId')} ({info.get('gameName')})")
        return 0

    if cmd == "leave":
        client.leave()
        print("left the game")
        return 0

    if cmd == "close":
        client.close_game()
        print("closed the game")
        return 0

    if cmd == "state":
        summary = client.state()
        if args.dump:
            participation = summary["participation"]
            gameinfo = {
                "gameId": profile.gameId,
                "gameName": summary["gameName"],
                "phase": summary["phase"],
                # phaseName is the MAIN phase name (see client.state()).
                "mainPhase": summary["phaseName"],
                "turn": summary["turn"],
                "userId": profile.userId,
                "mySeat": summary["mySeat"],
                "isHost": profile.userId in (participation.get("hosts") or []),
                "version": summary["version"],
            }
            for path in _write_dump(args.dump, summary["raw"], participation, gameinfo):
                print(path)
            return 0
        if args.raw_out:
            _write_raw_out(args.raw_out, summary["raw"])
        public = {
            k: v for k, v in summary.items() if k not in ("raw", "participation")
        }
        if args.json:
            print(json.dumps(public))
        else:
            phase = public["phaseName"] or public["phase"] or "-"
            print(f"game: {public['gameName']} ({profile.gameId})")
            print(f"  version: {public['version']}")
            print(f"  events:  {public['nrEvents']}")
            print(f"  phase:   {phase}")
            print(f"  turn:    {public['turn']}")
            print(f"  my seat: {public['mySeat']}")
            print(f"  my faction: {public['myFaction'] or '-'}")
        return 0

    if cmd == "events":
        rendered = client.events(last=args.last, from_nr=args.from_nr, full=args.full)
        if args.json:
            print(json.dumps(rendered))
        else:
            _print_events(rendered, args.full, profile)
        return 0

    if cmd == "diff":
        rendered = client.diff()
        if args.json:
            print(json.dumps(rendered))
        else:
            _print_events(rendered, False, profile)
        return 0

    if cmd == "chat":
        client.chat(args.text)
        return 0

    if cmd == "gchat":
        client.gchat(args.text)
        return 0

    if cmd == "do":
        try:
            client.do(args.target, args.event_json)
        except GameCallError as e:
            if e.error_name is None:  # client-side validation error
                print(f"error: {e}", file=sys.stderr)
                return 1
            # Server rejected the event (exit 2).
            print(f"REJECTED: {e.error_name} — {e.error_details}", file=sys.stderr)
            return 2
        print("ok")
        return 0

    if cmd == "watch":
        def on_event(target: str, arguments: list) -> None:
            if target == "HandleGameEvent" and arguments:
                ev = arguments[0]
                etype = ev.get("$type") if isinstance(ev, dict) else ev
                print(f"  {etype} {json.dumps(ev, separators=(',', ':'))}", flush=True)
            elif target == "HandleChatMessage" and arguments:
                print(f"  chat: {arguments[0].get('body', '')}", flush=True)
            elif target == "HandleGlobalChatMessage" and arguments:
                print(f"  gchat: {arguments[0].get('body', '')}", flush=True)

        client.on_event = on_event
        try:
            client.watch(duration=args.duration)
        except KeyboardInterrupt:
            print("watch stopped")
            return 0
        return 0

    if cmd == "sync":
        n = client.sync(duration=args.duration)
        m = len(profile.read_chat())
        print(f"synced: {n} events, {m} chat lines")
        return 0

    raise _UsageError(f"unknown command: {cmd}")


if __name__ == "__main__":
    sys.exit(main())
