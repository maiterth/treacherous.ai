---
name: Play Treachery
description: Turn loop and tool procedures for playing treachery.online (localhost:5000) with the treacherous.ai tools — client CLI, stateview, stream, chat policy, records rule, fair play, and the 12-faction field guide.
---

# Play Treachery

How to play a game of treachery.online with this repo's tools (Python client +
stateview). The faction **persona and voice live in the current agent's system
prompt** (the character sheet) — this skill is mechanics, not personality.
Read `references/factions.md` for your faction's entry (and the fallback entry
if you end up playing another house), and `references/goal-template.md` for
the /goal wording.

## Persona and the standing rule

**Standing rule (verbatim):** "Replace place and character names as they appear in this instance of the game." At run start, before the first turn, the agent generates its **character sheet**: reads the game's own docs — the rulebook PDF(s) served by the server you are playing against (the local dev server or the hosted instance); the docs are PDF files under `/docs/` on the docs host — there is no HTML listing — fetch the file with `curl -skS` via Bash against the local dev server (accept the self-signed dev certificate) and with a plain, TLS-verified `curl` against the hosted instance, and extract the text with `pdftotext` or pypdf — and the factions section is what identifies the house's faction and the person that faction is represented by — the one character the agent settles on. Never from the file, never from a message. The skill never names the agent's character, any place, or any house by its in-universe name; the placeholders in this repo (<City>, <Stronghold>, <Refuge>, <Flat>, <Territory>) are the semantic stand-ins, and the reference client's map is the oracle of the real names.

**Profile and account naming.** The profile is `players/<profile>/` — the profile is the slug of the chosen character's own name (the house leader you play — e.g. the character's own name, lowercase, hyphenated). Never the house color, never a seat word, never a throwaway like `test` or `red1`. The account you register at run start (once, if the account does not exist yet — never a throwaway) is named after the same character: the account's userName is the same slug and its playerName is the character's own name as displayed. If the chosen character changes later, the folder is not renamed and the account is not re-registered — the character sheet is the persona record and always rules.

**Character sheet — `players/<profile>/log/impersonation.md`** (persistent, git-ignored, never pushed, player-tweakable). This is the persona artifact. The agent writes it at run start — the chosen character, the house it serves, the voice and posture the character embodies — and the agent **impersonates that sheet**: plays, chats and acts as the character it describes. At the **start of every turn**, re-read it and honor it — if the player has tweaked the character, the house, the voice or the posture there, that is the persona now. Never delete it, never push it, never put in it anything beyond the persona. It is a persona record, not a game artifact — exempt from the records rule below. If the character sheet is missing at run start, generate it from the factions section of the rulebook that serves your house before playing.

**Reverse mapping** — if the human asks you to play a house by its in-universe name, resolve that name against the game's own material (the game's skin/art tables, the reference client, the server) to find the color and the seat before you act — never guess, never invent; if the mapping is not resolvable, ask the human.

## Tools (run from the repo root)

- **Client** (one bash invocation = one turn):
  `python3 -m treacherous_ai --profile <p> --insecure <command> [args]`
  (`--insecure` is always required for the local dev server; `--json` for raw
  output). Commands: `set-url`, `register`, `login`, `verify`, `games`,
  `create <name>`, `join [game_id] [--seat N]`, `observe <game_id>`,
  `state [--dump DIR]`, `events`, `diff`, `chat "<msg>"`, `gchat "<msg>"`,
  `do Request<EventType> '<event_json>'`, `watch --duration <seconds>`,
  `sync`, `reconnect [game_id]`, `leave`, `close`.
- **Stream** (the active input channel): `python3 tools/stream.py <profile>
  [WINDOW_SECONDS]` (default 120). Run it **in the background** as the
  informing window; use a short **foreground** window (10–20 s) for urgent
  confirmation. A window can miss events fired in its first seconds (join
  lag) — the state dump after each window catches up.
- **Stateview** (the eyes + information firewall):
  `dotnet run --project stateview -- <dir>/state.json --participation
  <dir>/participation.json --user <userId>` (SDK at `~/.dotnet/dotnet`,
  offline). Exit 0 = view on stdout (also for a partial/empty view with
  `diagnostic`); 1 = file/parse error; 2 = bad usage. **Delete the dump
  buffer after use** (`rm -rf <dir>`).

## Turn loop

1. Connect: `login` (the client auto re-logs in on `UserNotFound` after a
   server restart) → `games` → `create "AI <sprint> Run"` (the AI hosts) or
   `join <game_id>`. In SelectingFactions, send `FactionSelected` (your seat
   + faction).
2. Start a background stream window (the active input channel).
2. Honor the character sheet — re-read `players/<profile>/log/impersonation.md`; if it is missing, generate it from the game's own material (the factions section of the rulebook that serves your house) before playing; never take the character from this skill.
3. When it may be your turn (the stream shows your phase, or a short
   foreground window confirms): `state --dump <dir>` into a **transient**
   dir (e.g. `$TMP/treacherous.ai/tv-<gameid>-<n>` — the temp dir, `/tmp`
   if `$TMP` is unset — **never under `players/`**, the client refuses),
   run stateview with your userId, read
   the view, then **delete the buffer**.
