"""High-level turn-based client for treachery.online.

Wraps ``protocol.SignalRConnection`` in per-call sessions:
connect -> (ensure token) -> call -> drain pushes -> close. No daemon: the
server is the source of truth and the serialized game state carries the
complete event history, so each CLI invocation is one short-lived
connection.

Privacy: only what a legitimate client may see is kept. The raw game state
lives in memory only; profile folders hold identity, the chat buffer, and a
small event counter (see DESIGN.md "Per-instance privacy").
"""

from __future__ import annotations

import json
import re
import sys
import time
from contextlib import contextmanager
from typing import Any, Callable, Iterator, Optional
from urllib.parse import urlparse

from . import config, enums
from .config import Profile
from .protocol.signalr import SignalRError, SignalRConnection

# The server's current protocol version (Game.LatestVersion in
# treachery.online/Shared/Game.cs — keep in sync when the server changes).
LOGIN_VERSION = 197

# The game hub path (the profile stores the server base URL).
HUB_PATH = "/gameHub"

# Event types whose payload is hidden from other players (verified against
# Shared/Events/, 2026-11-21). Over-redaction is safe for v1: Sprint 2's
# stateview replaces this with precise per-player rules.
REDACTED_TYPES: frozenset[str] = frozenset({
    # traitors / face dancer
    "TraitorsSelected", "TraitorDiscarded", "MulliganPerformed",
    "FaceDanced", "FaceDancerReplaced", "FaceDancerRevealed",
    # battle plans: secret until resolution (the reference client only shows
    # "X finalize their battle plan" while planning)
    "Battle",
    # hidden cards / hand state
    "CardGiven", "ReplacedCardWon", "Discarded", "DiscardedSearched",
    "DiscardedTaken", "CardsDetermined", "CardTraded", "SkillAssigned",
    "NexusCardDrawn", "NexusPlayed",
    # blue
    "BluePrediction", "ClairVoyancePlayed", "ClairVoyanceAnswered",
    # green — battle prescience (Prescience.cs MayUsePrescience)
    "Prescience",
    # private communication
    "Voice", "Thought", "ThoughtAnswered",
    # karma (all variants)
    "Karma", "KarmaBrownDiscard", "KarmaFreeRevival", "KarmaHandSwap",
    "KarmaHandSwapInitiated", "KarmaHmsMovement", "KarmaMonster", "KarmaPinkDial",
    "KarmaPrescience", "KarmaRevivalPrevention", "KarmaShipmentPrevention",
    "KarmaWhiteBuy",
    # diplomacy / deals
    "DealOffered", "DealAccepted", "AllyPermission", "SetShipmentPermission",
    "Diplomacy",
    # audits / secrets
    "Bureaucracy", "AuditCancelled", "ResourcesAudited", "AmbassadorActivated",
    "TerrorPlanted", "BlackMarketBid", "RedBidSupport",
    # white (auction/market)
    "WhiteGaveCard", "WhiteSpecifiesAuction", "WhiteAnnouncesAuction",
    "WhiteAnnouncesBlackMarket", "WhiteRevealedNoField", "WhiteKeepsUnsoldCard",
    # grey (secret faction)
    "GreySelectedStartingCard", "GreySwappedCardOnBid", "GreyRemovedCardFromAuction",
    # second edition: card returned to the recipient's hand (SE disabled locally)
    "VendettaCardReturned",
})

# myFaction ordinal -> event types that faction may see (its private info).
PER_FACTION_PRIVATE: dict[int, set[str]] = {
    20: {"KarmaPrescience", "Prescience"},  # Green-only (Game_Events.cs / Prescience.cs MayUsePrescience)
    60: {"BluePrediction", "ClairVoyancePlayed", "ClairVoyanceAnswered"},
    70: {"GreySelectedStartingCard", "GreySwappedCardOnBid",
         "GreyRemovedCardFromAuction"},
    100: {"WhiteGaveCard", "WhiteSpecifiesAuction", "WhiteAnnouncesAuction",
           "WhiteAnnouncesBlackMarket", "WhiteRevealedNoField", "WhiteKeepsUnsoldCard",
           "KarmaWhiteBuy"},
    30: {"BlackMarketBid"},
    40: {"RedBidSupport"},
}

_TARGET_RE = re.compile(r"Request[A-Z][A-Za-z0-9]*")


