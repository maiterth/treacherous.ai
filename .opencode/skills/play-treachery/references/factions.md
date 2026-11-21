# House field guide (all 12 houses)

**Standing rule (verbatim):** "Replace place and character names as they appear in this instance of the game."

The agent identifies the house's in-universe faction and its associated leader from the game's own material — the faction sheet for the house in the game's rulebook, corroborated by the skin and art tables and the stateview's leaders — and settles on the one character it will play. Never from this file. The chosen persona — the chosen character and the house it serves — is recorded in `players/<profile>/log/impersonation.md` (persistent, git-ignored, never pushed, player-tweakable) and honored at the start of every turn. The agent's persona, the places it speaks of, and the names it uses — all of that is its own.

Server colors are **canonical** (owner, 2026-11-22). Ordinals = the `Faction`
enum (`Shared/Enumerations.cs`); names are the server's skin tables. Digital
event names are from `Treachery.Shared` (v197); the local server runs the
**basic** (non-Second-Edition) rules unless a game's rule set says otherwise.
Each core entry ends with the house's traits (the posture of the group of
people in the universe — never a scripted voice; the agent chooses the house's
associated leader from its own knowledge and the game's own material).

**This file never names a character, a place, or a house by its in-universe
name.** The universe's own material — the game's skin/art tables, the
reference client, the stateview, the server — is the oracle. The generic
placeholders used below map onto the game's own material at run time:

- `<City>` — the cities (the strongest start positions; both are strongholds)
- `<Stronghold>` — the deep holds (three of them; each grants a stronghold advantage)
- `<Refuge>` — the open remote refuge: short routes, storm- and worm-protected
- `<Flat>` — the protected low flat area used for free shipping
- `<Territory>` — a generic territory
- `<Home>` — the house's starting position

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

Win condition (all houses): first to occupy **3 strongholds** with at least
one of your forces at the Mentat Pause (end of turn; alliances: 4). The Yellow
and Orange houses have special victory conditions (below).

**Movement (owner-verified 2026-11-30)**: normally 1 territory per turn
(Yellow **2**). A house **occupying a <City> gets 3-territory movement** that turn (server: `Shared/Game.cs`;
see the skin tables for the city/stronghold ruleset). The map is a location graph: from a <City> one
move reaches a neighbouring plains territory / the western gap / one empty
location; a <City> is roughly **3 moves from the other <City>**; each deep
<Stronghold> is further still; the <Refuge> is ~2 away (via the plains). No
location in the storm sector may be entered.

**Strongholds** (the two <City>s and the three deep <Stronghold>s): **reduced
shipping cost — 1 spice/force** (2 to other locations), **protected from storm
and worm**, each with a stronghold advantage (one of: free resources for
battles; defenses count as antidote; resources collected for useless cards;
resources collected for the dial; ties won — the reference client's map is the
oracle of which stronghold carries which). The <Refuge> is also storm- and
worm-protected. Monsters (the worm) drawn on **turn 1 are ignored**
(`Game_Blow.cs`).

**Hand cap** (`Player.MaximumNumberOfCards`, owner-verified 2026-11-30): 4
cards for every house (Black **8**, Brown 5 when in play); a house at its cap
must pass during bidding (`HasRoomForCards`). **Starting hand**: 1 random
hidden card per house — the **Black house starts with 2** (`ExtraStartingCardForBlack`,
`Game_Setup.cs`). When the **Black house wins a card**, an **extra hidden
card** is drawn for the occupier of the Black house homeworld — cheap cards
build the Black hand for almost nothing, and no prescience reveals that draw.
Bidding prescience shows only the card on auction. The **bid sequence walks
one seat per card** along the storm order (card 1 opens with the first house in
storm order, card 2 with the next, …) — the opening bidder of each card is
predictable.

