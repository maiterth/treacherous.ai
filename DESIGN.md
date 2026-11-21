# treacherous.ai — Design Notes (first thoughts)

An AI-operable client for [treachery.online](https://github.com/ronaldossendrijver/treachery.online).
The goal: an agent (you, the AI) can connect to a treachery.online game server **exclusively
through the same public web endpoints a browser client uses**, obtain the game state and the
full event history, chat, and participate as a player (persona = the faction it joined with) —
fully, but **without cheating** (no reading the server's database, no accessing information a
legitimate client would not see).

Status: protocol fully pinned and live-verified (2026-11-21; re-verified
against the .NET 11 server — version 197). Sprints 1–9 complete
(2026-11-21 → 2026-12-03): the client/CLI (Sprint 1), the `stateview`
information firewall (Sprint 2), six faction role-playing agents (Sprints
3–8, each proven live — 1 AI vs 5 server bots, AI hosts), and the Mentat
advisor mode (Sprint 9, owner-played live run — see "The Mentat (advisor
mode)"). Final suites: 70/70 Python (`python3 -m unittest discover`) +
19/19 .NET (`dotnet test stateview.Tests/`). The per-sprint checklists with
evidence lived in `SPRINT_1.md` … `SPRINT_9.md` (removed at finalization;
git history).

Sprint 10 (merged to main) sanitized the agent instructions — the sheets and
skills were rewritten to name nothing of the agents' own (no character, no
places, no house by its in-universe name), with the character-sheet flow,
the impersonation-file convention, the standing rule verbatim, the 3-variant
consistency check and the probes. Sprint 11 (in flight) extends that template
to the 6 expansion seats (Grey 70, Purple 80, Brown 90, White 100, Pink 110,
Cyan 120 — server ordinals 70–120): 18 new sheets (6 seats × 3 variants),
the field guide's expansion section, docs alignment, the 3-variant
consistency check, and one probe per expansion house. Twelve houses now have
sheets — six core plus six expansion — plus the Mentat.

## Operating principles

1. **Turn-based CLI as the direct feedback loop.** One bash invocation = one turn:
   `state` → (the AI thinks) → `do <action>`. No daemon required:
   - The server is the authoritative source of game state (in memory, persisted to its DB).
   - The serialized game state (`GameState`) contains the **complete event history**
     (`GameState.Events == Game.History`), so "what happened" is always recoverable from a
     single `state` call. No long-lived process needed to stay in sync.
   - A short-lived connection per turn is the same pattern the browser client uses after a
     page refresh: `GetLoginInfo` → `RequestReconnectGame`.
2. **Optional `watch` mode** for live observation (long-lived connection streaming
   `HandleGameEvent` / chat to stdout). Useful while waiting for one's turn or observing
   opponents. All information it sees is information a normal client sees.
