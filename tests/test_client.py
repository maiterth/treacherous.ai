"""Unit tests for the high-level client (client.py) and the CLI (cli.py).

All tests run against an in-process fake hub on 127.0.0.1 (no network, no
dependencies beyond the stdlib), reusing the fake-server helpers from
tests/test_framing.py. Run with:  python3 -m unittest discover
"""

import contextlib
import io
import json
import shutil
import socket
import struct
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path
from typing import Any, Optional

from tests.test_framing import (
    accept_negotiate,
    listen,
    msg,
    sframe,
    server_accept_ws,
)
from treacherous_ai import cli, config
from treacherous_ai.client import GameCallError, TreacheryClient
from treacherous_ai.config import Profile, sha256_hex
from treacherous_ai.protocol.signalr import SignalRError
from treacherous_ai.protocol.websocket import (
    OP_CLOSE,
    OP_PING,
    OP_PONG,
    OP_TEXT,
    ConnectionClosed,
    WebSocketError,
    read_frame,
)


# --------------------------------------------------------------------- fake hub


def _accept_with_stop(server_sock: socket.socket, stop: threading.Event) -> Optional[socket.socket]:
    server_sock.settimeout(0.1)
    while not stop.is_set():
        try:
            return server_sock.accept()[0]
        except socket.timeout:
            continue
        except OSError:
            return None
    return None


def _run_fake_hub(
    server_sock: socket.socket,
    seen: list,
    responses: Optional[dict] = None,
    pushes: Optional[dict] = None,
    sessions: int = 1,
    stop: Optional[threading.Event] = None,
) -> None:
    """Scripted treachery.online-style hub.

    responses: target -> completion result (a value, a list of values for
        repeated calls, or a callable(args...) -> value).
    pushes: target -> hub->client messages sent before the completion of
        that target's calls (popped one per message, per call).
    Records ("upgrade", ...), ("invoke", target, args), ("client-ping",),
    ("ws-close",) in `seen`.
    """
    original = dict(responses or {})
    responses = {
        k: (list(v) if isinstance(v, list) else [v]) for k, v in original.items()
    }
    pushes = {k: list(v) for k, v in (pushes or {}).items()}
    for _ in range(sessions):
        conn = _accept_with_stop(server_sock, stop)
        if conn is None:
            return
        conn.settimeout(10)
        accept_negotiate(conn)
        conn.close()
        conn = _accept_with_stop(server_sock, stop)
        if conn is None:
            return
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
                        send({})
                    elif m.get("type") == 6:
                        pass
                    elif m.get("type") == 1 and m.get("invocationId") is not None:
                        target = m["target"]
                        args = m["arguments"]
                        seen.append(("invoke", target, tuple(args)))
                        for push in pushes.get(target, []):
                            send(push)
                        if target in original:
                            value = (
                                responses[target].pop(0)
                                if responses[target]
                                else original[target]  # idempotent endpoint: repeat
                            )
                            if callable(value):
                                value = value(*args)
                            send({"type": 3, "invocationId": m["invocationId"], "result": value})
                        else:
                            send(
                                {
                                    "type": 3,
                                    "invocationId": m["invocationId"],
                                    "result": {"echo": target},
                                }
                            )
                    elif m.get("type") == 4:
                        seen.append(("client-ping",))
                    elif m.get("type") == 7:
                        send({"type": 7})
                        conn.sendall(sframe(OP_CLOSE, struct.pack(">H", 1000)))
                        break
        finally:
            conn.close()


def _close_hub(server_sock: socket.socket) -> None:
    """Complete the handshake, then close the connection (clean WS close 1000)."""
    conn = server_sock.accept()[0]
    conn.settimeout(10)
    accept_negotiate(conn)
    conn.close()
    conn = server_sock.accept()[0]
    conn.settimeout(10)
    try:
        server_accept_ws(conn, "/gameHub?id=")
        read_frame(conn)  # {"protocol": "json", "version": 1}
        conn.sendall(sframe(OP_TEXT, msg({}).encode()))
        read_frame(conn)  # {"type": 6}
        conn.sendall(sframe(OP_CLOSE, struct.pack(">H", 1000)))
    finally:
        conn.close()