**Battles (engine-verified 2026-12-01, v197)**: each combatant dials forces + a
leader + (weapon) + (defense); strength = forces + leader value (+ spice bonus
/ skill bonuses only under advanced rules). **Ties go to the aggressor**,
unless the defender holds the tie-winning stronghold advantage. **Dialed
forces are lost by BOTH sides** — the winner loses the dialed portion, the
loser loses *all* forces in the territory (`ProcessWinnerForceLosses` /
`ProcessLoserLosses`) — so dial the **minimum** forces that win. **A leader
killed in battle (weapon/poison) pays its value in spice to the winner**
(`KillLeaderInBattle`). **Poison** kills the opponent's *dialed* leader **before
the battle is resolved — win or lose**, unless they dialed an antidote-type
defense (poison-defense); the winner keeps the
poison card. **Treachery**: after both dials each side may call once; a call
succeeds only if the opponent's dialed leader is in the caller's designated
traitor set (each house designates one leader at setup, `TraitorsSelected`);
**non-native houses cannot call Treachery on a homeworld** (`MayCallTreachery`). **Leader
revival (basic rules)**: a dead leader can be revived only once all the
house's other leaders have died at least once (or 5 of them have) — battle
kills are effectively permanent. **This run's ruleset (BasicGame + PlayersChooseFactions)**: battle forces
are **free** (no `AdvancedCombat`), no spice-bonus dials (no
`SE_SpiceBonus`), no leader skills, and Black leader capture/kill is a
**no-op** (no `BlackCapturesOrKillsLeaders`) — "captures" in the log
(`BattleConcluded.Capture`) do not happen unless that rule is on. The
stronghold advantage for free resources only reduces battle *cost*, which is
0 here.

**Battle mechanics (engine-verified 2026-12-03, v197, this run)**:
- **A leader killed in battle counts 0 in the dial total** (deaths are
  determined before totals) — so a weapon/poison that kills the opponent's
  dialed leader *also* drops their total by the leader's value.
- **The winner collects the value of EVERY leader killed in that battle**
  (both sides' killed heroes), not just one (`KillLeaderInBattle` is called
  for each).
- **Weapon/defense cards add nothing to the dial total** — only forces +
  (surviving) leader value count.
- **Cards used in battle stay in hand** (weapons are reusable; only
  one-time non-weapon
  cards are discarded by the loser).
- **Death conditions**: laser (opponent `HasLaser`); poison (opponent
  `HasPoison` && no antidote); projectile (opponent `HasProjectile` && no
  projectile-defense). **Projectile-defense = shield-type / projectile-deflecting / shield-and-antidote only; an antidote alone blocks POISON only, not projectiles.**
  The stronghold that grants defenses-as-antidote saves the hero from
  POISON only.