3. **Fair play.** The client may only use hub messages. The AI's *decision layer* must
   restrict itself to its own visible information (its faction, its hand — the "behind the
   shield" info the real client shows) and public game log information. The client itself
   does not enforce this (neither does the real client, which receives the full state string);
   the rule lives in the agent's prompt/policy.
4. **Python, stdlib-only.** No third-party dependencies (no pip in the base environment).
   A minimal RFC 6455 WebSocket client + the SignalR wire protocol in ~300 lines.
   Truly platform-agnostic: runs anywhere CPython 3.10+ runs.

## Environment / server facts (verified 2026-08-19, updated 2026-11-21)

- Server: ASP.NET Core .NET 10 (Kestrel), SignalR hub `GameHub` mapped at `/gameHub`.
  Local dev server (2026-11-21): started from the treachery.online repo with `make run`
  → `http://localhost:5000` **and** `https://localhost:5001` (launchSettings profile).
  - With both endpoints bound, `UseHttpsRedirection` redirects plain HTTP requests with
    `307 → https://localhost:5001/...`. The client should follow 3xx redirects on
    negotiate and support a TLS "insecure" mode (the local ASP.NET **dev certificate is
    not trusted**). An HTTP-only server (single `--urls`) does not redirect.
- SignalR options (`Server/Startup.cs`): `EnableDetailedErrors`, `MaximumReceiveMessageSize = 4 MB`,
  JSON protocol with `PayloadSerializerOptions.IncludeFields = true` (server side).
- Game version constant: `Game.LatestVersion = 197` (`Shared/Game.cs`, updated from 186
  in the 2026-11-21 server update) — required by `RequestLogin` (mismatch →
  `InvalidGameVersion`).
- Passwords: SHA-256 hex (lowercase) of the plaintext, client-side
  (`Client/Support.cs: GetHash`). The server only ever sees the hash.
  => **the client never needs the plaintext password; the config stores the hash.**
- Email sending is a no-op locally (`GameEndEmailUsername` empty in `Server/appsettings.json`),
  so `RequestCreateUser` succeeds without SMTP.
- `RequestCreateUser` auto-logs the new user in (returns a token).
- **Bot seats can be taken over by a human player** (owner-confirmed 2026-11-21;
  not yet live-verified by us): a running game with bot seats accepts a join on a
  specific seat (`RequestJoinGame` with an explicit `seat`), replacing the bot. So an
  AI player can enter the game the owner names — whoever hosts it (it need not be
  the owner's own game; e.g. a friend hosts and the owner asks the agent to take
  over a bot seat) — and play as any faction a bot holds (e.g. Black) — the CLI
  already supports this via `join <gameId> --seat N`. Sprint 3 verification can
  use this (with the owner's knowledge) instead of only hosting a fresh game.
  The owner directs the join, by the game's **name**: the agent matches the name
  in `games` (`--scope all`) to its printed `gameId`, then `join <gameId>` — or
  `join <gameId> --seat N` to take over a bot seat the owner names. If the name
  does not uniquely identify exactly one game, stop and confirm with the owner
  first — never guess. The agent never joins or mutates any other game on its
  own initiative; never observes other games — read-only `observe` of the game
  the owner names remains available.
- **Second Edition** (2026-11-21 server update): new rule set gated by the server
  config flag `EnableSecondEdition` (`appsettings.json`, **false** on the local dev
  server). When disabled, `EstablishPlayers`/rejoin with `Rule.SE_Core` in
  `InitialRules` is rejected (`InvalidGameEvent`), and loading a Second-Edition game
  state fails. New public movement event `AllyRidesMonster` (second-edition worm
  ride) and 12 new `Phase` entries (Phase enum now 136). The client is
  pass-through for all of this (no client-side rule logic); `enums.PHASES` is
  re-synced to 136 entries.
- `GameAdminUsername = "admin"` (used for admin endpoints — not needed for normal play).

## Wire protocol (SignalR over WebSocket) — RESOLVED (captured 2026-08-19; re-verified 2026-11-21)

Captured by running the working .NET 10 reference client (`reference/dotnet_client`)
through `tools/wire_capture_proxy.py`. This is the exact sequence the server accepts:

1. `POST /gameHub/negotiate?negotiateVersion=1` (body empty; the .NET client sends
   `Content-Length: 0`, `X-Requested-With: XMLHttpRequest`) →
   `{"negotiateVersion":1,"connectionId":"...","connectionToken":"...","availableTransports":[...]}`.
   The server only ever returns v1.
2. WebSocket upgrade — **URL variant depends on the server runtime version**:
   - .NET 10.0.11 (Aug 2026 capture): `GET /gameHub?id=<connectionId>` — the
     `connectionToken` in the URL breaks the lookup ("No Connection with that ID").
   - .NET 10.0.14 (verified 2026-11-21): `GET /gameHub?connectionToken=<token>` —
     `?id=<connectionId>` (with or without the token) now **404s**.
   The client tries the variants in order (fresh negotiate per attempt):
   **`id` first, then `connectionToken`** (pinned so the existing fake-server test,
   which asserts the `?id=` request line, stays green — 10.0.11 accepts attempt 1,
   10.0.14 404s it and accepts attempt 2, verified live). Headers: `Connection: Upgrade`,
   `Upgrade: websocket`, `Sec-WebSocket-Key`, `Sec-WebSocket-Version: 13`
   (`X-Requested-With: XMLHttpRequest` optional) → `101 Switching Protocols`.
3. **Framing: every JSON message is terminated by `0x1E` (record separator) inside the
   text frames.** A frame may carry multiple messages; split on `0x1E`.
4. Handshake / protocol selection (client → server, in order):
   a. `{"protocol":"json","version":1}` → server answers `{}`.
   b. `{"type":6}` (handshake request — sent even with negotiateVersion=1).
   c. Invocations may start immediately (the server answers them before the handshake
      is "finished").
5. Invocation (client → hub method):
   `{"type":1,"invocationId":"1","target":"CONNECT-NAME","arguments":[...]}`;
   the .NET client uses a plain incrementing string id (`"1"`, `"2"`, ...).
   → hub responds `{"type":3,"invocationId":"1","result":{...}}` or
   `{"type":3,"invocationId":"1","error":"..."}`.
   **Void-returning methods also get a completion** (`{"result":{"...VoidContents..."}}`)
   when an `invocationId` is sent — so always send one (verified with
   `SendChatMessage`, `RequestEstablishPlayers`, `RequestCloseGame`).
6. Hub → client calls (e.g. `HandleGameEvent`): `{"type":1,"target":"...","arguments":[...],"invocationId":"..."}`
   → the client **must ack** with `{"type":3,"invocationId":"..."}`.
7. Keep-alive (server .NET 10.0.14, verified live 2026-11-21; re-verified on the
   .NET 11 runtime after the 2026-11-21 repo update — 50 s `watch` held, 0 drops):
   - The **server** sends `{"type":6}` text frames every ~15 s while the
     connection is idle (its keep-alive; the client may ignore them).
   - The server enforces a **ClientTimeoutInterval (~30 s)**: if the *client*
     sends no hub message within ~30 s, the server closes with
     `{"type":7,"error":"...Client hasn't sent a message/ping within the
     configured ClientTimeoutInterval...","allowReconnect":true}` + WS close
     1000.
   - **Client-initiated `{"type":4}` pings are FATAL on this runtime** — the
     server's parser rejects them (`InvalidDataException: Missing required
     property 'target'`) and closes the connection. Never send them. (The
     10.0.11-era "client pings when idle" note from the August capture does
     NOT apply to 10.0.14.)
   - **WS-level pings (opcode 0x9) do NOT count** toward the client timeout
     (verified: 30 s of WS-ping-only traffic still got the connection
     killed).
   - What works for long-lived client modes: any real hub message, in
     particular `RequestHeartbeat` (the .NET game client sends it every 6 s
     via `IGameService.HeartbeatDelay = 6000`). The client's `watch` mode
     uses `RequestHeartbeat` every 15 s. Answering a *server* `{"type":4}`
     ping with a `{"type":4}` ping is still done (harmless; other runtimes
     may use it).
   - Closing: client sends `{"type":7}` (handshake response) as the "done"
     signal; the server answers `{"type":7}` and both sides do a clean WS
     close (1000). Sending `{"type":7}` EARLY makes the server close
     immediately — it is a terminate signal, not a keep-alive.
8. Finish: the .NET client sends `{"type":7}` (handshake response) right before closing;
   the server replies `{"type":7}` and both sides do a clean WS close (1000).
   (Sending type 7 before close is what the reference client does; it is not needed
   for the turn-based short-lived mode to work — invocations already succeed before it.)

### JSON casing — ASYMMETRIC (verified 2026-11-21)

- **SignalR protocol messages** (hub call arguments and results): **camelCase**
  properties, enums as **numbers** (no string-enum converter).
- **The game state string** (`GameInitInfo.gameState`, produced by
  `Utilities.Serialize` with plain `JsonSerializerOptions{IncludeFields=true}`):
  **PascalCase property names + private field names** (e.g. `_gameName`), enums as
  numbers, nulls for unset values. Top level: `{"Version":197,"_events":[...]}`.
  Plain `json.loads` suffices for new states (the Newtonsoft indicator only appears in
  old persisted states).
- **Event JSON sent to hub methods** (`do`): camelCase **public properties** + the
  `$type` discriminator (exact class name). Private fields are not visible to the
  protocol serializer, so events must be expressed through their public properties.
  Examples: `{"$type":"Bid","amount":3}`,
  `{"$type":"EstablishPlayers","settings":{"numberOfPlayers":2,"maximumTurns":10,
  "initialRules":[],"allowedFactionsInPlay":[10,20],"autoOpenEmptySeats":true,
  "asyncPlay":false},"seed":12345}`.

## Hub API (from `Shared/Model/IGameHub.cs` + server partials)

Auth:
- `Connect()` → `Result<ServerInfo{adminName, scheduledMaintenance}>` (no args).
- `RequestCreateUser(userName, sha256, email, playerName)` → `Result<LoginInfo>` (auto-login).
  userName 4–40 chars (lowercased), playerName 4–40 chars. Agent-created
  accounts are named after the character the account impersonates — the
  userName is the character slug, the playerName the character's own name
  as displayed (never a throwaway).
- `RequestLogin(197, userName, sha256)` → `Result<LoginInfo{userId, token, playerName, userName, email}>`
  (first arg = `Game.LatestVersion`; mismatch is rejected with `InvalidGameVersion`).
- `GetLoginInfo(userToken)` → `Result<LoginInfo>` (verify a token).

Presence / game list:
- `RequestHeartbeat(userToken, scope)` → `Result<ServerStatus{runningGames, ownGames, scheduledGames, recentlySeenUsers}>`
  with `scope ∈ {None=1, Active=2, All=3}`. **Use `All`** to see stale games (Active filters to
  games active within `ActiveGameThresholdMinutes` or games you are in).
  Client heartbeats every `IGameService.HeartbeatDelay` (6000 ms).

GameInfo (as listed in `ServerStatus`):
`{creatorId, gameId, hasPassword, name, maxPlayers, maxTurns, mainPhase, phase, turn,
nrOfBots, nrOfPlayers, factionsInPlay, ruleset, lastActivity, seatedPlayers{}, availableSeats[]}`.

Game join/leave:
- `RequestCreateGame(name, userToken, sha256GamePassword, stateData="", skin="")` → `Result<GameInitInfo>`.
  `sha256GamePassword` must mirror the .NET client's `HashGamePassword`:
  `IsNullOrEmpty ? "" : sha256hex` — the server column
  `PersistedGames.HashedPassword` is **NOT NULL** (sending null →
  `DbUpdateException`); an empty stored hash means "no password".
- `RequestJoinGame(userToken, gameId, sha256GamePassword, seat)` → `Result<GameInitInfo>`.
  Server checks: game password (if set; an empty stored hash = no password), seat open,
  not kicked; takes the seat; if you become
  the 1st seated player (or are the creator) you become host.
- `RequestObserveGame(userToken, gameId, sha256GamePassword)` → `Result<GameInitInfo>`
  (observers need the password only if `ObserversRequirePassword`).
- `RequestReconnectGame(userToken, gameId)` → `Result<GameInitInfo>` (requires being a participant).
- `RequestGameState(userToken, gameId)` → `Result<GameInitInfo>` (requires being a participant;
  read-only).
- `RequestLeaveGame(userToken, gameId)` → `Result<ServerStatus>`.

`GameInitInfo = {gameId, gameState (JSON string), gameName, participation}`.

Chat:
- `SendChatMessage(userToken, gameId, GameChatMessage)` (in-game).
- `SendGlobalChatMessage(userToken, GlobalChatMessage)`.

Game events: ~150 methods `RequestXxx(userToken, gameId, XxxEvent e)` (see IGameHub.cs).
Each `XxxEvent` is a `GameEvent` subclass; send it as `{"$type":"XxxEvent", ...camelCase fields}`.

Server → client events (real client, `Client/Client.cs RegisterHandlers`; argument
shapes verified live 2026-11-21):
- `HandleGameEvent(GameEvent, int eventNr)` — every executed game event (the game log);
  args `[eventJson, eventNr]`.
- `HandleChatMessage(GameChatMessage)` — args `[{"targetUserId","sourceUserId","body"}]`
  (camelCase; `targetUserId < 0` = to ALL). In-game chat is broadcast to the game group.
- `HandleGlobalChatMessage(GlobalChatMessage)` — args `[{"sourceUserId","body"}]`;
  broadcast to ALL connections (`Clients.All`).
- `HandleLoadGame(GameInitInfo)` — (re)send of full state (initial join, undo, reload).
- `HandleJoinGame(int userId, string playerName, int seat)` — args `[userId, playerName,
  seat]` (verified: `[3, "probe2", -1]`).
- `HandleRemoveUser(int userId, bool kicked)`,
  `HandleSetOrUnsetHost(int userId)`, `HandleAssignSeats(Dictionary<int,int>)`,
  `HandleObserveGame(int userId, string playerName)`, `HandleOpenOrCloseSeat(int[] seats)`.
- `HandleUpdateSettings(GameSettings)`, `HandleSetSkin(string)`, `HandleSetTimer(int)`,
  `HandleBotSpeed(int)`, `HandleUndo(int)`, `HandleRestoreRecentlyUndone`,
  `HandleDismissRecentlyUndone`.

**Pushes can be consumed during an `invoke()` busy-wait** (the read loop dispatches
whatever arrives while waiting for the completion — e.g. a joiner's own
`HandleJoinGame` push). The client must drain pending invocations after every call so
no push is lost.

## State model (what the AI gets)

- `GameState` (`Shared/Model/GameState.cs`, verified live 2026-11-21):
  `{"Version":197, "_events": [ ...full history... ]}` — and **nothing else**.
  It is an event-sourcing log: the current player view (hands, resources, ...) is
  derived by REPLAYING the events (the Sprint 2 `stateview` .NET tool does this;
  for Sprint 1 the raw events suffice). Each event is polymorphic with `$type`,
  PascalCase properties + private `_fields`, enums numeric. The
  `_gameName`/`_players`/`_factionsInPlay` snapshot fields exist only on
  `EstablishPlayers` events (not on all events).
  ⇒ The AI can reconstruct "what happened" from a single `state` call, and can diff
  consecutive states to see exactly what changed between its turns.
- **Current phase/turn are NOT in the state string** — they come from the
  `RequestHeartbeat` `GameInfo` entries (`phase` e.g. 30000=TradingFactions,
  `mainPhase` e.g. 20=Setup, `turn`).
- `Participation` (inside `GameInitInfo`, separate from the state string): who is in
  the game (players by id + name, `seatedPlayers {userIdStr: seat}`, observers,
  hosts, availableSeats, bots).
- The AI knows *itself* via `LoginInfo` (userId, token) + its seat from
  participation + best-effort faction from the last `FactionSelected` event at its
  seat (full faction bookkeeping = Sprint 2). In the random-assignment flow
  (no `PlayersChooseFactions` rule) there is no `FactionSelected` event, so the
  client's `myFaction` is `-` until stateview's seeded replay recovers it.

## Game setup and faction assignment (live-verified 2026-11-22)

`EstablishPlayers` ends with
`Game.Enter(Applicable(Rule.PlayersChooseFactions), Phase.SelectingFactions,
Game.AssignFactionsAndEnterFactionTrade)` (`Shared/Events/EstablishPlayers.cs`):

- **Default (rule 1011 not in `initialRules`)**: factions are **randomly
  assigned** from `AllowedFactionsInPlay` via `LoggedRandom(Seed)` and the game
  enters **TradingFactions (30000)** directly. The assignment is **not recorded
  as an event** (the `EstablishPlayers` `_players` snapshot is empty) — it is
  only recoverable by deterministic seeded replay (which is exactly what
  Sprint 2's stateview does via `Game.TryLoad`). The only player action in
  TradingFactions is `FactionTradeOffered`.
- **With `Rule.PlayersChooseFactions` (1011)**: the game enters
  **SelectingFactions (29000)**; each faction-less player sends
  `FactionSelected {"$type":"FactionSelected","initiatorPlayerName":<name>,
  "seat":<n>,"faction":<f>}`. Once all players have chosen, the **host must
  send `EndPhase {"$type":"EndPhase"}`** (field-less marker event) to advance
  to TradingFactions — the phase does not auto-advance.
- `EndPhase` is the host's phase-advance marker in setup: its
  `ExecuteConcreteEvent` switches on `CurrentPhase` (SelectingFactions →
  assign remaining factions + enter trade; TradingFactions → establish decks;
  …). It is host-only and the generic "keep the game moving" action when no
  player action is available.
- **Event `initiator` semantics**: `GameEvent.Initiator` is a client-supplied
  `Faction`; the server resolves the acting `Player` from it with **no check
  against the calling user** (the client must supply its own faction — the
  .NET client does). `FactionSelected` instead takes
  `initiatorPlayerName`/`seat`/`faction`.
- **Transient phase lag**: the heartbeat `GameInfo` phase can lag one read
  behind a phase-changing event (observed live after the host's `EndPhase`);
  re-read `state` before concluding.
- **Validation errors (v197)**: inapplicable events get descriptive
  `InvalidGameEvent` errors ("Event 'X plays Y' is not applicable",
  "Invalid target") — the NRE seen in Sprint 1 on the older server is gone.

## Agent turn loop ("how to play", Sprint 2)

Everything an agent needs to participate, using client tools only. The
**information firewall is `stateview`'s view**: play only on what the view for
your user shows; never read raw state/events for another player's private info,
and never write raw state under `players/`.

**Game rules on records (rulebook, 2026-11-22):** only the **Green house**
may keep written records — and that privilege covers the bidding *cards*. A
non-Green agent keeps **no persistent record of the game**: no transcript,
no event log, no watcher file. Perception is live only: the input stream and
the stateview view, both transient. (Faction-specific play, incl. the
Green house's card records, belongs to the later faction sprints — out of scope
for Sprint 2.)

**Goal directive (paste as /goal):**

> Join the local server (http://localhost:5000, --insecure) and play the game
> the owner names, by the game's name — whoever hosts it — as <FACTION>
> (profile <NAME>; the account is named after the character the
> agent impersonates — never a throwaway). Follow the
> turn loop in DESIGN.md "Agent turn loop". Match the game in the `games`
> listing to its gameId (`join <gameId>`; `join <gameId> --seat N` for a
> bot-seat takeover).
> If the name does not uniquely identify exactly one game, stop and confirm with the owner first — never guess. Never join or mutate any other game; never observe other games during the run — read-only `observe` of the game the owner
> names is fine. Keep no written record of the game (rulebook: only the Green may).

**The input stream (active, not polling):** `python3 tools/stream.py
<profile> [WINDOW_SECONDS]` (default 120 s) runs the client's watch loop for a
bounded window and prints every server push as one readable line (game events
with their key fields, chat pushes, connection errors). Run it in the
BACKGROUND — when the window completes, the harness delivers the stream and
the agent is resumed with all the input that arrived; no "when do I look
next". For urgent situations (it is my turn now) run a short foreground
window (10–20 s) instead.

**Turn loop:**

1. `register`/`login` → `games` → `create` (AI hosts) or `join`. In
   SelectingFactions, send `FactionSelected` (your seat + faction).
2. Start a background stream window (the active input channel).
3. When it may be your turn (the stream shows your phase, or a short
   foreground window confirms): dump the state to a **transient** working
   buffer (`state --dump $TMP/treacherous.ai/...` — never `players/`), run
   `dotnet run --project stateview -- <dir>/state.json
   --participation <dir>/participation.json --user <userId>`, read the view,
   then **delete the buffer**.
4. If the view's `legalActions` is non-empty and contains a player action,
   construct that event (use the hint's `fields` plus `advancedFields` for the
   `_xxxId` entity references — the protocol serializer sets private fields;
   for any ID field you do not set, copy its value from the most recent
   same-type event in the `log` rather than relying on the default — e.g.
   `Shipment._karmaCardId` defaults to `0` = a real card; send `-1`; for an
   unfamiliar type, copy the shape of the most recent same-type event from the
   view's `log`) and `do` it. Always set `initiator` to your own faction
   ordinal (the server resolves the acting player from it without checking the
   calling user). **Player actions before phase-advance actions.**
5. If `do` exits 2 (REJECTED): re-read the view (dump again); never
   blind-retry the same event. The rejection names the event and the reason —
   the state usually already moved (e.g. the auction resolved, or it is
   another faction's turn in the bid sequence).
6. If `legalActions` is empty, the game is waiting on another player/bot —
   wait on the next stream window (do not spin on `state`).

**Host duty:** the view's `legalActions` already contains the host's
phase-specific actions (EndPhase in most sub-phases; EstablishPlayers,
CardsDetermined, PerformSetup, PerformHmsPlacement in the setup phases). So
the host duty is simply "act on your legalActions"; when they are empty, wait.
Never send an action the view did not list as legal.

**Bid sequence (learned live, 2026-11-22):** sealed bidding cycles a fixed
faction sequence (Black→Blue→Red→Green→Yellow→Grey order observed); a faction
acts only when the sequence is on it (a premature bid/pass is REJECTED
"not applicable"). The round resolves when the sequence comes back to the
current high bidder (their pass wins the card; a losing bid is refunded).
Bots bid every ~2 s and act only when the sequence is on them — if the stream
goes quiet, check who is current in the sequence before assuming a stall.

**Ship & move sequence (learned live, 2026-11-22):** the ShipAndMove main
phase (first main phase of turns after the initial one) runs the same
fixed-`PlayerSequence` pattern: starting seat derived from the storm sector,
then seat order; each non-Orange faction in turn gets `Shipment` (a
`PassableGameEvent` — `{"$type":"Shipment","passed":true}` skips) → optionally
`BlueAccompanies` (if Blue may accompany and is not low-threshold) → `Move`
(also passable). `Shipment`/`Move` are only legal when the sequence is on you;
the host has no `EndPhase` in these sub-phases — the sequence advances itself.
Bots ship ~5 forces, then pass their move.

**Minimal generic play policy:** progress the phase (always send a legal
phase-advance action when it is yours); never blind-retry a rejected event;
bid to taste (one raise, then let the round run); chat sparingly (a few words
on notable offers); the goal is participation across the game, not optimal
play.

**Run artifacts:** none persistent (game rule). Transient working buffers in
`$TMP/treacherous.ai/` (the temp dir, `/tmp` if `$TMP` is unset) are deleted
after use. The Sprint 1 client buffers
received chat in `players/<profile>/log/chat.jsonl`; under the records rule
(only the Green house may keep records, and only bidding cards), a
non-Green agent must clear that file after each run (framing alternative —
gating the buffer by faction — left to the owner).

## Role-playing agents (Sprint 3, 2026-11-22)

Sprint 3 adds the **persona layer** on top of the Sprint 2 turn loop, using
OpenCode's own agent and skill facilities (no new harness code):

- **Agent = persona.** `.opencode/agents/<color>.md` (project-local; discovered
  from the working directory up to the project root). Frontmatter: `description`
  (one line), `mode: primary`, and permissions that **deny `webfetch`/`websearch`**
  (a persona run needs no web; everything else inherits the session's
  permissions). The Markdown **body is the agent's system prompt**: the
  persona-selection rule and the house traits (what the house's people
  represent), the house's advantages, the records spec, the start-of-game
  seat protocol, the impersonation-file convention, the standing rule, and
  the hard rules (fair play, firewall, no meta). The sheets deliberately name
  no character, place, or house by its in-universe name — the agent reads the game's
  own docs (the rulebook PDF(s) served by the server — under `/docs/` on the
  docs host (there is no HTML listing; fetch with `curl -skS` against the
  local dev server — the self-signed dev certificate is accepted — and with
  a plain TLS-verified `curl` against the hosted instance — then extract
  the text with `pdftotext` or pypdf)), the factions section names the house faction and the
  person that faction is represented by, and the agent generates its
  character sheet — the chosen character, the house it serves, the voice and
  posture — persists it in
  `players/<profile>/log/impersonation.md`, and honors that sheet at the start
  of every turn. Sprints 3–8 build one
  agent per core house: `green` (3), `blue` (4), `red` (5), `yellow` (6),
  `orange` (7), `black` (8); Sprint 9 adds `mentat`
  (advisor, not a player).
- **Skill = shared procedure.** `.opencode/skills/play-treachery/` (ID
  `play-treachery`): `SKILL.md` carries the turn loop (stream window →
  `state --dump $TMP/treacherous.ai/...` → `dotnet run --project stateview -- ... --user
  <id>` → pick a `legalAction` → `do` → on rejection re-read, never
  blind-retry; host duty; bid and ship/move sequence notes), the exact tool
  invocation lines, the chat policy, the records rule, and the fair-play
  rules. `references/factions.md` is the **12-house field guide** (ordinal,
  server color, traits, advantages, verified digital event types, play
  notes); `references/goal-template.md` is the /goal wording for a persona
  run and the Sprint 9 advisor template.
- **Run pattern:** a goal directive (see `references/goal-template.md`) is
  given to a session running the faction's agent
  (`opencode run --agent <slug> --model <m> --auto "<goal>"`); the agent
  creates or joins the game, secures its seat (SelectingFactions →
  FactionSelected if free → FactionTradeOffered in TradingFactions, accepting
  trades toward the house it wants → fallback to the assigned house as its
  leader, no retry loop), and plays to win with
  the house's advantages. The reference client remains the **display oracle**:
  the agent never acts on, or reveals, more than the reference UI would show
  its seat.

House table (server colors **canonical** per owner, 2026-11-22; ordinals =
the `Faction` enum; the skin/art tables and the reference client are the
oracle for every other name):

| Ordinal | Color | Status |
|---|---|---|
| 10 | Yellow | core — Sprint 6 |
| 20 | Green | core — Sprint 3 |
| 30 | Black | core — Sprint 8 |
| 40 | Red | core — Sprint 5 |
| 50 | Orange | core — Sprint 7 |
| 60 | Blue | core — Sprint 4 |
| 70 | Grey | expansion — Sprint 11 |
| 80 | Purple | expansion — Sprint 11 |
| 90 | Brown | expansion — Sprint 11 |
| 100 | White | expansion — Sprint 11 |
| 110 | Pink | expansion — Sprint 11 |
| 120 | Cyan | expansion — Sprint 11 |

The server colors are **canonical** (owner, 2026-11-22); ordinals = the
`Faction` enum. Characters, places, and house names are **never** recorded
in this repo — the game's own material (the skin/art tables, the reference
client, the stateview) is the oracle; the agent chooses each house's
associated leader at run time.

**Records rule (the one persistent game artifact):** only the Green house
may keep records, and only of **bidding cards** —
`players/<profile>/records/bids.jsonl`, one line per bidding card
(`{"turn": n, "cardId": n, "name": "...", "price": n, "winner": "Green"}`).
That file is the only persistent game artifact any agent may create (git-
ignored under `players/`). All other agents keep **no** records and clear
`players/<profile>/log/chat.jsonl` after each run. The persona record —
`players/<profile>/log/impersonation.md` — is a separate, player-tweakable
convention, not a game artifact; it is persistent, never pushed, and honored
at the start of every turn (it records the chosen persona — the chosen character
and the house it serves). Standing rule (verbatim): "Replace place and
character names as they appear in this instance of the game."

### Persona notes (per sprint)

**Blue (Sprint 4):** the house's edge is the
*prediction* — a secret win condition made in the `BluePredicting` phase of
Setup (`BluePrediction {"ToWin": <faction>, "Turn": <n>}`). Verified live
(run 712a926a): the event **type is public, the payload is private to Blue** —
`predictedFaction` / `predictedTurn` appear in the Blue view (with the
un-redacted log entry), while a non-Blue / observer view shows only
`{"type": "BluePrediction", "redacted": true}`. The agent tracks the
prediction at every Mentat Pause ("is it on track?") and never names the
predicted faction or turn in chat. `Voice` is a **basic** rule (no advanced
gate in `MayUseVoice`) — legal whenever a battle the house is involved in is
pending; the `BlueAccompanies` choice is presented unconditionally (the
`BlueAccompanies{Setup,OrangeShip,NonOrangeShip}` phases are in the basic
flow — under basic it is effectively always a decline, since there are no
advisors to accompany), while the advisor effect, the charity auto-claim, and
Karama-worthlessness are advanced rules (off under the basic ruleset; the
run's applicable rules are recorded in the sprint evidence).

**Red (Sprint 5):** the house's edge is *wealth
through others' ambition* — whenever another house pays spice for a Treachery
Card, it pays **the house** instead of the Spice Bank (income every turn anyone
bids; it may not discount prices). Its instrument of leverage is
`RedBidSupport` (private to 40): declare, per house, how much of its spice
supports its bids (`{"Amounts": Dictionary<Faction, int>}` →
`PermittedUseOfRedSpice`). Verified from the server source: legal only in the
`Phase.Bidding` / `Phase.BlackMarketBidding` phases **and only under house
rule 1012 (`RedSupportingNonAllyBids`)** — the host must include 1012 in
`InitialRules` at `EstablishPlayers` (without it the event never appears in
`legalActions`); the amounts are private — the public ceremony names the
favored house, never the amount. Its flaw is *complacency*: the role sheet
mandates a threat assessment at every Mentat Pause (which house is closest to
3 strongholds, does the income still flow). Red starts with **all 20 forces
in reserve** (the only house starting empty on the world) → ship in early. The
starred forces (worth two, except one against the Yellow house) and the
free Karama revival are advanced rules (off under the basic ruleset;
applicability recorded per run).

**Yellow (Sprint 6):** the house's edge is *poverty + the planet* — 3
starting spice (the poorest start), so early bidding is passing (correct
play, not a stall), and the advantages are movement, not wealth: the free
3-force revival (the best), the free spawn shipment (any reserves, free, from
the far side of the world), the two-territory move, and the worm (forces in
a worm territory are not devoured; the worm-drive card drives it — advanced for storm
cards / chosen-worm placement / halved storm losses). The **special win
condition** (verified in
`Game_Contemplate.CheckSpecialWinConditions`): at the end of the last turn,
if no faction has won, and the Yellow house (or no one) hold the two
strongholds the condition designates, and **neither Black, Green nor Red
occupies the third** — the Yellow house (and any allies) win. The strongholds'
*occupancy* is a **public board fact** (forces on named territories — every
player sees the board), so the per-pause tracker is chat-legal; what stays
private is the strongholds' strategy detail and the storm cards (advanced). The
endgame is **dual-goal**: a normal win (3 strongholds at the Mentat Pause)
or the special — both tracked every turn. A battle loss wipes the **whole
garrison** of the territory, not just the committed forces (verified live,
game `5a1e72aa`: the Yellow house committed 1 force with a leader and still
lost the whole territory) — commit minimally, but know the garrison is on
the line. Verified live (Sprint 6 run, game `5a1e72aa`, 2026-11-24):
`PerformYellowSetup`, the free 3-force revival (to reserves — the Yellow
house's
revival cannot be placed on the planet; the on-planet attempt was REJECTED),
the free spawn shipment (13 reserves, homeworld loc 89 → the refuge,
loc 0), a two-step move (loc 38 → 35; one territory boundary, t17 → t16 —
standard range, not the two-territory advantage), the stronghold tracker line
at turn 1's Mentat Pause, and the poverty pass (all six turn-1 bidding
rounds).

**Orange (Sprint 7):** the house's edge is the
*shipment monopoly* — every off-planet shipment pays the **house** (not the
Spice Bank) at the house's rate; the house's own cross-board and return
shipments cost **half price**. The three shipment types (off-planet,
site-to-site, return) are the instrument; the **Karama shipment-stop**
(advanced, rule 20) and the **out-of-turn ship** (advanced,
`OrangeDetermineShipment`) are off under the basic ruleset (applicability
recorded per run). The **prevention win** (verified in `Game_Contemplate`,
`OrangeSpecial`): if the game reaches end-of-play with **no house at 3
strongholds** and the house is in play, the house wins automatically (if
Orange is absent, the Yellow house wins instead) — so the per-pause tracker is
**every house's stronghold count out of 3**, and a house at 3 means the
prevention is over. Battle doctrine: the house has the weakest revival —
avoid every voluntary battle; but a pending battle **cannot be retired
from**: the `Battle` event has no pass option (unlike `Move`/`Shipment`),
phase progression is blocked while a battle is pending, and a defeat wipes
the whole garrison — so a forced defense (the enemy ships into your
stronghold; the defender declares and fights) is the one loss the house
cannot avoid. Verified live (Sprint 7 run, game `df023130`, 2026-11-24):
two cross-board site-to-site shipments (type 2, 3 forces, loc 6 ↔ 42),
monopoly income 5 → 13 (+8 on Green's and Black's off-planet ships), the
half-price rate, the prevention tracker at both Mentat Pauses, natural
completion (Green 3/3 at turn 2 — the prevention never triggered), and the
forced-defense loss (5 forces + navigator 1021 vs 2 + a heavy weapon).

**Black (Sprint 8):** the edge is the
*treachery hoard + the traitor hand*. Hoard: **2 starting cards** and a
**free extra card** on every purchase (the hand can never exceed **8**; at
8 the house must pass). Traitors: at the start the Black house keeps **all 4
dealt traitor cards** and may reveal any rival's leader as a traitor in
battle — instant win, nothing lost, the traitor's value collected as
spice. The **mulligan** (`Phase.BlackMulligan` → `MulliganPerformed`,
private to Black) re-rolls the traitor hand when ≥2 of the Black house's
own leaders were dealt — but it is **gated on house rule 106**
(`Rule.BlackMulligan`: `Game_Setup.cs:104` adds the phase only when the
rule is applicable and Black is in play; 106 is `RuleGroup.House`, never
auto-added), so a core-6 basic game never enters the phase — the Sprint 8
run's mulligan bar was unachievable under the goal-specified ruleset, and
Run III added 106 (disclosed deviation, SPRINT_8 Batch C). The **black
market** (`BlackMarketBid`, sealed) requires White in play + rule 501 →
never legal in core-6. Captured leaders (the captured-leader store) and Karama
are advanced. Verified live (Sprint 8 run, game `3a3d3267`, 2026-11-24):
the mulligan performed (hand [50,30,30,50] → [30,10,20,60]) then
deliberately passed, the traitor reveal at the deep hold (Yellow house
leader 1016, value 7 — instant `BattleConcluded` win, +7 spice, garrison intact),
the 2 → 4 hand economy, and the 8-card-cap passes as squeeze choices;
traitor identities never in chat (4 messages, the house's voice).

## The Mentat (advisor mode, Sprint 9)

Sprints 3–8 put the agent **in the seat**; Sprint 9 inverts the
arrangement: the **human is the player** (their own account is the seat) and
the agent is the **Mentat** — the living advisor who presents and executes,
never decides.

- **Agent**: `.opencode/agents/mentat.md` — the Mentat role sheet (formal,
  emotionless register to the superior — "my lord"/"my lady"; confidence
  labels; **Prime Computations** for high-confidence conclusions with a
  checkable basis; never decides for the superior: "it recommends, it warns,
  it obeys"). The Mentat is the mentat of the superior's house — the house
  recorded in the impersonation file — and follows that house's persona:
  its register, voice and posture, one level more formal.
- **Skill**: `.opencode/skills/mentat-advisor/` (ID `mentat-advisor`) — the
  advisor loop on top of `play-treachery` (which provides the tool
  mechanics, the turn loop, and the faction field guide): (1) run-start
  confirmation (profile/seat, home faction — the house the superior's persona
  serves, recorded in the impersonation file — chat register,
  pre-authorization list) + the seat protocol with human approval; (2) watch (stream window →
  state dump → stateview **for the human's userId** → delete buffer; "I am
  computing"); (3) **present** — assessment (what changed, threats,
  opportunities, confidence notes) + options (every `legalAction` from the
  view as a labeled course A/B/C with recommended field values, a one-line
  recommendation, and the risk; pass/EndPhase included) + draft chat (flagged
  "for your approval"); (4) **act** — the human picks (the `question` tool;
  "your recommendation" selects the recommended course); rejection → re-read
  the view, present the new situation, never blind-retry; (5) **Mentat
  Pause** — at every turn end, the full turn account (what happened, the
  board, each rival's stronghold count and strength, the house's position,
  the next turn's leading courses); (6) fair play.
- **Pre-authorization list** (confirmed at run start, revocable): the game
  must not stall because the human is away. Default: pure information
  gathering + phase progression only (`EndPhase` — never a strategic
  choice); extended: + routine shipments and passes during ship & move;
  none: every action confirmed. Every pre-authorized action is reported after the fact.
  (Post-run amendment, Sprint 9 close-out: a bid, **including a pass**, is
  never pre-authorized — the iron rule is to act only on the human's
  explicit approval of a specific action.)
- **Firewall note**: the Mentat shows the human **exactly the human's seat's
  view** — own-faction private information included (the human IS the seat),
  **nothing more** (the stateview firewall applies; the firewall is between
  houses, not between the Mentat and its master). In-game chat is composed
  only from the view, in the confirmed register (house / advisor / silent),
  and only after approval (or pre-authorization + report). No persistent
  records; dumps transient.
- **Run pattern**: `opencode run --agent mentat ... "<advisory goal>"` with
  the human present in the session (the advisory loop needs the human's
  choices; the `question` tool is the interaction channel).
- **Live run (Sprint 9 close-out, 2026-12-03):** the owner played
  Green against 5 server bots; the run was closed by the owner in
  turn 3 with the house in a lost position (recorded without spin — the
  conclusion was a host abort, not a winner declaration). The session audit
  found two consent violations in turn 1 (a pass at an assumed ceiling; a
  shipment on a delegated-decision inference) and one fair-play lapse (a
  hidden opponent battle plan read from a raw state dump, corrected by
  re-presentation); all three were recorded and corrected in-session and are
  the source of the standing duties above — from turn 2 to the close the
  iron rule held without a break. Standing rules grown from the run: price
  the garrison, not the dial (a battle loss wipes the whole location);
  against the Black house the question is *which* leader to risk (a traitor call
  kills the dialed leader — a public corpse the caller collects at zero
  cost); a pending deal is risk, not funding (a central assumption gets a
  fallback, not a footnote); attribute battles correctly (a forced
  sequence, not a chosen attack — the Black house was first in storm order);
  waiting is not idling (while a decision is pending, housekeeping moves and
  the decision is presented once, not re-presented).

## stateview (Sprint 2, live-verified 2026-11-22)

A .NET console tool (`stateview/`, `net11.0`; test suite in `stateview.Tests/`,
MSTest — 16 tests) that takes a dumped `state.json` + `participation.json` + a
user id and emits a per-user JSON **view** — the agent's information firewall.
CLI: `dotnet run --project stateview -- STATE --participation PART
[--user ID]` (exit 0 = view on stdout — also for an unreplayable state, which
yields a partial/empty view with `diagnostic`; 1 = file/parse error;
2 = bad usage).

**Design principle (the oracle is the reference client):** the server sends
every connection (player and observer) the *complete* state string — full
event history incl. private payloads (a "trust the client" protocol; the real
.NET client receives the same data and hides it in the UI). Fair play is
enforced at the display layer: stateview must never show user X more than the
reference client's UI shows user X. The **current state** (board, the captured-leader store,
cards, positions, legal actions) is as complete as the UI shows it; the
**log** is a public narrative (what happened, in the words the UI says) — not
a data-mining source. Bids are public when placed (the UI shows the current
high bid); plans, sealed picks and hidden cards are not.

**Replay:** `Game.TryLoad` (Shared deserialization) replays the full event log
into a `Game`; participation (seats, host, observers) is merged from the dump.
Works on live in-progress states, on pre-start states (the Sprint 1
`GetApplicableEvents` NRE is contained — partial view + a `diagnostic`
field, no crash), and on **older game versions**: the owner's v186 game
replayed cleanly under the v197 Shared code (324 events; view phase/turn
consistent with the heartbeat `GameInfo`).

**View schema (final):**

- Top level: `phase`/`phaseName`, `mainPhase`/`mainPhaseName`, `turn`,
  `version` (from the replayed game — no heartbeat needed).
- `me` — the user's private section: `faction`, `seat`, `resources`,
  `treacheryCards`, `leaders`, `traitors`, `knownCards`, Blue/Grey/White
  private mechanics, `homeWorlds` (locationId/world/thresholds/resourceAmount,
  projected to plain data), `forcesInLocations` (locationId/faction/amounts,
  projected), and — during the Bidding main phase — `cardOnAuction` /
  `cardOnAuctionNumber`: the top card on the auction, **only** in
  `Phase.Bidding`/`Phase.BlackMarketBidding` and **only** for a viewer with
  bidding prescience (`Game.HasBiddingPrescience`: Green or a shared Green
  ally, a house occupying a <City>, or a public White auction) — matching
  the reference client's `BiddingPanel` `CardIsVisible` display oracle; the
  next card on the pile stays hidden in the inter-round phases (Sprint 3
  fixes, 2026-11-22/23 — the auction card was previously visible to no one:
  a gap for the Green house's bidding prescience, and the first version of the
  fix over-exposed it in `WaitingForNextBiddingRound`), and — during the
  ShipAndMove main phase — `resourceDeckTopCard`: the top card of the Spice
  Deck, **only** for a viewer with `Game.HasResourceDeckPrescience` (display
  oracle: `CardPiles.razor`/`PlayerPanel.razor`; Sprint 3 review-delta fix);
  the deck count is public (`board.piles.resourceDeck`). A user in `SeatedPlayers` but not yet seated (seat < 0) is still
  treated as a player (they see their own legal actions, e.g. a pre-start
  host sees `EstablishPlayers`); a non-participant gets
  `{"userId", "observer": true}` plus a `note` (observer view, public-only
  `me`).
- `players` — public-only per player (seat, faction, name, userId, resources (spice),
  ally, tech tokens, home worlds, kills, forces in locations).
- `board` — the full public board (viewer-independent; identical for players
  and observers): `stormSector`, `locations[]` (visible/undeployed locations
  only: locationId, sector, territory, neighbours, isHomeworld/isStronghold/
  isProtectedFromStorm, storm, resources (spice on the location — public;
  display oracle: `Client/MapComponents/ResourcesOnPlanet.razor`; Sprint 9
  close-out), homeworldOf + occupier for homeworlds, and the
  forces in each), `leaders[]` (alive leaders on the board + public corpses;
  face-down dead leaders stay hidden), `piles` (public card-pile counts).
  Reads the same Shared `Map`/`Game` objects the reference client renders —
  the map is not rebuilt, only projected to plain data.
- `legalActions` — exactly `Game.GetApplicableEvents(player, isHost)` (host
  resolved from the viewing user, mirroring the server's `ProcessGameEvent`);
  each entry carries `fields` (camelCase public settable properties) and
  `advancedFields` (serializer-settable private fields with exact names, e.g.
  `_toId`, `_karmaCardId`, `_cardId` — the protocol resolver sets these, so
  the hints must mirror it; `[JsonIgnore]` public properties are NOT
  settable from JSON and are excluded).
- `log` — the event history with private-payload types redacted per the
  viewer's faction to `{nr, type, time, redacted: true}` (the redaction list
  is kept in sync with the Sprint 1 Python client, full-set parity tested;
  per-faction carve-outs — Green sees its karma prescience, Blue its
  predictions, Grey its card picks, White its auction events, Black its
  secret-auction bids, Red its bid support; observers are always redacted).
  `Battle` is redacted for everyone (the plan is secret until the battle
  resolves — the UI shows only "X finalize their battle plan"; the public
  outcome stays in `BattleConcluded` + the current state). A few fields are
  stripped from non-redacted payloads where the UI names them not:
  `BattleConcluded._newTraitorId`/`_traitorToReplaceId` (the new traitor's
  identity), `Bid._karmaCardId`/`Shipment._karmaCardId` (the use of karma is
  announced, the specific instance is not), `AutomationConfigured`'s private
  rule details (thresholds, winning faction).
- `chat` — the buffered `chat.jsonl` (optional input), `diagnostic`/`note`
  for degradation cases.

**`GetApplicableEvents` quirks (live, 2026-11-22):**

- `isHost` is resolved from the *viewing user* (`Game.IsHost(user.Id)`), not
  from seated players — a pre-start host with seat −1 must still see the
  host actions (`EstablishPlayers`).
- The bid/ship-and-move sequences gate per-faction actions: `Bid` is legal
  iff `player == BidSequence.CurrentPlayer`; `Shipment`/`Move` iff
  `player == ShipmentAndMoveSequence.CurrentPlayer`. The host has no
  `EndPhase` in the sequence sub-phases.
- Event ID fields are int with default `0`, which can be a real entity
  (card 0, location 0): the server validates against the default, so send
  explicit `-1`/empty values (the server's own event payloads always carry
  them — copy the shape from the `log`).

**Bot scheduler (live, 2026-11-22):** bot actions are scheduled only *after*
an event (`ScheduleBotEvent`); per-action delays at BotsSpeed 1 (bid ~2 s,
resurrection/charity ~3 s, shipment/move/battle ~10 s, default ~6.4 s);
priorities run high→low (Bid low, Revival mid). Stall recovery
(`NudgeBotsIfStalledAsync`, 12 s timeout) requires the game status to be
`WaitingForMe(bot)` — a Resurrection subphase with no applicable revival was
never nudged (observed ~13-min gap) and had to be advanced by the host
(`EndPhase`). Bots never end phases while a human host is present, so the
host's `EndPhase` is always the reliable advance mechanism.

**Stream limitation (live):** `tools/stream.py` windows receive pushes only
after their connection has joined the game group — an event that fires in
the first seconds (a bot's immediate reaction to the agent's own action) can
be missed; the turn loop's state dump after each window catches up. Chat has
the same live-connection constraint as Sprint 1.

## Client architecture (planned)

```
treacherous.ai/
  README.md               purpose, quick start, fair-play rules
  DESIGN.md               this file
  pyproject.toml          metadata; stdlib-only; `treacherous-ai` console script
  treacherous_ai/
    __init__.py
    __main__.py           python3 -m treacherous_ai
    config.py             config.json: {url, userName, passwordHash, gameId}
    protocol/
      websocket.py        minimal RFC 6455 client (socket, TLS, masking, continuation, ping/pong)
      signalr.py          negotiate + connect (auto-try URL variants), handshake, invoke,
                          completion/ping/server-invocation handling, keep-alive
    client.py             TreacheryClient: high-level API used by the CLI and by future AI code
    cli.py                argparse subcommands (turn-based) + watch mode
  tests/
    test_framing.py       unit tests for WS framing + SignalR framing vs an in-process server
  reference/
    dotnet_client/        minimal reference .NET SignalR client (works; used for wire debugging)
```

As built, the tree gains `treacherous_ai/enums.py` (mirror of the server enums) and the
test files named in the Sprint 1 contract (removed at finalization; git
history); the CLI gains `verify`, `reconnect`, `close`, `diff`,
`sync`, and the `--profile`/`--insecure`/`--json` globals (see README "Quick start" for
the final command set).

CLI sketch (each command is one turn; all print machine-readable results to stdout):

```
treacherous-ai register --player-name P --email E [--password W]   # store hash in config
treacherous-ai login                                                # verify, store token info
treacherous-ai games [--scope all|active]                           # list games
treacherous-ai join GAME_ID [--seat N] [--password P]
treacherous-ai create NAME [--password P]
treacherous-ai observe GAME_ID [--password P]
treacherous-ai state [GAME_ID] [--json]                             # summary + optionally full state
treacherous-ai events [GAME_ID] [--last N] [--from N]               # the log: what happened
treacherous-ai chat MSG | gchat MSG
treacherous-ai do TARGET '<event-json>'                             # generic: any Request* game event
treacherous-ai leave [GAME_ID]
treacherous-ai watch [GAME_ID]                                      # long-lived: stream events+chat to stdout
treacherous-ai set-url URL
```

`do` example (event schemas, Sprint 2):
`treacherous-ai do RequestBid '{"$type":"Bid","amount":3}"` — client injects `userToken, gameId`.

## Design decisions (Sprint 1, recorded 2026-11-21)

- **Chat between short-lived invocations**: each CLI command is a fresh connection, so
  chat received between invocations is captured by a `watch` window that the harness runs
  while the agent "thinks" (in-game chat is broadcast to the *game group*, so only a
  connection that has joined the game — i.e. `watch` — receives it; `sync` does not join
  and only sees global chat, which is broadcast to all connections). Buffered chat is
  appended to
  `players/<name>/log/chat.jsonl` as `{"time", "kind": "game"|"global", "message": {...}}`
  lines; `events`/`state` output includes the buffered chat alongside game events.
  Chat is NOT part of the game state. **Limitation** (inherent to the hub's
  broadcast model — the server does not persist chat, and the browser client
  loses it the same way): chat is only captured while the client is connected,
  i.e. inside `sync`/`watch` windows and any other running command. The harness
  runs `watch` in the background during "thinking time" so no chat is missed
  between turns.
- **`events` redaction (v1)**: private-payload event types are shown name-only by
  default (`--full` shows everything). The list covers traitors/secret leader-copies, hidden
  cards, Blue/Grey/White private mechanics, karma, diplomacy and audits; a player's
  OWN faction's private types are NOT redacted (per-faction carve-out, e.g. Blue
  sees its predictions). Over-redaction is safe for fair play; Sprint 2's `stateview`
  replaces this with precise per-player rules.
- **`state` output**: a public summary (game name, version, nrEvents, phase/turn from
  the heartbeat `GameInfo`, mySeat from participation, best-effort myFaction) by
  default; the full parsed state goes to a file via `state --raw-out FILE` only when
  the path is OUTSIDE `players/` (the raw state is never written to a profile folder —
  it contains every player's hidden information).
- **Token reuse**: the user token is stable per user across connections (verified
  live), so the profile stores it and reuses it. Caveat: the server keeps tokens in an
  in-memory store (`UsersByUserToken`, 90-day max), so a server restart invalidates
  every stored token — and the hub reports *stale/unknown* tokens as `UserNotFound`
  (ordinal 1, from `AreValid`; `UserTokenNotFound` is only emitted for a null token,
  which this client never sends). When a token-bearing call fails with
  `UserNotFound` or `UserTokenNotFound` and the profile has credentials, the client
  re-logs-in once and retries the call.
- **`do` contract**: `do TARGET '<event-json>'` requires `TARGET` to match
  `Request[A-Z][A-Za-z0-9]*` and the JSON to carry `$type`; the client injects
  `(userToken, gameId, event)`. Server rejection → exit code 2 with the server's
  error name + `errorDetails` (the turn's feedback loop).
- **watch/sync keep-alive**: `RequestHeartbeat` every 15 s (see Wire protocol item 7 —
  client pings are fatal on the 10.0.14 runtime).

## Per-instance privacy

Each harness instance of the client runs under its own **profile**: a folder
`players/<name>/` at the repo root holding `config.json` (identity + server
settings + token) and `log/` (chat buffer, event counter). The whole folder is
git-ignored (`.gitignore: players/`) and created with mode `0700`. The
profile is named after the character the profile plays — the slug of the
settled character's own name — never after the house color (the agent reads
the game's docs, identifies the house leader, and names its profile after
that character; the character sheet persists at
`players/<profile>/log/impersonation.md`). The agent-created account is
named after the same character — its userName is the character slug, its
playerName the character's own name as displayed.

Hard rules:
- **No plaintext passwords, ever.** Only the SHA-256 hex hash is stored — the
  server never sees the plaintext either (it validates the hash).
- **No raw game state in a profile folder, ever.** The serialized state
  contains every player's hidden information; it lives in memory only. The
  only state-derived artifacts persisted are small counters/summaries
  (`log/last_event_count`, chat lines). `state --raw-out FILE` refuses any
  path under `players/`.
- **Chat logs contain only what a legitimate client received** (the
  `HandleChatMessage`/`HandleGlobalChatMessage` pushes) — nothing more.

## Open questions / next steps (the "details")

1. ~~The .NET 10 WebSocket URL mystery~~ **RESOLVED (2026-08-19; re-verified 2026-11-21)** —
   the accepted URL variant is **server-runtime-version dependent** (see "Wire protocol"
   section): .NET 10.0.11 took `?id=<connectionId>` only; .NET 10.0.14 takes
   `?connectionToken=<token>` only (`?id=` now 404s). The client tries the variants in
   order (fresh negotiate per attempt): **`id` first, then `connectionToken`** — pinned
   so the existing fake-server test (which asserts the `?id=` request line) stays green;
   10.0.11 accepts attempt 1, 10.0.14 404s it and accepts attempt 2 (verified live).
2. ~~`IGameService.HeartbeatDelay`~~ **RESOLVED** (2026-11-21): `6000` ms
   (`Client/IGameService.HeartbeatDelay = 6000`); the .NET client re-fires
   `RequestHeartbeat` every 6 s. Our `watch` mode sends it every 15 s as its
   keep-alive (required — see Wire protocol item 7: the server kills silent
   clients after ~30 s and rejects client pings).
3. ~~`invocationId` on void-returning invocations~~ **RESOLVED** (2026-11-21): the server
   sends a completion for a void call *if an `invocationId` is sent* (verified with
   `SendChatMessage`, `RequestEstablishPlayers`, `RequestCloseGame`). Always send one.
4. ~~`GameState` serialization~~ **RESOLVED** (2026-11-21, live): the state string is
   plain System.Text.Json — top level `{"Version":197,"_events":[...]}`, PascalCase
   properties + private `_fields`, enums as numbers. `json.loads` suffices for new states
   (the Newtonsoft indicator is only a concern for old persisted states; `FixGameStateString`
   handles the conversion server-side). See "JSON casing" section.
5. ~~`GameChatMessage` / `GlobalChatMessage` shapes~~ **RESOLVED** (2026-11-21, live):
   in-game `{"targetUserId","sourceUserId","body"}` (`targetUserId < 0` = to all),
   global `{"sourceUserId","body"}`; both delivered as hub→client pushes
   (`HandleChatMessage` to the game group, `HandleGlobalChatMessage` to all connections).
   See "Server → client events" section.
6. ~~Event schemas for `do`~~ **RESOLVED (Sprint 2, 2026-11-22)**: `stateview`
   emits per-action field hints (reflection over the C# event types —
   `fields` + `advancedFields` in the view's `legalActions`), so no Python
   schema map is needed; the CLI accepts raw JSON (`do RequestXxx '{...}'`),
   validated by the server (exit 2 + the reason is the feedback loop).
7. ~~Client keep-alive timing~~ **RESOLVED** (2026-11-21, live): see "Wire protocol"
   item 7 — the 10.0.14 server keep-alives the connection itself (`{"type":6}` every
   ~15 s), enforces a ~30 s ClientTimeoutInterval on client traffic, and REJECTS
   client `{"type":4}` pings (connection killed); WS-level pings don't count either.
   Long-lived client modes must send a real hub message (`RequestHeartbeat`, every
   15 s in `watch`); answering server pings is kept for other runtimes.
8. ~~Concurrency: two connections of the same user~~ **RESOLVED** (2026-11-21, live
   probe with a throwaway game): the user token is **stable per user across
   connections** (a second login returns the same token), both connections stay
   functional, and the in-game seat follows the most recent join (the old seat is
   released, pushing `HandleRemoveUser [userId, True]` to the new connection). No
   hub-level kick of the old connection. The `reconnect` command can rely on this,
   and a saved `profile.token` is reusable across short-lived CLI invocations
   (stale tokens are auto-refreshed via re-login — see "Token reuse" above; the
   server keeps tokens in memory, so a restart invalidates them).

## Roadmap

- [x] Understand the game, server, and protocol (this doc).
- [x] Reference .NET client works end-to-end (login, register, heartbeat).
- [x] Resolve WS handshake variant (Open #1) → working `signalr.py` (+ tests).
- [x] Auth + game list via Python client (register/login `test` user, `games`).
- [x] Join a game (throwaway game in Sprint 1; the game the owner names stays
      read-only by default — joining it is allowed only on the owner's explicit
      request, by name, whoever hosts it), `state` + `events` working.
- [x] `watch` mode (live event/chat stream).
- [x] `do` with core event schemas (`EstablishPlayers`, `FactionSelected`,
      `FactionTradeOffered`, `EndPhase` verified live in the 2026-11-22 2-human
      test; the rejection contract pinned: exit 2 + no mutation).
- [x] stateview (Sprint 2 — **complete 2026-11-22**, contract in SPRINT_2.md,
removed at finalization):
      per-player filtered view + legal actions (the server's
      own `Game.GetApplicableEvents` — no port needed) + field hints; goal-directive
      participation proof (1 AI vs 5 bots: ~35 validated moves across 8 main
      phases, stopped after the acceptance bar, game closed by the host).
- [x] Agent layer (Sprint 3, complete 2026-11-23): `play-treachery` skill +
      `green` agent + 12-house field guide + /goal template; live
      proof 1 AI (Green, host) vs 5 server bots — seat secured
      (branch 1), 14 validated moves across 5 main phases, 4 in-character
      chat messages, bidding prescience used, records privilege exercised;
      closed by the host at the acceptance bar (Sprints 4–8: one persona per
      remaining core faction).
- [x] Strategy: evaluate positions from state+history — delivered as the
  faction play notes (field guide + role sheets, Sprints 3–8) and the
  Mentat's turn-by-turn assessments and Mentat Pause accounts (Sprint 9);
  deep strategy research remains open-ended.
