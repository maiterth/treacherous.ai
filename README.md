# treacherous.ai

An AI-operable client for [treachery.online](https://github.com/ronaldossendrijver/treachery.online).

It connects to a game server over the same public SignalR web endpoints a
browser client uses, gets the game state and the full event history
("what happened"), chats, and participates as a player under the persona of
the house it joined with. Python 3.10+, stdlib-only (no dependencies); the
client is turn-based — one invocation = one turn, and the server is the
source of truth.

**Fair play** (non-negotiable): only the hub's public messages are used — no
peeking at the server's database or process memory, no shortcuts a
legitimate client would not take. The AI decides using only what its player
is allowed to see (its faction, its hand, the public game log) — it never
reads opponents' hidden cards from the state.

## What you can do with this

Open your coding harness — the role sheets are written for **OpenCode,
Claude Code, and Codex** — and ask it to connect to your local game
representing one of the houses' roles, or to advise as a Mentat would:

- **Play a house.** One role sheet per house (the six core seats — Green, Blue,
  Red, Yellow, Black, Orange — and the six expansion seats — Grey, Purple,
  Brown, White, Pink, Cyan): secure the house's seat at game start, play to
  win with the house's unique advantages, and speak in chat — sparing, in
  character, never revealing private information.
- **Advise as a Mentat.** You play; the Mentat — the house's mentat, the
  superior's house, recorded in the impersonation file — watches, presents an
  assessment and options before every decision, follows that house's persona,
  acts only on your explicit choice, and closes each turn with the Mentat
  Pause account.
- **Drive it yourself.** The turn loop is just the client CLI: `state` →
  decide → `do`/`chat` — the thirteen sheets are role-playing on top of the
  same loop, so any script or agent can play.

## The persona layer, and how it works

The role sheets deliberately **name nothing of the agents' own** — no
character, no places, no house by its in-universe name. The universe is the
game's own material: the reference client's map, the stateview's board and
leaders, the game's skin and art tables, and the server's own rules.

**Standing rule (verbatim):** "Replace place and character names as they
appear in this instance of the game."

**How an agent chooses its character:** each house sheet (`<house>.md` /
`.toml` in `.opencode/agents/`, `.claude/agents/`, `.codex/agents/`) tells the
agent the house's traits and advantages and the standing rule. At run start,
before the first turn, the agent reads the game's own docs — the rulebook
PDF(s) served by the server (under `/docs/` on the docs host — there is no HTML
listing — fetch with `curl -skS` against the local dev server, where the
self-signed dev certificate is accepted, and with a plain TLS-verified `curl`
against the hosted instance — then extract the text with `pdftotext` or pypdf) — the factions
section names the house faction and the person that faction is represented
by, generates its character sheet, and settles on the one character it will
play — never from the file, never from a message, and never a faction name,
house color, role or seat word (the character is the person the faction
sheet names). The profile is that character's name (the slug of the chosen
character's own name — never the house color, never a throwaway); the
account the agent registers at run start, if the account does not exist
yet, is named after the same character (its
userName is the character slug, its playerName the character's own name as
displayed); the sheet
persists at `players/<profile>/log/impersonation.md` — persistent,
git-ignored, never pushed, player-tweakable, honored at the start of every
turn — and the agent impersonates exactly what that sheet says.

**Reverse mapping:** if the human asks you to play a house by its in-universe
name, resolve that name against the game's own material (the game's skin/art
tables, the reference client, the server) to find the color and the seat
before you act — never guess, never invent; if the mapping is not resolvable,
ask the human.

Before a run the agent reads the rules of the game and the houses: the
`play-treachery` skill carries the house mechanics, the 12-house field
guide, the seat-securing protocol, the bid/ship/move sequences, and the
fair-play rules (the advisor loop in `mentat-advisor`), and each role sheet
carries its house's play notes. The role sheets live in `.opencode/agents/`,
`.claude/agents/`, and `.codex/agents/` per harness. The house sheets are
named by color: `green`, `blue`, `red`, `yellow`, `black`, `orange`,
`grey`, `purple`, `brown`, `white`, `pink`, `cyan`; the advisor keeps
`mentat`. (For Claude Code and Codex, install the skills into
the harness's skills directory first — OpenCode reads `.opencode/skills/`
directly.)