- **Card types by range** (mechanical categories; lore names appear only in
  the game's skin tables — never in this file): 0 Laser (weapon); 1–4
  Projectile (weapon); 5–8 Poison (weapon); 9–12 Shield (defense); 13–16
  Antidote (defense — the 13th blocks poison); 17–19 Mercenary; 20 RaiseDead;
  21 Metheor; 22 Caravan; 23–24 Karama; 25–26 Clairvoyance; 27 StormSpell; 28–32 Useless.
- **Battle-phase sequence**: a `PlayerSequence` starts from the
  storm-sector first player (1st ed: `ceil(sector*players/18) % players`
  seat), then seat-ascending; `NextPlayerToBattle` returns the current player
  if they have a battle (enemy in the same/neighbouring location; storm
  sector and the <Refuge> excluded). **There is no pass in the battle phase** —
  a house with a battle MUST fight, and the current player fights ALL its
  battles before the sequence advances.
- **Treachery (traitor call)**: a successful call (opponent's dialed leader in
  the caller's traitor set) kills that leader — it counts 0 in the total, the
  caller collects its value, and the death is a **public corpse** on the board
  (the reference client renders the named corpse; stateview's `board.leaders`
  shows it dead; face-down death is a separate mechanism — `DeathCounter % 4 == 3`, a double kill — not the traitor call). Always account for the Black house's traitor-call risk when dialing a leader against it.

## Core 6 (Sprints 3–8)

### Green (20) — traits: honor, duty, prescience
- **Start**: 10 forces in <City> + 10 in reserve; 10 spice; free revival 2 — **2 free *force* revivals per turn (v197), and revived forces go to reserves** (`ReviveForces` → `AddForcesToReserves`); this is a force revival, not a leader revival. The Green house manages the Treachery and Spice Decks.
- **Advantages (digital, verified)**:
  - Bidding prescience: Green (and its ally when shared) sees the card on auction before bidding — `Game.HasBiddingPrescience` (the client shows it in the bidding panel; the stateview view exposes it as `me.cardOnAuction` during `Phase.Bidding`/`Phase.BlackMarketBidding` — Sprint 3 fix).
  - Movement prescience: during ShipAndMove, the top card of the Spice Deck is visible — `Game.HasResourceDeckPrescience` (display oracle: `CardPiles.razor`); the stateview view exposes it as `me.resourceDeckTopCard` (Sprint 3 fix).
  - Battle prescience: the **`Prescience`** event (`aspect`: Dial/Leader/Weapon/Defense) — once per battle you are involved in, forces the opponent to reveal that element. Private to the battle's participants (redaction carve-out 20); the reference client shows it on the battle wheel's parchment flap.
  - Karama: **`KarmaPrescience`** — discard a Karma power card to see the **entire** enemy battle plan (carve-out 20).
  - **Records privilege**: the only house allowed to keep records, and only of bidding cards (`players/<profile>/records/bids.jsonl`).
  - The advanced feat (Second Edition only, disabled on the local server) — not relyable here.
- **Play**: defend <City> (the 3-step movement base); bid from the preview and keep the bidding records; spend the battle reveal on the strongest opponent; approach the spice-rich partner at the spice-blow phase (the Green house has no income beyond surface spice); use the movement top-card knowledge to place against the next spice blow and avoid the storm/worm.

### Blue (60) — traits: cold
- **Start**: 1 force in <Refuge> + 19 in reserve; 5 spice; free revival 1 (the lowest — never lose large numbers of forces).
- **Advantages (digital, verified)**:
  - **`BluePrediction`** (phase `BluePredicting` in Setup, private to 60): send `BluePrediction {"ToWin": <faction ordinal>, "Turn": <turn>}` — secretly predict which house wins, and on which turn. If that faction wins (alone or as an ally) on that turn, **Blue wins alone**. Cannot predict the Orange/Yellow special wins. Blue can also win normally (3 strongholds). **Never reveal the prediction (faction or turn) in chat.** *Procedure: make it immediately when `BluePredicting` is on you (it is the win condition); afterwards track it at every Mentat Pause — compare predicted turn vs current turn and which house is closest to 3 strongholds; if it is failing, pivot to a normal win.*
  - **`Voice`** (`{"Must": true|false, "Type": <card type>}`, passable; its log entry is redacted in every view — including the sender's; the sender knows its own command): in battle, command the opponent about one element of their battle plan — play (Must) or not play (MayNot) a specific weapon/defense/worthless card/no-leader card; if they cannot comply, they may do as they wish. Spend it on the strongest opponent when a battle matters.
  - Advisors (advanced): forces have a peaceful advisor side and a fighter side; free-ship an advisor into the same territory any other faction ships to (**`BlueAccompanies`**); **intrusion**: when an enemy ships or moves into a territory with your fighters, flip them back to advisors (they coexist with the enemy); flip advisors to fighters before battle. *Note: the `BlueAccompanies` choice itself is presented unconditionally (the `BlueAccompaniesSetup` / `BlueAccompaniesOrangeShip` / `BlueAccompaniesNonOrangeShip` phases exist in the basic flow — `Game_Events.cs`, no rule gate); under basic rules it is effectively always a decline, since there are no advisors to accompany.*
  - Charity (advanced): always receive charity of 2 spice.
  - Karama (advanced): any worthless card may be used as a Karama Card.
- **Play**: make the prediction immediately (it is the win condition) and track it at every Mentat Pause; the <Refuge> is the mobile base (short routes, no storm/worm); keep reserves deep; Voice the strongest opponent when a battle matters; a temporary alliance with the house you have NOT predicted is the classic play.

### Red (40) — traits: hot tempered
- **Start**: 20 forces, **all in reserve (off-planet — the only house starting empty on the world)**; 10 spice; free revival 1.
- **Advantages (digital, verified)**:
  - Great wealth: whenever another house pays spice for a Treachery Card, it pays **the Red house** instead of the Spice Bank (income every turn anyone bids); it may not discount prices.
  - **`RedBidSupport`** (private to 40): declare, per house, how much of its spice supports their bids (`{"Amounts": {"<faction ordinal>": n, ...}}` → `PermittedUseOfRedSpice`). Legal **only** in the `Phase.Bidding` / `Phase.BlackMarketBidding` phases **and only when house rule 1012 (`RedSupportingNonAllyBids`) is in play** — the host must include 1012 in `InitialRules` at `EstablishPlayers` (without it the event never appears in `legalActions`). Leverage: subsidize the intended ally, or bait a rival into overcommitting.
  - Starred forces (advanced): five starred forces worth two in battle and in taking losses against all opponents **except Yellow** (one against Yellow); one per turn in revival.
  - Alliance: may pay (to the bank) for the revival of up to 3 of an ally's extra forces.
  - Karama (advanced): revive up to three forces or one leader for free.
- **Play**: ship in early (the off-planet start is exposed — expect a battle before you are prepared); concentrate on the cities for mobility but keep the concentration defensible; never run short of spice (the bidding feeds you); use `RedBidSupport` as a public gesture of favor; hold the starred forces as a reserve threat; the **anti-complacency check** at every Mentat Pause (the Red house's flaw is complacency — where are the threats, which house is closest to 3 strongholds, does the income still flow).

### Yellow (10) — traits: fiery
- **Start**: 10 forces distributed over the <Stronghold> and the two western <Territory>s + 10 in reserve (on the **far side of the world**); **3 spice (the poorest start)**; free revival 3 (the best).
- **Advantages (digital, verified)**:
  - Free 3-force revival (no extra revivals purchasable).
  - Shipment: bring any or all reserves **for free** onto the <Flat> or any territory within two of it.
  - Movement: two territories instead of one.
  - **Worms**: your forces are not devoured when the worm appears in a territory they hold; at the end of the spice-blow phase, ride the worm to move some or all of them to any territory; the **worm-drive card** (phase `Phase.Thumper`) drives the worm. Digital events: `ThumperPlayed` (drives the worm), `YellowRidesMonster` / `AllyRidesMonster` (ride the worm; `ForcesFromReserves` / `SpecialForcesFromReserves` pull reserves onto the ride); worm blows come from the Spice Deck.
  - **Special victory condition**: if no house has won by the end of the last turn, and the Yellow house (or no one) hold the two <Stronghold>s the condition designates and neither Black, Green nor Red occupies the third <Stronghold> — the Yellow house (and any allies) win.
  - Advanced: storm prescience/storm cards (`Game.HasStormPrescience`, rules `YellowDeterminesStorm`/`SE_StormDeck`), place all additional worm blows, storm losses halved, the starred forces (three starred forces worth two), battles at full strength without spice.
- **Play**: poverty — pass the early bidding rounds (you cannot outbid); occupy vacant strongholds, especially the two named in the special win condition; avoid battles until prepared; the high revival rate makes sacrificed forces cheap (aggressive dials); ship from the far side; **track the special-win condition at every Mentat Pause** (state of the two designated <Stronghold>s / the third <Stronghold>) — win by strongholds OR outlast.

### Orange (50) — traits: cold, more calculated
- **Start**: 5 forces in <Stronghold> + 15 in reserve; 5 spice; free revival 1 (the weakest — do not lose forces).
- **Advantages (digital, verified)**:
  - **Shipment monopoly**: other houses' off-planet shipments pay **the Orange house** instead of the Spice Bank (income every turn anyone ships).
  - **Three shipment types per turn**: (a) normal off-planet → world; (b) any number of forces from any one territory to any other on the board; (c) any number of forces from any one territory back to the reserves.
  - Half price: the house pays half the normal shipping fee (1 spice per 2 forces shipped back to reserves).
  - **Prevention win (special victory condition)**: if no house has won by the end of play, the house has prevented control of the world and **automatically wins** (the prevention win).
  - Advanced: ship & move **out of turn** (hidden until the moment; rule `OrangeDetermineShipment` — `ShipmentAndMoveSequence` reorders the house's slot); Karama: stop one off-planet shipment of any one player (**`KarmaShipmentPrevention`**, rule `AdvancedKarama`); allies get the half rate.
- **Play**: build quietly early (weak leaders, no early card purchases); keep forces mobile — the <Refuge> is the ideal base (short routes, no storm/worm); as the last mover, take unguarded strongholds by surprise; bid only what the route requires (the income is the shipments, not the cards); avoid battles (weak revival) — the house's real battles are economic; **endgame: when the game is out of reach, weaken the strongest (suicide battles) and prevent a win — then the victory is the house's**; **track every house's stronghold count at each Mentat Pause**.

### Black (30) — traits: warmonger
- **Start**: 10 forces in <City> + 10 in reserve; 10 spice; free revival 2.
- **Advantages (digital, verified)**:
  - **Traitors**: when the 4 Traitor Cards are dealt, the Black house keeps **all** — including its own faction's leaders — and may reveal any rival's leader as a traitor in battle — instant win, nothing lost, the traitor's value collected as spice.
  - **Card hoard**: dealt **2 cards instead of 1** at start; every purchase gives an **extra card for free** (unless at 7); hand cap **8** — at 8 the house is **must pass** during bidding.
  - **Mulligan** (phase `Phase.BlackMulligan` → **`MulliganPerformed`**, private to Black): if at least 2 of the Black house's own leaders are among the drawn traitor cards, it may mulligan — all traitors returned, the deck reshuffled, the other houses re-dealt. The event is **passable** (`MulliganPerformed` with `Passed: true` = decline; perform = mulligan). The decision is secret. **Gate:** the `BlackMulligan` phase only exists when house rule 106 (`Rule.BlackMulligan`) is in `InitialRules` (`Game_Setup.cs:104`; 106 is `RuleGroup.House`, never auto-added) — a core-6 basic `[10000,10001,1011]` game never enters it (add 106 for any run that must exercise the mulligan).
  - **`BlackMarketBid`** (sealed/private to 30): a private purchase channel (auction types normal / once-around / silent); may include `AllyContributionAmount` and `RedContributionAmount`; passable. **Legality note**: the secret-auction phases only exist when the White house is in play (rule `WhiteBlackMarket`, advanced) — in a core-6 game `BlackMarketBid` is never legal; record that in run evidence.
  - Advanced: captured leaders (capture a leader after winning — face down in the captured-leader store for +2 spice, or keep and use once in battle; a captured leader may be claimed as a traitor); Karama: take any number of an opponent's cards (unseen), giving one of your own per card.
- **Play**: early relative strength — buy cards fast (2-for-1 economics) and surge into battle, but keep enough spice to ship and to survive charity; make the mulligan decision when the phase is on you; **reveal a traitor only in a decisive battle** (or against a known double-agent); pick battles to unload cards and flush out traitors (a sacrificed leader dumps worthless cards and the opponent may over-defend); **never name a traitor in chat or let one identity leak to any non-Black view** — the traitor hand is the Black house's real army.

## Expansion 6 (Sprint 11 — full detail; mechanics from the expansion rulebooks)

*Expansion house traits: leaders are not named in this repo — the agent chooses each house's associated leader, as the core 6. The seat→house mapping (Grey 70, Purple 80, Brown 90, White 100, Pink 110, Cyan 120) is resolved at runtime from the game's own material — the skin/art tables — never hardcoded here.*

### Grey (70) — traits: technocratic, insular, producing
- **Start**: 6 forces (3 strong forces + 3 weak forces) in the mobile stronghold + the remaining forces in reserves (off-planet); 10 spice; free revival 1 force (weak or strong). The house manages the Treachery and Spice Decks in the normal way.
- **Advantages**: start knowledge (draw one card per faction before the Treachery Cards are dealt; keep one, deal one to each other player from the rest); bidding knowledge (before bidding begins, draw one more Treachery Card than the number up for bid, look at all, put one face down on the top or bottom of the deck, shuffle the remainder face down); Strong forces (worth 2 in battle, move 2 territories instead of 1, carry 3 spice; ship normally; cost 3 spice to revive); Weak forces (ship normally; worth 1/2 in battle — dial the hash marks; move 2 if accompanied by ≥1 strong force, else 1; survivors can be exchanged for strong forces lost in that battle); the mobile stronghold (protected from storm/worm; counts toward the win; after the first storm movement at game start it is placed pointing at a sector in any non-stronghold territory, and may be moved up to 3 territories per turn while your forces occupy it — 2 in advanced play — collecting 2 spice per force in it when moving into/from/through a spice sector; other factions may not ship directly into it — they must move/ship into the territory it points at and then use one movement to enter); Tech Tokens (three industry tokens are in play — free revival, off-planet shipping, charity; the house holds the shipping-token by default; each token yields 1 spice per triggering event — collected at the end of the phase whose effect triggered it; controlling all three counts as a stronghold); alliance — after an ally purchases a Treachery Card during bidding, they may discard it and draw the top card from the deck.
- **Digital**: `GreySelectedStartingCard`, `GreySwappedCardOnBid`, `GreyRemovedCardFromAuction` (redaction carve-out 70 — private to Grey); `PerformHmsPlacement`, `PerformHmsMovement` (public events).
- **Play**: a balanced twin-force start — place the mobile stronghold and let the weak forces carry the bulk; use the knowledge of cards in play to mix or suppress the bidding; hold territory and let the tech-token income flow; patient production wins, not speed.

### Purple (80) — traits: genetic, secretive, patient
- **Start**: 20 forces in reserves (off-planet); 5 spice; free revival 2 forces.
- **Advantages**: secret leader-copies (not dealt Traitor Cards at start; after traitors are selected and unused traitor cards returned to the deck, shuffle the deck and take the top 3 — the secret leader-copies; when another faction wins a battle you may reveal their leader to be a secret leader-copy — the battle still counts as a win for that faction, the revealed leader is sent to the tanks with no spice collected for it, and the remaining forces in the territory go back to reserves and are replaced up to the total with Purple forces from reserves and/or from anywhere on the planet; no replacement secret leader-copy until all 3 are revealed, then all 3 go into the Traitor deck, shuffle, and 3 new secret leader-copies are drawn; during the Mentat Pause you may discard one unrevealed secret leader-copy (shuffle into the Traitor deck) and draw a new one); revival (no limits; you make payments to the Spice Bank at half price rounded up; other factions make revival payments to you; you may increase the 3-force revival limit for any other faction to 5; for each faction using free revival or a raise-dead card you take 1 spice from the Spice Bank); leader revival at a self-set price (upon a faction's request for a particular leader in the tanks, you may set a price and, if met, revive that leader — only when fewer than 5 of that faction's leaders are in the tanks); the house leader's battle value matches the opponent's leader's value (zero against a no-leader card) and pays the same for its death; alliance (revive allies' forces and leaders at half price, rounded up).
- **Digital**: secret leader-copy phases and reveals — `FaceDanced` and `FaceDancerRevealed` (both in the global redaction list; no carve-out for 80 — redacted in the stateview for all viewers), `FaceDancerReplaced` (global redaction list — no carve-out — redacted in the stateview for all viewers); revival events — `SetIncreasedRevivalLimits`, `RequestPurpleRevival`, `AcceptOrCancelPurpleRevival` (public); the raise-dead card type.
- **Play**: bide time while other factions battle — spice flows from revivals; once the tanks are deep, consider a secret leader-copy reveal for a sudden strike; cycle secret leader-copies during the Mentat Pause to position yourself with the most useful copy.

### Brown (90) — traits: mercantile, smooth, industrial
- **Start**: 20 forces in reserves (off-planet — no forces on the planet); 2 spice; no free revival.
- **Advantages**: charity (each turn, collect 2 spice for each faction in the game during the charity phase before any factions collect; if another faction collects charity, it is paid to them from your spice); treachery economy (hold up to 5 Treachery Cards; at the end of any phase, reveal duplicates of the same card from your hand and discard the surplus for 3 spice each; discard “Worthless” cards for 2 spice each; or discard certain Worthless cards for special effects — preventing a player from moving forces into a territory you occupy; preventing a loss of your forces in one territory to the storm; preventing a player from playing a Karama card this phase; moving your forces one extra territory in Shipment and Movement; preventing a player from taking free revival; sending one force of another player to its reserves during the Mentat Pause); revival (no free revival; unlimited paid revival at 1 spice per force); inflation (place the Inflation token on the charity phase of the phase track during the Mentat Pause — Double or Cancel side up; the following turn charity — including your own collection — is doubled or canceled for that turn (even for the Blue house in the advanced game); next Mentat Pause, flip the token (or remove it if already flipped); no bribes while Double is up); alliance (once per game turn, at the end of any phase, trade a Treachery Card with your ally two-way; pay for some/all of your ally's forces in battle).
- **Advanced**: a second leader-disc (the audit leader) — audit your opponent (look at two cards in their hand at random, or one if the audit leader is killed; the faction may pay 1 spice per card to cancel); the audit leader may be revived from the tanks as the house's one revived leader per turn; forced spice — half the spice (rounded down) from other players' paid battle-force payments goes to the Brown house; when the Brown house pays, it goes to the Spice Bank; no spice to the Brown house if a Traitor is revealed; special karma power — discard any Treachery Cards, even Worthless Cards, from your hand at any time and gain 3 spice each.
- **Digital**: `BrownDiscarded`, `BrownEconomics`, `BrownMovePrevention`, `BrownKarmaPrevention`, `BrownExtraMove`, `BrownRemoveForce`, `Audited`, `ResourcesAudited`, `KarmaBrownDiscard` (note: `KarmaBrownDiscard` is in the global redaction list — no per-faction carve-out for Brown — so it is redacted in the stateview for all viewers).
- **Play**: build an impressive hand slowly behind the scenes; ship in only when you can afford a large force; Charity and Inflation keep the economy ahead of the bidding; choke the spice flow when the game is out of reach.

### White (100) — traits: ingenious, calculating, secretive
- **Start**: 20 forces in reserves (off-planet — no forces on the planet); 5 spice; a separate cache of 10 Treachery Cards (not part of the hand); 3 hidden-force tokens (numbered 0/3/5); free revival 2 forces.
- **Advantages**: bidding — give a card (at the start of each Bidding Round, give another player a Treachery Card from your hand if their hand is not full; play at any time other than during a bid; discard after use); bidding — cache auction (must reveal and auction one cache card from your cache — Once Around or Silent Auction — ignoring normal bidding order; your card may be first or last; you announce which; you collect payment on sold cards; if you buy any, the spice goes to the Red house or the Spice Bank normally; cards from your cache cannot be bought or acquired with a Karama; the cache card you sell is announced but not shown); Once Around (pick a direction; each faction has only one opportunity — pass or bid higher; back to you, outbid the highest bidder or the highest bidder buys it; everyone passes → you may get the card for free or remove it); Silent Auction (all factions able to bid put any amount of spice in one hand, including zero; reveal simultaneously; most spice in hand wins the card, ties break by storm order; if all bid zero, you may gain the card free or remove it); Hidden-force (pay for one force and use a hidden-force token instead of shipping normally — place it face down in the landing territory; other factions don't know how many forces are there; treat it as one; reveal before the Battle Phase placing the indicated number of reserves; move hidden-force tokens like forces; revealed when caught in storm or by worm — you lose the indicated number of forces; never two hidden-force tokens on the planet at once; never use the same token twice in a row, for yourself or an ally; used token stays faceup in front of your shield; in battle you must reveal the token when revealing your Battle Plan); alliance (offer to ship an ally's forces from off-planet using one of your hidden-force tokens, revealing the forces immediately upon shipping — if you already had a token on the planet, it must first be revealed; you may also give your ally a Treachery Card from your hand at any time if their hand is not full).
- **Advanced**: secret auction (at the start of the Bidding Round, before Declaration, offer one Treachery Card from your hand up for auction — announce what you are selling and you may lie, but no player sees it, although the Grey house may still look; auctioned normally or via your alternative methods; if no player bids any spice, you must keep it; a sold card means one fewer Treachery Card up for auction in the normal round; you receive all spice for secret auction cards; Karama cannot acquire them); special-victory note — the White house's card set counts against the Yellow house's special-victory condition (the Yellow house's special win requires the White house to be one of the factions unable to occupy the Yellow stronghold it designates); special karma power — pay 3 spice at any time to buy one of your cache cards, secretly choosing which one.
- **Digital**: `WhiteSpecifiesAuction`, `WhiteAnnouncesAuction`, `WhiteAnnouncesBlackMarket`, `WhiteRevealedNoField`, `WhiteKeepsUnsoldCard`, `WhiteGaveCard`, `KarmaWhiteBuy` (carve-out 100).
- **Play**: you start facing the planet empty — sell and barter your way to spice; reveal the size of the fleet you actually control as late as possible; hidden-force tokens are cheap entries and confusion; the cache is the house's income — sell cards to factions in a position to buy.

### Pink (110) — traits: diplomatic, patient, alliance-minded
- **Start**: 6 forces in the starting territory (placed during setup); 14 forces in reserves (off-planet); 12 spice; take the house's own presence token plus 5 random presence tokens to form a supply; free revival 2 forces.
- **Advantages**: presence tokens (at the end of Revival, place presence tokens from your supply in any stronghold not in storm without one; cost 1 spice for the first, +1 for each subsequent that turn; when another faction (not your ally, advisors, or the marker-owning faction) enters a stronghold containing one, trigger its effect then set it aside; after all 5 random tokens are triggered, return them to the pool (the token whose effect is to trigger another non-supply presence token is instead removed from the game) and draw 5 new random tokens; presence tokens are vulnerable to storm/explosions and return to supply; effects include seeing a visitor's hand, discarding Treachery Cards for 3 spice each, gaining 5 spice, moving a group of forces, looking at a random Traitor Card the visitor holds, discarding a card and drawing, paying 3 spice to the bank for the top card, sending up to 4 reserve forces for free, reviving a leader or up to 4 forces for free, and gaining the shared leader-disc (until he is used in a battle or taken by the Cyan house) or forming an alliance (with the option to give that faction control of the leader-disc for this turn)); occupy (alliance — you and your ally's forces are one faction: co-enter and co-occupy; collect desert-territory spice split however agreed; in battle you decide which of you is the battling faction — regardless, your ally's forces are dialed, and half of your forces (rounded up) are added; after the battle, half of your forces (rounded down) remain in the territory if your side wins; co-occupying a stronghold at end of turn counts as ONE stronghold for both and you control it; three co-occupied strongholds = win, alliances only; ally forces are the ones dialed); revival (may always revive the shared leader-disc for 5 spice regardless of tanks; may revive leaders normally when at least 5 are in the Tanks counting the shared leader-disc; the shared leader-disc can only be revived by you, even with a raise-dead Treachery Card); alliance (you may choose to have your ally benefit from a triggered presence token's effect).
- **Advanced**: loyalty (at game start, before Traitors are drawn, set aside a random Traitor Card for your faction face up for all players to see; never added to the Traitor deck; draw Traitors normally); collection (if you and your ally co-occupy the designated strongholds at the start or end of a turn, you both collect the full amount of spice for occupying the strongholds during the Spice Collection phase); special karma power (if you played neither a weapon nor a defense, add the difference between your leader disc and your opponent's leader disc to your number dialed).
- **Digital**: the initial placement event and `AmbassadorPlaced` (public); `AmbassadorActivated` (global redaction list — no carve-out for 110 — so redacted in the stateview for all viewers); `KarmaPinkDial` (global redaction list — no carve-out for 110 — redacted in the stateview for all viewers).
- **Play**: an alliance is the whole game — form one at the start, co-occupy a stronghold, and let the ally's forces be the dialed total (your half is added on); place presence tokens with care, watching both the order of placement and the map; the shared leader-disc is the house's reserve strength.

### Cyan (120) — traits: brutal, ruthless, patient
- **Start**: 6 forces in any unoccupied territory after all other factions set up; 14 forces in reserves (off-planet); 12 spice; 6 hidden Terror tokens; free revival 2 forces.
- **Advantages**: terrorize (during the Mentat Pause, place a Terror token face down in any stronghold without one — not the Grey house's mobile stronghold — even one under storm, or move one to a stronghold without one; reveal and activate a Terror token when another faction (not your ally) enters a stronghold containing one — moving or shipping in, including advisors — applying effects: execution (random leader → Tanks, collect spice for the killed leader); area blast (all forces in the territory → Tanks; aftermath token — no forces may ever ship in, even Yellow; hand limit reduced by 1 for you and your ally); extortion (gain 5 spice from the Spice Bank; collect in Mentat Pause; regain the token unless any one player in storm order pays 3 spice); robbery (steal half the spice rounded up — or take the top Treachery Card — then discard a card of your choice if you exceed hand size); sabotage (draw a random Treachery Card from that player and discard it if possible; then you may give them one of your choice from your hand); sneak attack (send up to 5 forces from reserves into the territory at no cost, subject to storm/occupancy rules, even if the aftermath token is there); revealed tokens are removed from the game); enemy of my enemy (when a faction other than the Pink house would trigger a Terror token, you may offer an alliance before the token is revealed — if accepted, you both are allied (breaking existing alliances), the token is not revealed and returns to supply; if not, the token is revealed); shared leader-disc (gain it at the end of Shipment and Movement if in at least two battles in strongholds — not counting battles involving the Pink house — if not in the Tanks, taking him from any faction controlling him; set him aside at the end of the turn if not in the Tanks or captured; you keep him for one battle — you may gain him again on a subsequent turn if you meet the condition again); alliance (when your ally loses a battle that had a winner, they may keep one Treachery Card they played that they would have been able to keep had they won).
- **Advanced**: leader execution (if you lose a battle with an opposing leader disc unharmed and no Traitor called, you may reveal a Traitor Card for that faction (other than the leader you opposed); if not in the Tanks, kill that leader and collect spice; set the revealed card aside face up as a marker in the Mentat Pause, then draw a new Traitor Card; once per faction; revealing a Traitor normally loses the advantage); karma power (if you lose a battle, force your opponent to discard or keep any or all Treachery Cards they played).
- **Digital**: `PerformCyanSetup` (public), `TerrorPlanted` (global redaction list — no carve-out for 120 — redacted in the stateview for all viewers), `TerrorRevealed` (public).
- **Play**: prolong the game until Terror tokens weaken the field; use Enemy of My Enemy to gain a useful ally at a critical moment; or go for the win alone once the field is thinned; the shared leader-disc comes from stronghold battles — fight where the tokens are.

*Expansion house traits: leaders are not named in this repo — the agent chooses each house's associated leader, as the core 6.*