# ---------------------------------------------------------------------- cases


class ClientTestCase(unittest.TestCase):
    """Base: PLAYERS_DIR points at a fresh temp dir for each test."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="treacherous-client-test-"))
        patcher = unittest.mock.patch.object(config, "PLAYERS_DIR", self.tmp_dir)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(shutil.rmtree, self.tmp_dir, ignore_errors=True)

    def start_hub(self, **kwargs) -> str:
        self.seen = []
        self._stop = threading.Event()
        srv, port = listen()
        t = threading.Thread(
            target=_run_fake_hub,
            args=(srv, self.seen),
            kwargs={"stop": self._stop, **kwargs},
            daemon=True,
        )
        t.start()
        self.addCleanup(self._stop.set)
        self.addCleanup(t.join, timeout=5)
        self.addCleanup(srv.close)
        self.url = f"http://127.0.0.1:{port}/gameHub"
        return self.url

    def make_profile(self, **kw) -> Profile:
        base = dict(
            name="t",
            url=self.url,
            userName="u",
            passwordHash="h",
            userId=2,
            gameId="g1",
            token="tok",
        )
        base.update(kw)
        return Profile(**base)

    def client(self, **kw) -> TreacheryClient:
        return TreacheryClient(self.make_profile(**kw))

    def start_close_hub(self) -> str:
        """A hub that completes the handshake, then closes the connection."""
        self.seen = []
        self._stop = threading.Event()
        srv, port = listen()
        t = threading.Thread(target=_close_hub, args=(srv,), daemon=True)
        t.start()
        self.addCleanup(self._stop.set)
        self.addCleanup(t.join, timeout=5)
        self.addCleanup(srv.close)
        self.url = f"http://127.0.0.1:{port}/gameHub"
        return self.url

    def _run_main(self, argv):
        stdout, stderr = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = cli.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    # -- helpers for the state/heartbeat pair used by several tests

    STATE = {
        "Version": 197,
        "_events": [
            {
                "$type": "EstablishPlayers",
                "Seed": 7,
                "_gameName": "T",
                "_players": "p1>p2",
                "_factionsInPlay": "20,60",
            },
            {"$type": "FactionSelected", "InitiatorPlayerName": "p1", "Seat": 0, "Faction": 20},
            {"$type": "Bid", "Amount": 3},
        ],
    }

    def state_responses(self, extra_events=None):
        state = dict(self.STATE)
        if extra_events is not None:
            state["_events"] = list(state["_events"]) + extra_events
        return {
            "RequestGameState": {
                "success": True,
                "error": 0,
                "errorDetails": None,
                "contents": {
                    "gameId": "g1",
                    "gameName": "T",
                    "gameState": json.dumps(state),
                    "participation": {
                        "seatedPlayers": {"2": 0},
                        "observers": {},
                        "playerNames": ["p1"],
                        "availableSeats": [],
                        "hosts": [],
                        "kicked": {},
                        "botsSpeed": 1,
                    },
                },
            },
            "RequestHeartbeat": {
                "success": True,
                "error": 0,
                "errorDetails": None,
                "contents": {
                    "runningGames": [
                        {"gameId": "g1", "mainPhase": 60, "phase": 30000, "turn": 2}
                    ],
                    "ownGames": [],
                    "scheduledGames": [],
                    "recentlySeenUsers": 1,
                },
            },
        }


class TestUnwrap(ClientTestCase):
    def test_success_returns_contents(self):
        self.start_hub(
            responses={
                "RequestHeartbeat": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"runningGames": []},
                }
            }
        )
        status = self.client().games("all")
        self.assertEqual(status, {"runningGames": []})

    def test_failure_error_22_invalid_game_event(self):
        self.start_hub(
            responses={
                "RequestBid": {
                    "success": False, "error": 22,
                    "errorDetails": "not your turn", "contents": None,
                }
            }
        )
        with self.assertRaises(GameCallError) as ctx:
            self.client().do("RequestBid", '{"$type":"Bid","amount":3}')
        self.assertEqual(ctx.exception.error_name, "InvalidGameEvent")
        self.assertEqual(ctx.exception.error_details, "not your turn")
        self.assertEqual(ctx.exception.error, 22)
        self.assertEqual(ctx.exception.target, "RequestBid")

    def test_failure_unknown_ordinal(self):
        self.start_hub(
            responses={
                "RequestBid": {
                    "success": False, "error": 99,
                    "errorDetails": "???", "contents": None,
                }
            }
        )
        with self.assertRaises(GameCallError) as ctx:
            self.client().do("RequestBid", '{"$type":"Bid"}')
        # unknown ordinals render via enums.name as "?(<value>)" (enums.py fixed)
        self.assertEqual(ctx.exception.error_name, "?" + "(99)")


class TestDoValidation(ClientTestCase):
    def test_bad_target_raises_without_any_network_call(self):
        self.start_hub()
        c = self.client()
        for bad in ("CreateGame", "requestBid", "Request", "request-bid", "RequestX y"):
            with self.assertRaises(GameCallError, msg=bad):
                c.do(bad, '{"$type":"Bid"}')
        self.assertNotIn("upgrade", [s[0] for s in self.seen])
        self.assertNotIn("invoke", [s[0] for s in self.seen])

    def test_bad_event_json_raises_without_any_network_call(self):
        self.start_hub()
        c = self.client()
        for bad in ('{"amount":3}', "[1,2]", "nope", '"Bid"'):
            with self.assertRaises(GameCallError, msg=bad):
                c.do("RequestBid", bad)
        self.assertNotIn("invoke", [s[0] for s in self.seen])


class TestState(ClientTestCase):
    def test_state_summary(self):
        self.start_hub(responses=self.state_responses())
        s = self.client().state()
        self.assertEqual(s["mySeat"], 0)
        self.assertEqual(s["myFaction"], "Green")
        self.assertEqual(s["phaseName"], "Bidding")
        self.assertEqual(s["turn"], 2)
        self.assertEqual(s["phase"], 30000)
        self.assertEqual(s["nrEvents"], 3)
        self.assertEqual(s["version"], 197)
        self.assertEqual(s["gameName"], "T")
        # raw state lives in the summary, never on disk
        self.assertEqual(s["raw"]["Version"], 197)
        self.assertFalse(self.make_profile().config_path.exists())

    def test_events_redaction_default_and_full(self):
        events = [
            {"$type": "FactionSelected", "InitiatorPlayerName": "p1", "Seat": 0, "Faction": 20},
            {"$type": "CardGiven", "From": 0, "To": 1, "Card": 5},
            {"$type": "Bid", "Amount": 3},
        ]
        self.start_hub(sessions=2, responses=self.state_responses(extra_events=events))
        c = self.client()
        by_type = {e["type"]: e for e in c.events()}
        self.assertTrue(by_type["CardGiven"]["redacted"])
        self.assertIsNone(by_type["CardGiven"]["payload"])
        self.assertFalse(by_type["Bid"]["redacted"])
        self.assertEqual(by_type["Bid"]["payload"], {"$type": "Bid", "Amount": 3})
        by_type_full = {e["type"]: e for e in c.events(full=True)}
        self.assertFalse(by_type_full["CardGiven"]["redacted"])
        self.assertEqual(
            by_type_full["CardGiven"]["payload"],
            {"$type": "CardGiven", "From": 0, "To": 1, "Card": 5},
        )

    def test_events_own_faction_private_not_redacted(self):
        # Blue may see its own BluePrediction, but not CardGiven.
        events = [
            {"$type": "FactionSelected", "InitiatorPlayerName": "p1", "Seat": 0, "Faction": 60},
            {"$type": "BluePrediction", "Seat": 0, "Card": 1},
            {"$type": "CardGiven", "From": 0, "To": 1, "Card": 5},
        ]
        self.start_hub(sessions=1, responses=self.state_responses(extra_events=events))
        by_type = {e["type"]: e for e in self.client().events()}
        self.assertFalse(by_type["BluePrediction"]["redacted"])
        self.assertTrue(by_type["CardGiven"]["redacted"])

    def test_prescience_is_green_not_blue(self):
        # Sprint 3 (2026-11-22): Prescience (the Green house battle reveal) is
        # Green's action (Prescience.cs MayUsePrescience: Faction.Green); it
        # was mis-classified under Blue's carve-out.
        from treacherous_ai.client import PER_FACTION_PRIVATE
        self.assertIn("Prescience", PER_FACTION_PRIVATE[20])
        self.assertNotIn("Prescience", PER_FACTION_PRIVATE.get(60, set()))

    def test_redaction_list_review_updates(self):
        # 2026-11-22 review: Battle plans are redacted (secret until the
        # battle resolves); KarmaPrescience is Green-only (it was
        # mis-assigned to Blue). Sprint 3 (2026-11-22): Prescience (the
        # Green house battle reveal) is also Green's, not Blue's.
        from treacherous_ai.client import PER_FACTION_PRIVATE, REDACTED_TYPES
        self.assertIn("Battle", REDACTED_TYPES)
        self.assertIn("VendettaCardReturned", REDACTED_TYPES)
        self.assertEqual(PER_FACTION_PRIVATE[20], {"KarmaPrescience", "Prescience"})
        self.assertNotIn("KarmaPrescience", PER_FACTION_PRIVATE[60])
        self.assertNotIn("Prescience", PER_FACTION_PRIVATE[60])

    def test_diff_updates_counter_file(self):
        self.start_hub(sessions=2, responses=self.state_responses())
        c = self.client()
        first = c.diff()
        self.assertEqual(len(first), 3)
        counter_path = c.profile.log_dir / "last_event_count"
        self.assertEqual(counter_path.read_text(encoding="utf-8").strip(), "3")
        second = c.diff()
        self.assertEqual(second, [])
        self.assertEqual(counter_path.read_text(encoding="utf-8").strip(), "3")

    def test_state_summary_exposes_participation(self):
        self.start_hub(responses=self.state_responses())
        s = self.client().state()
        self.assertEqual(s["participation"]["seatedPlayers"], {"2": 0})
        self.assertEqual(s["participation"]["hosts"], [])


class TestStateDump(ClientTestCase):
    """`state --dump DIR` writes the stateview input triple."""

    def _dump_dir(self) -> Path:
        # Outside PLAYERS_DIR (the patched tmp_dir): the dump must land in
        # a run directory, e.g. runs/<gameId>/ at the repo root.
        root = Path(tempfile.mkdtemp(prefix="treacherous-dump-test-"))
        self.addCleanup(shutil.rmtree, root, ignore_errors=True)
        return root / "g1"

    def test_dump_writes_stateview_input_triple(self):
        responses = self.state_responses()
        responses["RequestGameState"]["contents"]["participation"]["hosts"] = [2]
        self.start_hub(responses=responses)
        self.make_profile().save()
        dump = self._dump_dir()
        code, out, err = self._run_main(["--profile", "t", "state", "--dump", str(dump)])
        self.assertEqual(code, 0, err)
        self.assertEqual(
            sorted(p.name for p in dump.iterdir()),
            ["gameinfo.json", "participation.json", "state.json"],
        )
        for line in out.splitlines():
            self.assertTrue(line.endswith((".json")), f"unexpected output line: {line}")
        state = json.loads((dump / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(state, self.STATE)
        participation = json.loads((dump / "participation.json").read_text(encoding="utf-8"))
        self.assertEqual(participation["seatedPlayers"], {"2": 0})
        self.assertEqual(participation["hosts"], [2])
        gameinfo = json.loads((dump / "gameinfo.json").read_text(encoding="utf-8"))
        self.assertEqual(
            gameinfo,
            {
                "gameId": "g1",
                "gameName": "T",
                "phase": 30000,
                "mainPhase": "Bidding",
                "turn": 2,
                "userId": 2,
                "mySeat": 0,
                "isHost": True,
                "version": 197,
            },
        )

    def test_dump_not_host_is_false(self):
        self.start_hub(responses=self.state_responses())  # hosts: []
        self.make_profile().save()
        dump = self._dump_dir()
        code, _out, err = self._run_main(
            ["--profile", "t", "state", "--dump", str(dump)]
        )
        self.assertEqual(code, 0, err)
        gameinfo = json.loads((dump / "gameinfo.json").read_text(encoding="utf-8"))
        self.assertFalse(gameinfo["isHost"])


class TestChatBuffering(ClientTestCase):
    def test_chat_pushes_buffered_to_profile(self):
        push_game = {
            "type": 1,
            "target": "HandleChatMessage",
            "arguments": [{"targetUserId": -1, "sourceUserId": 1, "body": "hi there"}],
            "invocationId": "s1",
        }
        push_global = {
            "type": 1,
            "target": "HandleGlobalChatMessage",
            "arguments": [{"sourceUserId": 1, "body": "hello world"}],
            "invocationId": "s2",
        }
        self.start_hub(
            responses={
                "SendChatMessage": {
                    "success": True, "error": 0, "errorDetails": None, "contents": None,
                }
            },
            pushes={"SendChatMessage": [push_game, push_global]},
        )
        profile = self.make_profile()
        TreacheryClient(profile).chat("hi there")
        entries = profile.read_chat()
        kinds = [e["kind"] for e in entries]
        self.assertIn("game", kinds)
        self.assertIn("global", kinds)
        game = [e for e in entries if e["kind"] == "game"][0]
        self.assertEqual(game["message"]["body"], "hi there")
        self.assertTrue(profile.chat_log_path.exists())


class TestAuthFlows(ClientTestCase):
    def test_register_stores_hash_not_plaintext(self):
        self.start_hub(
            responses={
                "RequestCreateUser": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {
                        "userId": 5, "token": "tok5",
                        "playerName": "P5", "email": "e5@example.com",
                    },
                }
            }
        )
        profile = Profile(name="t", url=self.url)
        TreacheryClient(profile).register("u5", "pw5", "e5@example.com", "P5")
        self.assertEqual(profile.userName, "u5")
        self.assertEqual(profile.passwordHash, sha256_hex("pw5"))
        self.assertEqual(profile.token, "tok5")
        self.assertEqual(profile.userId, 5)
        self.assertEqual(profile.playerName, "P5")
        file_text = profile.config_path.read_text(encoding="utf-8")
        self.assertIn(sha256_hex("pw5"), file_text)
        self.assertNotIn("pw5", file_text)
        # the client sent the hash, never the plaintext, to the server
        inv = [s for s in self.seen if s[0] == "invoke" and s[1] == "RequestCreateUser"][0]
        self.assertEqual(inv[2], ("u5", sha256_hex("pw5"), "e5@example.com", "P5"))

    def test_login_stores_token_and_version(self):
        self.start_hub(
            responses={
                "RequestLogin": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {
                        "userId": 7, "token": "tok7",
                        "playerName": "P7", "email": "e7@example.com",
                    },
                }
            }
        )
        profile = Profile(
            name="t", url=self.url,
            userName="u7", passwordHash=sha256_hex("pw7"),
        )
        TreacheryClient(profile).login()
        self.assertEqual(profile.token, "tok7")
        self.assertEqual(profile.userId, 7)
        self.assertEqual(profile.playerName, "P7")
        inv = [s for s in self.seen if s[0] == "invoke" and s[1] == "RequestLogin"][0]
        self.assertEqual(inv[2], (197, "u7", sha256_hex("pw7")))

    def test_create_sends_empty_hash_for_no_password(self):
        # The server stores PersistedGames.HashedPassword as NOT NULL and
        # the .NET client sends "" (not null) for a password-less game
        # (HashGamePassword: IsNullOrEmpty ? "" : GetHash).
        self.start_hub(
            responses={
                "RequestCreateGame": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"gameId": "g9", "participation": {}},
                }
            }
        )
        profile = self.make_profile()
        TreacheryClient(profile).create("G")
        inv = [s for s in self.seen if s[0] == "invoke" and s[1] == "RequestCreateGame"][0]
        self.assertEqual(inv[2], ("G", "tok", "", None, None))
        self.assertEqual(profile.gameId, "g9")

    def test_stale_token_user_not_found_triggers_relogin_and_retry(self):
        # The server answers an unknown/stale token with UserNotFound (1)
        # from AreValid — the real answer for every token-bearing call.
        self.start_hub(
            responses={
                "RequestHeartbeat": [
                    {"success": False, "error": 1, "errorDetails": "User not found", "contents": None},
                    {"success": True, "error": 0, "errorDetails": None, "contents": {"runningGames": []}},
                ],
                "RequestLogin": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"userId": 2, "token": "newtok", "playerName": "P", "email": "e@x"},
                },
            }
        )
        profile = self.make_profile(token="stale")
        status = TreacheryClient(profile).games()
        self.assertEqual(status, {"runningGames": []})
        self.assertEqual(profile.token, "newtok")
        targets = [s[1] for s in self.seen if s[0] == "invoke"]
        # the failed original call, then exactly [fresh RequestLogin, retry]
        self.assertEqual(
            targets,
            ["RequestHeartbeat", "RequestLogin", "RequestHeartbeat"],
        )

    def test_stale_token_user_token_not_found_triggers_relogin_and_retry(self):
        # UserTokenNotFound (8) is only emitted for a NULL token (which this
        # client never sends), but must trigger the same one-shot retry.
        self.start_hub(
            responses={
                "RequestHeartbeat": [
                    {"success": False, "error": 8, "errorDetails": "stale", "contents": None},
                    {"success": True, "error": 0, "errorDetails": None, "contents": {"runningGames": []}},
                ],
                "RequestLogin": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"userId": 2, "token": "newtok", "playerName": "P", "email": "e@x"},
                },
            }
        )
        profile = self.make_profile(token="stale")
        status = TreacheryClient(profile).games()
        self.assertEqual(status, {"runningGames": []})
        self.assertEqual(profile.token, "newtok")
        targets = [s[1] for s in self.seen if s[0] == "invoke"]
        self.assertEqual(
            targets,
            ["RequestHeartbeat", "RequestLogin", "RequestHeartbeat"],
        )

    def test_fresh_login_rejection_propagates_without_retry(self):
        # No stored token (fresh login path): a UserNotFound for the token
        # the login just returned must NOT loop into a re-login retry.
        self.start_hub(
            responses={
                "RequestHeartbeat": {
                    "success": False, "error": 1, "errorDetails": "User not found",
                    "contents": None,
                },
                "RequestLogin": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"userId": 2, "token": "tok2", "playerName": "P", "email": "e@x"},
                },
            }
        )
        profile = self.make_profile(token=None)
        with self.assertRaises(GameCallError) as ctx:
            TreacheryClient(profile).games()
        self.assertEqual(ctx.exception.error_name, "UserNotFound")
        logins = [s for s in self.seen if s[0] == "invoke" and s[1] == "RequestLogin"]
        self.assertEqual(len(logins), 1)


class TestWatchSync(ClientTestCase):
    """Long-lived modes: connection loss (F2) and heartbeat drain (F3)."""

    def test_watch_raises_signalr_error_on_connection_loss(self):
        self.start_close_hub()
        client = self.client(gameId=None)
        with self.assertRaises(SignalRError):
            client.watch(duration=5.0)

    def test_sync_raises_signalr_error_on_connection_loss(self):
        self.start_close_hub()
        client = self.client(gameId=None)
        with self.assertRaises(SignalRError):
            client.sync(duration=5.0)

    def test_watch_merges_push_landed_during_heartbeat_drain(self):
        push = {
            "type": 1,
            "target": "HandleGameEvent",
            "arguments": [{"$type": "Bid", "Amount": 3}],
            "invocationId": "s1",
        }
        self.start_hub(
            responses={
                "RequestHeartbeat": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"runningGames": []},
                }
            },
            pushes={"RequestHeartbeat": [push]},
        )
        # Script the client-module clock (the protocol layer keeps the real
        # time) so the FIRST heartbeat fires immediately instead of after
        # 15 s. Values: deadline-base, last-beat, loop-check (in time),
        # beat-check (>= 15 s past), new last-beat, loop-check (past
        # deadline -> exit).
        scripted = [1000.0, 1000.0, 1000.5, 1015.5, 1016.0, 1016.2]
        state = {"i": 0}

        def fake_monotonic() -> float:
            v = scripted[min(state["i"], len(scripted) - 1)]
            state["i"] += 1
            return v

        client = self.client(gameId=None)
        with unittest.mock.patch("treacherous_ai.client.time") as fake_time:
            fake_time.monotonic.side_effect = fake_monotonic
            seen = client.watch(duration=2.0)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "HandleGameEvent")
        self.assertEqual(seen[0][1], [{"$type": "Bid", "Amount": 3}])

    def test_sync_counts_push_landed_during_heartbeat_drain(self):
        push = {
            "type": 1,
            "target": "HandleGameEvent",
            "arguments": [{"$type": "Bid", "Amount": 3}],
            "invocationId": "s1",
        }
        self.start_hub(
            responses={
                "RequestHeartbeat": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"runningGames": []},
                }
            },
            pushes={"RequestHeartbeat": [push]},
        )
        n = self.client(gameId=None).sync(duration=1.0)
        self.assertEqual(n, 1)

    def test_watch_heartbeats_with_relogin_token_after_stale_join(self):
        # The join's re-login replaces profile.token; the heartbeat loop must
        # use the NEW token (review pass 2 MINOR: the local `token` bound
        # before the join was stale).
        self.start_hub(
            responses={
                "RequestJoinGame": [
                    {"success": False, "error": 1, "errorDetails": "User not found", "contents": None},
                    {"success": True, "error": 0, "errorDetails": None,
                     "contents": {"gameId": "g1", "participation": {}}},
                ],
                "RequestLogin": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"userId": 2, "token": "newtok", "playerName": "P", "email": "e@x"},
                },
                "RequestHeartbeat": {
                    "success": True, "error": 0, "errorDetails": None,
                    "contents": {"runningGames": []},
                },
            }
        )
        # Same scripted-clock pattern as the drain test: the first heartbeat
        # fires immediately instead of after 15 s.
        scripted = [1000.0, 1000.0, 1000.5, 1015.5, 1016.0, 1016.2]
        state = {"i": 0}

        def fake_monotonic() -> float:
            v = scripted[min(state["i"], len(scripted) - 1)]
            state["i"] += 1
            return v

        profile = self.make_profile(token="stale")
        client = TreacheryClient(profile)
        with unittest.mock.patch("treacherous_ai.client.time") as fake_time:
            fake_time.monotonic.side_effect = fake_monotonic
            client.watch(duration=2.0)
        hb = [s for s in self.seen if s[0] == "invoke" and s[1] == "RequestHeartbeat"][0]
        self.assertEqual(hb[2][0], "newtok")
        targets = [s[1] for s in self.seen if s[0] == "invoke"]
        self.assertEqual(
            targets,
            ["RequestJoinGame", "RequestLogin", "RequestJoinGame", "RequestHeartbeat"],
        )


class TestCli(ClientTestCase):
    def test_do_server_rejection_exits_2_with_rejected_line(self):
        self.start_hub(
            responses={
                "RequestBid": {
                    "success": False, "error": 22,
                    "errorDetails": "not a bid", "contents": None,
                }
            }
        )
        self.make_profile().save()
        code, _out, err = self._run_main(
            ["--profile", "t", "do", "RequestBid", '{"$type":"Bid","amount":3}']
        )
        self.assertEqual(code, 2)
        self.assertIn("REJECTED: InvalidGameEvent", err)
        self.assertIn("not a bid", err)

    def test_do_client_validation_error_exits_1(self):
        self.start_hub()
        self.make_profile().save()
        code, _out, err = self._run_main(
            ["--profile", "t", "do", "CreateGame", '{"$type":"Bid"}']
        )
        self.assertEqual(code, 1)
        self.assertNotIn("REJECTED", err)

    def test_missing_subcommand_exits_1(self):
        code, _out, err = self._run_main([])
        self.assertEqual(code, 1)
        self.assertIn("error:", err)

    def test_set_url_persists(self):
        self.start_hub()
        code, out, _err = self._run_main(
            ["--profile", "t", "set-url", "http://localhost:5000"]
        )
        self.assertEqual(code, 0)
        self.assertIn("http://localhost:5000", out)
        self.assertEqual(
            Profile.load("t").url, "http://localhost:5000"
        )

    def test_state_raw_out_refuses_players_dir(self):
        self.start_hub(responses=self.state_responses())
        self.make_profile().save()
        inside = self.tmp_dir / "t" / "log" / "raw.json"
        code, _out, err = self._run_main(
            ["--profile", "t", "state", "--raw-out", str(inside)]
        )
        self.assertEqual(code, 1)
        self.assertIn("players/", err)
        self.assertFalse(inside.exists())

    def test_state_dump_refuses_players_dir(self):
        self.start_hub(responses=self.state_responses())
        self.make_profile().save()
        inside = self.tmp_dir / "t" / "log" / "dump"
        code, _out, err = self._run_main(
            ["--profile", "t", "state", "--dump", str(inside)]
        )
        self.assertEqual(code, 1)
        self.assertIn("players/", err)
        self.assertFalse(inside.exists())

    def test_state_dump_refuses_symlinked_players_dir(self):
        # Same fail-closed check as --raw-out, through a symlinked PLAYERS_DIR:
        # a dump path via the REAL path must still be refused.
        real = self.tmp_dir / "real"
        real.mkdir()
        link = self.tmp_dir / "link"
        link.symlink_to(real)
        with unittest.mock.patch.object(config, "PLAYERS_DIR", link):
            self.start_hub(responses=self.state_responses(), sessions=2)
            self.make_profile().save()  # writes via the symlink
            inside_real = real / "t" / "log" / "dump"  # via the REAL path
            code, _out, err = self._run_main(
                ["--profile", "t", "state", "--dump", str(inside_real)]
            )
            self.assertEqual(code, 1)
            self.assertIn("players/", err)
            self.assertFalse(inside_real.exists())
            inside_link = link / "t" / "log" / "dump"  # via the symlink
            code, _out, err = self._run_main(
                ["--profile", "t", "state", "--dump", str(inside_link)]
            )
            self.assertEqual(code, 1)
            self.assertIn("players/", err)
            self.assertFalse(inside_link.exists())

    def test_state_raw_out_refuses_symlinked_players_dir(self):
        # PLAYERS_DIR reached through a symlink: a raw-out path via the REAL
        # path must still be refused (the check must not fail open).
        real = self.tmp_dir / "real"
        real.mkdir()
        link = self.tmp_dir / "link"
        link.symlink_to(real)
        with unittest.mock.patch.object(config, "PLAYERS_DIR", link):
            self.start_hub(responses=self.state_responses(), sessions=2)
            self.make_profile().save()  # writes via the symlink
            inside_real = real / "t" / "log" / "raw.json"  # via the REAL path
            code, _out, err = self._run_main(
                ["--profile", "t", "state", "--raw-out", str(inside_real)]
            )
            self.assertEqual(code, 1)
            self.assertIn("players/", err)
            self.assertFalse(inside_real.exists())
            inside_link = link / "t" / "log" / "raw.json"  # via the symlink
            code, _out, err = self._run_main(
                ["--profile", "t", "state", "--raw-out", str(inside_link)]
            )
            self.assertEqual(code, 1)
            self.assertIn("players/", err)
            self.assertFalse(inside_link.exists())

    def test_watch_connection_loss_exits_3(self):
        self.start_close_hub()
        self.make_profile(gameId=None).save()
        code, out, err = self._run_main(
            ["--profile", "t", "watch", "--duration", "5"]
        )
        self.assertEqual(code, 3)
        self.assertIn("connection error", err)
        self.assertNotIn("watch stopped", out + err)

    def test_sync_connection_loss_exits_3(self):
        self.start_close_hub()
        self.make_profile(gameId=None).save()
        code, out, err = self._run_main(
            ["--profile", "t", "sync", "--duration", "5"]
        )
        self.assertEqual(code, 3)
        self.assertIn("connection error", err)
        self.assertNotIn("synced:", out)


if __name__ == "__main__":
    unittest.main()