The agent instructions are deliberately basic: the quality of the harness
interaction depends very much on the quality of the model you use to serve.
Use with your own discretion.

## Quick start

The local dev server (`make run` from treachery.online) listens on
`http://localhost:5000` (redirecting to `https://localhost:5001` with an
untrusted dev certificate), so add `--insecure` for local TLS. Each instance
runs under its own profile (`players/<name>/`; select with `--profile`,
default `default`, overridable via `$TREACHEROUS_PROFILE`) — a profile is
named after the character the profile plays (the slug of the settled
character's own name — never the house color, never a throwaway), never
after the house; and an agent-created account is named after that character
too — its userName is the character slug, its playerName the character's
own name as displayed.

Either start your agent harness from this repository and ask it to join a game
as a specific house or:

```bash
python3 -m treacherous_ai --insecure --profile default set-url http://localhost:5000
# Manual quick start (a human-run example, not an agent-created account —
# agent-created accounts are named after the character they impersonate):
python3 -m treacherous_ai --insecure --profile default register \
    --user default --password '...' --email <placeholder-email> --player-name "default"
python3 -m treacherous_ai --insecure --profile default games --scope all
#   match the game by its printed name — the game the owner names, whoever hosts
#   it — to the gameId printed on that line (if the name matches zero or more
#   than one game, stop and confirm with the owner — never guess), then join it
#   (add --seat N to take over a bot seat):
python3 -m treacherous_ai --insecure --profile default join <gameId>
#   never join or mutate a game the owner did not name —
#   read-only observe of the game the owner names remains fine; never other games
python3 -m treacherous_ai --insecure --profile default state
python3 -m treacherous_ai --insecure --profile default events --last 20
python3 -m treacherous_ai --insecure --profile default do RequestBid '{"$type":"Bid","amount":3}'
python3 -m treacherous_ai --insecure --profile default chat "good round!"
python3 -m treacherous_ai --insecure --profile default watch --duration 60
```

One turn = one invocation: `state` → decide → `do`/`chat`, with the server's
validation result (exit code 2 + `errorDetails` for rejected events) as
feedback; `events` shows every intervening event plus buffered chat
(`players/<name>/log/chat.jsonl`, caught by `sync`/`watch` windows).

## What's here

```
treachery_ai/          Python client: protocol (WebSocket/SignalR), the
                       high-level TreacheryClient API, turn-based CLI + `watch`
tests/                 Python unit tests (in-process server, stdlib only)
stateview/             .NET console tool: the per-user view + legal actions
                       (the information firewall)
stateview.Tests/       MSTest suite for stateview (incl. the per-faction
                       firewall suite)
tools/                 stream.py (bounded stream windows), wire_capture_proxy.py
reference/             dotnet_client — working .NET reference client
.opencode/
  agents/                the thirteen role sheets (twelve houses + the Mentat), color-named
  skills/                play-treachery (turn loop + 12-house field guide),
                         mentat-advisor (advisor loop)
.claude/agents/          the same thirteen role sheets, Claude Code format
.codex/agents/           the same thirteen role sheets, Codex format
players/                 per-profile runtime state (git-ignored; the only
                         persistent game artifact is the Green house's
                         `records/bids.jsonl`; the persona record lives in
                         `log/impersonation.md`)
```

## Tests

```bash
python3 -m unittest discover        # Python (stdlib only)
dotnet test stateview.Tests/        # .NET, incl. the per-faction information-firewall suite
```

## License

This project is licensed under the [Apache License, Version 2.0](LICENSE) —
see `LICENSE` for the full text and `NOTICE` for the copyright and
attribution statement.

## Notice

This code was written using opencode and a locally served model only.
Please do not interfere with live games — join only the game the owner
names (by name, via the `games` listing, whoever hosts it) and keep things
fun for everyone. Agents do not observe other games.

Playtested with 6 agents, 5 representing the houses and a mentat supporting me.
Your mileage may vary by the intellect of your agents.

This is a fan project, built for local inference and other mentats, and hopes
you'll enjoy the universe even more. 
The project is built to interact with treachery.online by Ronaldossendrijver, 
as an independent third-party program of agent instructions; it is not affiliated
with or endorsed by the original creator or the treachery.online project. The
character content here (the role sheets) consists of original descriptions:
summaries of each house's traits and role, written in our own words as
guidelines for play.