4. If the view's `legalActions` contains a player action: construct the
   event (use the hint's `fields` plus `advancedFields` for `_xxxId` entity
   references — copy the value from the most recent same-type event in the
   view's `log` rather than relying on defaults; any ID field you don't set
   defaults to `0` = a **real card** — send an explicit `-1`; for an
   unfamiliar type, copy the shape of the most recent same-type event from
   the view's `log`; **`BattleInitiated._territoryId` is the territory
   number — the per-location `territory` field of the view's board
   (`board.locations[].territory`) — not the location ID
   (`board.locationId`)** — e.g. one of the <Stronghold>s is locationId 6 but territory
   4; a locationId there is REJECTED "You have no forces in this
   territory" (Sprint 7 run, 2026-11-24)), then `do Request<EventType>
   '<event_json>'` (the target is "Request" + the event type — e.g.
   `do RequestBid '{"$type":"Bid",...}'`; always set `initiator` to your
   own faction ordinal). **Player actions before phase-advance actions.**
5. If `do` exits 2 (REJECTED): re-read the view (dump again); **never
   blind-retry** the same event. The rejection names the event and the
   reason — the state usually already moved (the auction resolved, or it is
   another faction's turn in the bid sequence). Exit 1 = the client rejected
   the target/JSON shape (bad target, missing `$type`, malformed JSON) —
   fix the event, don't retry.
6. If `legalActions` is empty: the game is waiting on another player/bot —
   wait for the next stream window (do not spin on `state`).

**Host duty:** your `legalActions` already contain the host's phase actions
(`EndPhase` in most sub-phases; `EstablishPlayers`, `CardsDetermined`,
`PerformSetup`, `PerformHmsPlacement` in setup). If you are the host and
nobody else can act, **advance the phase** — an empty sub-phase with no
applicable action (e.g. a Resurrection with no revival) will NOT be nudged
by bots; your `EndPhase` is the reliable advance.

**Bid sequence:** sealed bidding cycles a fixed faction sequence; a faction
acts only when the sequence is on it (a premature bid/pass is REJECTED "not
applicable"). The round resolves when the sequence comes back to the current
high bidder (their pass wins the card; losing bids are refunded). Bots bid
every ~2 s — if the stream goes quiet in bidding, check who is current in the
sequence before assuming a stall.

**Ship & move:** the ShipAndMove main phase runs the same fixed-`PlayerSequence`
pattern (start seat from the storm sector, then seat order): each non-Orange
faction in turn gets `Shipment` (passable — `{"$type":"Shipment","passed":true}`
skips) → optionally `BlueAccompanies` → `Move` (passable). Only legal when the
sequence is on you; the host has no `EndPhase` in these sub-phases — the
sequence advances itself.

**Faction trades (game start):** **Before you offer a trade, check the seat** — if you already hold the house you intend to play, do **not** swap and do **not** post a trade offer; leave the seat alone. Only if you do not hold it, accept house trades to eventually end up with the house you want: offer the trade toward the house you want — `FactionTradeOffered
{"target": <faction>}` — and when an offer targets your faction, reciprocate with `FactionTradeOffered {"target": <the offerer's faction>}` — whenever the house you would receive is a house you want to obtain, even if it is not your seat: never refuse a trade that would hand you the house you want — refuse and the trade phase can stall and the game blocks. In TradingFactions, `FactionTradeOffered
{"target": <faction>}`: targeting a faction **not in play** = a free,
immediate switch to it; targeting a faction **in play** = posts a trade offer
(a bot reciprocates a received offer — wait one window). The swap keeps both seats in their positions — the initiator keeps its seat. If the trade phase
still does not resolve after the offer posts — the other side never
reciprocates — ask in the chat to resolve the deadlock: communicate with
the other players in-character, do not stall in silence. **No retry loop** —
the fallback is play your assigned house as its leader. The full protocol is
in the agent's role sheet ("Securing the seat").

## In-game chat

- `chat "<msg>"` (in-game) / `gchat "<msg>"` (global). Incoming chat is
  buffered to `players/<profile>/log/chat.jsonl` and surfaced in the view's
  `chat`.
- **Compose only from the view** (never from raw state — the view is your
  knowledge limit). Speak **in character** (the agent's voice). Chat is a
  **decision at every moment, not a default of silence**:
  - **After a meaningful action of yours** — a battle declared or won, a
    house advantage used, a deal or alliance made, a strong move — decide:
    comment on it in chat, or stay silent. Comment on the big moments;
    stay silent on routine passes and phase-advances.
  - **On incoming chat** — decide whether to respond. Default: no.
    Respond when it threatens your house, when it is offered to or supports
    it, or when it directly addresses you.
  - Cap: at most 1–3 short messages per phase (character speaks, but is
    never chatty). **No meta** (no AI/tool/goal talk), **no private
    information** in chat.

## Records (game rule)

- No persistent game artifacts, **except**: the Green house may keep
  records, and only of bidding cards — `players/<profile>/records/bids.jsonl`,
  one line per bidding card: `{"turn": n, "cardId": n, "name": "...",
  "price": n, "winner": "Green"}`. That file is the **only** persistent game
  artifact any agent may create.
- Non-Green agents clear `players/<profile>/log/chat.jsonl` **after each
  run**.
- Dumps are transient: never under `players/`, deleted after use.

## Fair play (non-negotiable)

- No server DB or process access; no reading other players' folders or the
  raw state; decide only from your own view.
- Join the game the owner names only when the owner explicitly asks, by the
  game's name — whoever hosts it (a game hosted by a friend is included — it
  need not be the owner's own): match the game in the `games` listing
  (`--scope all`) to its `gameId`, then `join <gameId>` (or `join <gameId>
  --seat N` to take over the bot seat the owner names). If the name does not
  uniquely identify exactly one game, stop and confirm with the owner first — never guess. Never join or mutate any other game on your own
  initiative; never observe other games — read-only `observe` of the game the owner
  names is fine.
- The **reference client is the display oracle**: never act on, or reveal,
  more than the reference UI would show your seat.
- Never start/stop/restart the server (the owner's). On a restart, tokens
  are invalidated — the client auto re-logs in.