class GameCallError(Exception):
    """A hub call was rejected (or a client-side validation failed).

    Attributes: target (hub method name), error (ErrorType ordinal or None),
    error_name (rendered error name, None for client-side validation errors),
    error_details (server's errorDetails text).
    """

    def __init__(
        self,
        message: str,
        target: str = "",
        error: Optional[int] = None,
        error_name: Optional[str] = None,
        error_details: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.target = target
        self.error = error
        self.error_name = error_name
        self.error_details = error_details


class TreacheryClient:
    """One profile's turn-based client (each call opens a fresh session)."""

    def __init__(self, profile: Profile, insecure: bool = False) -> None:
        self.profile = profile
        self.insecure = insecure
        # Optional live-event callback (target, arguments) for watch mode;
        # the CLI sets it to print as events happen.
        self.on_event: Optional[Callable[[str, list], None]] = None

    # --------------------------------------------------------------- sessions

    def _hub_url(self) -> str:
        """Server base URL -> hub URL (the hub lives at {server}/gameHub)."""
        url = self.profile.url.rstrip("/")
        if urlparse(url).path == "":
            url += HUB_PATH
        return url

    @contextmanager
    def _session(self) -> Iterator[SignalRConnection]:
        conn = SignalRConnection(self._hub_url(), insecure=self.insecure)
        conn.connect()
        p = self.profile
        # Chat buffering (hard requirement): every session records pushes.
        conn.on("HandleChatMessage", lambda m: p.append_chat("game", m))
        conn.on("HandleGlobalChatMessage", lambda m: p.append_chat("global", m))
        try:
            yield conn
        finally:
            conn.close()

    # ----------------------------------------------------------------- helpers

    def _unwrap(self, result: Any, target: str) -> Any:
        """Return the hub result's contents; raise GameCallError on failure."""
        if result is None:
            return None
        if not isinstance(result, dict):
            return result
        if result.get("success"):
            return result.get("contents")
        err = result.get("error")  # int ordinal (may be None)
        name = enums.name(enums.ERROR_TYPES, err) if isinstance(err, int) else "Error"
        details = result.get("errorDetails")
        raise GameCallError(
            f"{target} failed: {name} — {details}",
            target=target,
            error=err if isinstance(err, int) else None,
            error_name=name,
            error_details=details,
        )

    def _store_login(self, info: Any) -> None:
        """Copy LoginInfo fields into the profile (only non-empty values)."""
        p = self.profile
        if not isinstance(info, dict):
            return
        if info.get("token"):
            p.token = info["token"]
        if info.get("userId") is not None:
            p.userId = info["userId"]
        if info.get("playerName"):
            p.playerName = info["playerName"]
        if info.get("email"):
            p.email = info["email"]

    def _ensure_token(self, conn: SignalRConnection) -> str:
        """Return a valid user token, logging in (and saving) when needed."""
        p = self.profile
        if p.token:
            return p.token
        p.require("userName", "passwordHash")
        result = conn.invoke("RequestLogin", LOGIN_VERSION, p.userName, p.passwordHash)
        conn.poll_events()
        self._store_login(self._unwrap(result, "login"))
        p.save()
        if not p.token:
            raise GameCallError(f"{p.name!r} login returned no token", target="login")
        return p.token

    def _invoke_token(self, conn: SignalRConnection, target: str, *args: Any) -> Any:
        """Invoke a hub method with the profile token as first argument.

        Unwraps the hub result (GameCallError on success=false). If the
        server rejects a stored token with UserNotFound (the answer to an
        unknown token — the server keeps tokens in an in-memory store,
        GameHub.UsersByUserToken, so a server restart invalidates every
        stored one) or UserTokenNotFound, re-login once (needs stored
        credentials) and retry the call exactly once; a second failure, or
        a failed re-login, propagates.
        """
        had_stored_token = self.profile.token is not None
        token = self._ensure_token(conn)
        try:
            result = conn.invoke(target, token, *args)
            conn.poll_events()  # pushes may land during the busy-wait
            return self._unwrap(result, target)
        except GameCallError as e:
            if (
                e.error_name in ("UserNotFound", "UserTokenNotFound")
                and had_stored_token
                and self.profile.userName
                and self.profile.passwordHash
            ):
                self.profile.token = None
                self._ensure_token(conn)
                result = conn.invoke(target, self.profile.token, *args)
                conn.poll_events()
                return self._unwrap(result, target)
            raise

    def _emit(self, ev: dict, seen: list[tuple[str, list]]) -> None:
        """Record one server push in `seen` and fire the on_event callback."""
        seen.append((ev["target"], ev["arguments"]))
        if self.on_event is not None:
            try:
                self.on_event(ev["target"], ev["arguments"])
            except Exception:
                pass  # a bad callback must not kill the loop

    @staticmethod
    def _my_faction_ordinal(events: list, my_seat: Optional[int]) -> Optional[int]:
        """Best-effort: the LAST FactionSelected event for my seat."""
        if my_seat is None:
            return None
        ordinal: Optional[int] = None
        for ev in events:
            if (
                isinstance(ev, dict)
                and ev.get("$type") == "FactionSelected"
                and ev.get("Seat") == my_seat
            ):
                ordinal = ev.get("Faction")
        return ordinal

    # ------------------------------------------------------------------ auth

    def register(self, user_name: str, password: str, email: str, player_name: str) -> Any:
        """Create an account (one-shot password; only the hash is stored)."""
        p = self.profile
        with self._session() as conn:
            hashed = config.sha256_hex(password)
            result = conn.invoke("RequestCreateUser", user_name, hashed, email, player_name)
            conn.poll_events()
            info = self._unwrap(result, "register")
            p.userName = user_name
            p.passwordHash = hashed
            p.email = email
            p.playerName = player_name
            self._store_login(info)
            p.save()
            return info

    def login(self, user_name: Optional[str] = None, password: Optional[str] = None) -> Any:
        """Log in (one-shot --user/--password override the stored values)."""
        p = self.profile
        if user_name is not None:
            p.userName = user_name
        if password is not None:
            p.passwordHash = config.sha256_hex(password)
        p.require("userName", "passwordHash")
        with self._session() as conn:
            result = conn.invoke("RequestLogin", LOGIN_VERSION, p.userName, p.passwordHash)
            conn.poll_events()
            info = self._unwrap(result, "login")
            self._store_login(info)
            p.save()
            return info

    def verify(self) -> Any:
        """Verify the stored token (GetLoginInfo)."""
        with self._session() as conn:
            return self._invoke_token(conn, "GetLoginInfo")

    # ----------------------------------------------------------------- games

    def games(self, scope: str = "all") -> Any:
        """Server status for a GameListScope ("none" | "active" | "all")."""
        with self._session() as conn:
            return self._invoke_token(conn, "RequestHeartbeat", enums.SCOPES[scope])

    def join(self, game_id: Optional[str] = None, seat: int = -1) -> Any:
        """Join a game (seat -1 = auto); stores gameId + role."""
        p = self.profile
        if game_id is None:
            p.require("gameId")
            game_id = p.gameId
        with self._session() as conn:
            info = self._invoke_token(conn, "RequestJoinGame", game_id, "", seat)
            p.gameId = game_id
            p.role = "player"
            p.save()
            return info

    def create(self, name: str, password: str = "") -> Any:
        """Create a game. Password handling mirrors the .NET client's
        HashGamePassword: empty password -> "" (a NOT NULL column stores
        the empty string, which the join path treats as "no password");
        non-empty -> its sha256 hex hash."""
        p = self.profile
        with self._session() as conn:
            token = self._ensure_token(conn)
            hashed = config.sha256_hex(password) if password else ""
            result = conn.invoke("RequestCreateGame", name, token, hashed, None, None)
            conn.poll_events()
            info = self._unwrap(result, "create")
            p.gameId = info.get("gameId") if isinstance(info, dict) else None
            p.role = "player"
            p.save()
            return info

    def observe(self, game_id: Optional[str] = None) -> Any:
        """Observe a game; stores gameId + role 'observer'."""
        p = self.profile
        if game_id is None:
            p.require("gameId")
            game_id = p.gameId
        with self._session() as conn:
            info = self._invoke_token(conn, "RequestObserveGame", game_id, "")
            p.gameId = game_id
            p.role = "observer"
            p.save()
            return info

    def reconnect(self, game_id: Optional[str] = None) -> Any:
        """Reconnect to a game as a player (requires gameId)."""
        p = self.profile
        if game_id is None:
            p.require("gameId")
            game_id = p.gameId
        with self._session() as conn:
            info = self._invoke_token(conn, "RequestReconnectGame", game_id)
            p.gameId = game_id
            p.role = "player"
            p.save()
            return info

    def leave(self) -> Any:
        """Leave the current game (keeps the token); clears gameId."""
        p = self.profile
        p.require("gameId")
        with self._session() as conn:
            status = self._invoke_token(conn, "RequestLeaveGame", p.gameId)
            p.gameId = None
            p.save()
            return status

    def close_game(self) -> Any:
        """Close the current game (host-only server-side); clears gameId."""
        p = self.profile
        p.require("gameId")
        with self._session() as conn:
            status = self._invoke_token(conn, "RequestCloseGame", p.gameId)
            p.gameId = None
            p.save()
            return status

    # ----------------------------------------------------------------- state

    def state(self) -> dict:
        """Public summary of the current game (raw state stays in memory)."""
        p = self.profile
        p.require("gameId")
        with self._session() as conn:
            gi = self._invoke_token(conn, "RequestGameState", p.gameId)
            # Phase/turn are NOT in the state string: they come from the
            # heartbeat's GameInfo entries.
            hb = self._invoke_token(conn, "RequestHeartbeat", enums.SCOPES["all"])
            games = (hb.get("runningGames") or []) + (hb.get("ownGames") or [])
            game_info = next(
                (g for g in games if g.get("gameId") == p.gameId), None
            )
            raw = json.loads(gi["gameState"])
            participation = gi.get("participation") or {}
            my_seat = (participation.get("seatedPlayers") or {}).get(str(p.userId))
            events = raw.get("_events") or []
            my_faction = self._my_faction_ordinal(events, my_seat)
            return {
                "version": raw.get("Version"),
                "nrEvents": len(events),
                "phase": game_info.get("phase") if game_info else None,
                "phaseName": (
                    enums.name(enums.MAIN_PHASES, game_info.get("mainPhase"))
                    if game_info and game_info.get("mainPhase")
                    else None
                ),
                "turn": game_info.get("turn") if game_info else None,
                "mySeat": my_seat,
                "myFaction": (
                    enums.name(enums.FACTIONS, my_faction)
                    if my_faction is not None
                    else None
                ),
                "gameName": gi.get("gameName"),
                "raw": raw,  # in memory only — never persisted
                # In memory only; reached disk only via `state --dump`
                # (which enforces the players/ guard).
                "participation": participation,
            }

    def _render_events(
        self, summary: dict, last: Optional[int], from_nr: int, full: bool
    ) -> list[dict]:
        """Render events[from_nr:] (last N if given) with redaction applied."""
        events = summary["raw"].get("_events") or []
        my_faction = self._my_faction_ordinal(events, summary["mySeat"])
        private = PER_FACTION_PRIVATE.get(my_faction or 0, set())
        start = max(0, from_nr)
        evs = events[start:]
        if last is not None:
            evs = evs[-last:] if last > 0 else []
        out: list[dict] = []
        for i, ev in enumerate(evs, start=start):
            etype = ev.get("$type") if isinstance(ev, dict) else None
            redacted = (
                not full
                and isinstance(etype, str)
                and etype in REDACTED_TYPES
                and etype not in private
            )
            out.append(
                {
                    "nr": i,
                    "type": etype,
                    "time": ev.get("Time") if isinstance(ev, dict) else None,
                    "redacted": redacted,
                    "payload": ev if not redacted else None,
                }
            )
        return out

    def events(
        self, last: Optional[int] = None, from_nr: int = 0, full: bool = False
    ) -> list[dict]:
        """The game's event history as render-ready entries (see _render_events)."""
        return self._render_events(self.state(), last, from_nr, full)

    def diff(self) -> list[dict]:
        """Events since the last state/events/diff; updates the counter file."""
        p = self.profile
        p.require("gameId")
        summary = self.state()
        total = summary["nrEvents"]
        counter_path = p.log_dir / "last_event_count"
        stored = 0
        if counter_path.exists():
            try:
                stored = int(counter_path.read_text(encoding="utf-8").strip())
            except (ValueError, OSError):
                stored = 0
        stored = min(max(stored, 0), total)
        rendered = self._render_events(summary, None, stored, False)
        p.ensure_log_dir()
        counter_path.write_text(f"{total}\n", encoding="utf-8")
        return rendered

    # ------------------------------------------------------------------ chat

    def chat(self, body: str) -> Any:
        """Send an in-game chat message (to all: targetUserId -1)."""
        p = self.profile
        p.require("gameId", "userId")
        with self._session() as conn:
            return self._invoke_token(
                conn,
                "SendChatMessage",
                p.gameId,
                {"sourceUserId": p.userId, "targetUserId": -1, "body": body},
            )

    def gchat(self, body: str) -> Any:
        """Send a global (cross-game) chat message."""
        p = self.profile
        p.require("userId")
        with self._session() as conn:
            return self._invoke_token(
                conn, "SendGlobalChatMessage", {"sourceUserId": p.userId, "body": body}
            )

    # -------------------------------------------------------------- do / watch

    def do(self, target: str, event_json: str) -> Any:
        """Send a game event: do(RequestBid, '{"$type":"Bid","amount":3}').

        Client-side validation (target shape, event JSON) raises GameCallError
        with error_name None (CLI exit 1). Server rejections raise with the
        hub error name (CLI exit 2).
        """
        if not _TARGET_RE.fullmatch(target):
            raise GameCallError(
                f"invalid target {target!r} (expected a hub method like 'RequestBid')"
            )
        try:
            ev = json.loads(event_json)
        except json.JSONDecodeError as e:
            raise GameCallError(f"invalid event JSON: {e}") from e
        if not isinstance(ev, dict) or "$type" not in ev:
            raise GameCallError('event JSON must be an object with a "$type"')
        p = self.profile
        p.require("gameId")
        with self._session() as conn:
            return self._invoke_token(conn, target, p.gameId, ev)

    def watch(self, duration: float = 60.0, game_id: Optional[str] = None) -> list[tuple[str, list]]:
        """Stay connected for `duration` seconds, emitting events via on_event.

        Joins/reconnects the game when a gameId is known. Keep-alive:
        RequestHeartbeat every 15 s (client pings are rejected by the current
        server runtime). Returns the (target, arguments) pairs seen.
        Raises SignalRError when the connection is lost (exit 3 via the
        CLI contract).
        """
        p = self.profile
        seen: list[tuple[str, list]] = []
        with self._session() as conn:
            token = self._ensure_token(conn)
            gid = game_id if game_id is not None else p.gameId
            if gid is not None:
                try:
                    self._invoke_token(conn, "RequestJoinGame", gid, "", -1)
                except GameCallError as e:
                    if "NotInGame" not in (e.error_name or ""):
                        raise
                    # Already a player in this game: rejoin as a reconnect.
                    self._invoke_token(conn, "RequestReconnectGame", gid)
                p.gameId = gid
                p.save()
                token = self.profile.token  # the join's re-login may have replaced it
            deadline = time.monotonic() + duration
            last_beat = time.monotonic()
            while time.monotonic() < deadline:
                if time.monotonic() - last_beat >= 15.0:
                    try:
                        conn.invoke("RequestHeartbeat", token, enums.SCOPES["all"])
                        # merge the drain: a push may land during the busy-wait
                        for ev in conn.poll_events():
                            self._emit(ev, seen)
                    except SignalRError as e:
                        print(f"watch: connection lost — {e}", file=sys.stderr)
                        raise
                    last_beat = time.monotonic()
                try:
                    events = conn.poll(1.0)
                except SignalRError as e:
                    print(f"watch: connection lost — {e}", file=sys.stderr)
                    raise
                for ev in events:
                    self._emit(ev, seen)
        return seen

    def sync(self, duration: float = 10.0) -> int:
        """Short-lived keep-alive window: buffers chat, returns events seen.

        Sends one heartbeat at the start (duration <= 15 s) or every 15 s
        (duration > 15 s) — the server kills silent clients after ~30 s.
        Raises SignalRError when the connection is lost (exit 3 via the
        CLI contract).
        """
        p = self.profile
        n = 0
        with self._session() as conn:
            token = self._ensure_token(conn)
            if duration <= 15.0:
                try:
                    conn.invoke("RequestHeartbeat", token, enums.SCOPES["all"])
                    n += len(conn.poll_events())
                except SignalRError as e:
                    print(f"sync: connection lost — {e}", file=sys.stderr)
                    raise
            deadline = time.monotonic() + duration
            last_beat = time.monotonic()
            while time.monotonic() < deadline:
                if duration > 15.0 and time.monotonic() - last_beat >= 15.0:
                    try:
                        conn.invoke("RequestHeartbeat", token, enums.SCOPES["all"])
                        n += len(conn.poll_events())
                    except SignalRError as e:
                        print(f"sync: connection lost — {e}", file=sys.stderr)
                        raise
                    last_beat = time.monotonic()
                try:
                    n += len(conn.poll(1.0))
                except SignalRError as e:
                    print(f"sync: connection lost — {e}", file=sys.stderr)
                    raise
        return n
