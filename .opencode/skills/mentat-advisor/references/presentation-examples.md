# Presentation examples (worked)

**Standing rule (verbatim):** "Replace place and character names as they appear in this instance of the game."

Worked examples of the formats in SKILL.md §3 (assessment + options + draft
chat) and §5 (the Mentat Pause turn account). The examples below use
**colors for houses** and placeholders (`<Refuge>`, `<City>`, `<Stronghold>`)
for places — in a real run the Mentat speaks in exact place names, as they
appear in the game's own material; nothing here is a claim about any specific
run. Where a format field needs a value a run would not have recorded (e.g.
the exact hand contents), the line shows the view's source field instead of an
invented number — in a real run the Mentat lists the view verbatim.

## Example 1 — the Mentat Pause turn account (turn 1, at the stall)

```
The Mentat Pause, my lord. Turn 1 account:

What happened:
- The Yellow house accepted the Red house's alliance (a deal in effect with
  house 10).
- 22 cards were bought in the bidding — every payment went to the Red house,
  not the Spice Bank.
- The Red house's support moved twice: favored the Yellow house's ambition,
  then the Green house's — and was withdrawn from both. The public ceremony
  named the houses, never the amounts.
- Six Red forces shipped in and were moved; the turn's battle (Yellow 13 vs
  Blue 5 at the <Refuge>) was declared and never engaged.

The board:
- the Black house: 2/3 strongholds — the closest to the win.
- the Yellow house: 13 forces concentrated at the <Refuge> (in the pending
  battle).
- the Green house: holding the card the Red house's favor bought (the view's
  stronghold list is the source).
- the storm: (the view's storm field; not tracked at the stall).

The house's position:
- 0/3 strongholds at turn 1 (the view's stronghold list is the source),
  20 spice in reserve, the hand: (the view's hand, verbatim),
  6 forces on the board (stronghold perimeter), the rest in reserve,
  the alliance with the Yellow house (10) in effect.

Next turn's leading courses:
A. Hold the line — let the Yellow house and Blue exhaust each other at the
   <Refuge>; ship the remaining forces only once the storm has cleared a
   route.
B. Press the Yellow house — strike the concentration while it is undivided;
   the alliance exists to be broken with ceremony.
C. Buy the turn — bid on cheap cards while the income still flows; the
   house's wealth is the leash.
```

## Example 2 — assessment + options (the stall, presented in the session itself)

```
My lord. The game has stalled in turn 1's Battle phase — the Yellow house
(13) and Blue (5) at the <Refuge> have not engaged for over 25 minutes.

Assessment:
- The bots will not initiate this battle; the host's EndPhase is rejected
  while a battle is pending, so the game cannot be advanced from the host
  side. — confidence: high (three rejected EndPhase attempts, each followed
  by a re-read of the view)
- the house's position is safe for now: the Black house is closest to the
  win at 2 strongholds; the Yellow house's concentration at the <Refuge> is
  the most volatile front. — confidence: moderate
- The income still flows: 20 spice in reserve after turn 1. — confidence: high

**Prime Computation**: the acceptance bar is met; the run carries everything
it needs. Confidence: high. Basis (checkable in the run log): 45
server-validated moves, four RedBidSupports issued (amounts redacted in
every non-Red view — spot-checked), five in-character chat lines, the
anti-complacency assessment performed at the stall.

Options (from your legal actions):
A. Close the game at the acceptance bar (host close) — I recommend this:
   the evidence is complete and the stall is a bot defect, not the run's.
   Risk: turn 2's play is foregone; nothing is lost.
B. Wait for the bots to initiate — Risk: the game may never move; the host's
   EndPhase remains illegal while the battle is pending.
C. Establish a fresh game and play turn 2 — Risk: a new seed; the current
   evidence stands but the run restarts.

The decision is yours, my lord.
```

*In a real session the human chooses a course (A, B or C). Nothing here is
a claim about that outcome; it is the shape of the presentation.*

## Notes on the format (why it is shaped this way)

- **One line first** ("My lord. <what changed>"): the human orients before
  reading details; never open with a list.
- **Confidence is a fact-bound label**: each bullet carries
  `— confidence: low|moderate|high` with the basis in the same bullet or the
  next; a **Prime Computation** is used only with a named, checkable basis
  (the example's basis is four counts from the run log). Withhold the label
  when the basis is thin.
- **The recommended course is always A**, and "your recommendation" is a
  valid answer — the human never has to rank the courses themselves.
- **Draft chat is flagged "for your approval"** in the presentation (omitted
  here: at the stall the house's voice closed the turn, and that line was
  presented in the turn before this one).
- **The turn account never skips a turn**: turn count must match the game's
  turns (a skipped turn is a finding — SKILL.md §5 makes the pause an
  obligation).
