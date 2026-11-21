using System.Text.Json;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Treachery.Shared;
using Treachery.Shared.Model;

namespace TreacherousStateview.Tests;

/// <summary>
/// The core of the sprint: the view for user X must never contain user Y's
/// private information, while own private information must be present.
/// </summary>
[TestClass]
public class FirewallTests
{
    // Distinctive sentinel ids that cannot collide with other view content.
    private const int MyTraitorId = 987_651;
    private const int OtherTraitorId = 987_652;
    private const int MyCardId = 987_653;
    private const int OtherCardId = 987_654;

    private (Game Game, Participation Part, Player Mine, Player Other) AlliedPair()
    {
        var (g, part) = Fixture.TradingFactionsGame();
        var yellow = g.GetPlayer(Faction.Yellow)!;   // user 1, seat 0
        var green = g.GetPlayer(Faction.Green)!;     // user 2, seat 1 — ally of Yellow

        yellow.Traitors.Add(new Leader(MyTraitorId) { Faction = Faction.Yellow });
        green.Traitors.Add(new Leader(OtherTraitorId) { Faction = Faction.Green });
        yellow.TreacheryCards.Add(new TreacheryCard(MyCardId, 0, TreacheryCardType.Weapon, Rule.None));
        green.TreacheryCards.Add(new TreacheryCard(OtherCardId, 0, TreacheryCardType.Weapon, Rule.None));
        yellow.Ally = Faction.Green;
        green.Ally = Faction.Yellow;

        return (g, part, yellow, green);
    }

    [TestMethod]
    public void AlliedPair_NoCrossPlayerLeak()
    {
        var (g, part, mine, other) = AlliedPair();

        var jsonMine = JsonSerializer.Serialize(
            ViewBuilder.BuildFromGame(g, part, 1, isHost: true), ViewBuilder.Options);
        var jsonOther = JsonSerializer.Serialize(
            ViewBuilder.BuildFromGame(g, part, 2, isHost: false), ViewBuilder.Options);

        // Own private info IS present.
        StringAssert.Contains(jsonMine, MyTraitorId.ToString());
        StringAssert.Contains(jsonMine, MyCardId.ToString());
        StringAssert.Contains(jsonOther, OtherTraitorId.ToString());
        StringAssert.Contains(jsonOther, OtherCardId.ToString());

        // The ALLY's private info must not leak (regression: Player.AlliedPlayer
        // embeds the ally's hand and traitors into an object-graph serialization).
        Assert.IsFalse(jsonMine.Contains(OtherTraitorId.ToString()));
        Assert.IsFalse(jsonMine.Contains(OtherCardId.ToString()));
        Assert.IsFalse(jsonOther.Contains(MyTraitorId.ToString()));
        Assert.IsFalse(jsonOther.Contains(MyCardId.ToString()));

        // No computed cross-player property may appear at all.
        Assert.IsFalse(jsonMine.Contains("\"alliedPlayer\""));
        Assert.IsFalse(jsonMine.Contains("\"alliedResources\""));
        // The players array never carries private keys.
        var privateKeys = new[]
        {
            "treacherycards", "knowncards", "traitors", "revealedtraitors",
            "toldtraitors", "toldnontraitors", "knownnontraitors", "discardedtraitors",
            "facedancers", "revealedfacedancers", "tolfacedancers", "toldnonfacedancers",
            "leaders", "predictedfaction", "predictedturn", "bankedresources",
            "transferableresources", "resourcesafterbidding", "extortion", "bribes",
        };
        var doc = JsonDocument.Parse(jsonMine);
        foreach (var entry in doc.RootElement.GetProperty("players").EnumerateArray())
        {
            foreach (var prop in entry.EnumerateObject())
            {
                Assert.IsFalse(
                    privateKeys.Contains(prop.Name.ToLowerInvariant()),
                    $"players[] must not contain private key '{prop.Name}'");
            }
        }
        _ = (mine, other);
    }

    [TestMethod]
    public void OwnPrivateInfoPresent()
    {
        var (g, part) = Fixture.TradingFactionsGame();
        var black = g.GetPlayer(Faction.Black)!;      // user 3
        var blue = g.GetPlayer(Faction.Blue)!;        // user 5
        black.Traitors.Add(new Leader(MyTraitorId) { Faction = Faction.Black });
        blue.PredictedFaction = Faction.Green;
        blue.PredictedTurn = 4;

        var blackView = ViewBuilder.BuildFromGame(g, part, 3, isHost: false);
        var blueView = ViewBuilder.BuildFromGame(g, part, 5, isHost: false);
        var blackJson = JsonSerializer.Serialize(blackView, ViewBuilder.Options);
        var blueJson = JsonSerializer.Serialize(blueView, ViewBuilder.Options);

        var blackMe = JsonDocument.Parse(blackJson).RootElement.GetProperty("me");
        var blackTraitorId = blackMe.GetProperty("traitors")[0].GetProperty("id").GetInt32();
        Assert.AreEqual(MyTraitorId, blackTraitorId);

        var blueMe = JsonDocument.Parse(blueJson).RootElement.GetProperty("me");
        Assert.AreEqual((int)Faction.Green, blueMe.GetProperty("predictedFaction").GetInt32());
        Assert.AreEqual(4, blueMe.GetProperty("predictedTurn").GetInt32());
    }

    [TestMethod]
    public void Log_RedactionIsPerFaction()
    {
        var (g, part) = Fixture.TradingFactionsGame();
        // Blue predicts Green wins on turn 3 (Blue's private, with carve-out).
        Fixture.Run(g, new BluePrediction
        {
            Initiator = Faction.Blue,
            ToWin = Faction.Green,
            Turn = 3,
        }, host: false);
        // Black selects a traitor (redacted for everyone, incl. Black —
        // Black learns it from me.traitors, matching the Sprint 1 client).
        // The pick must be a leader that the replay will deal to Black too
        // (seeded RNG → same leaders in memory and in the replay), so use a
        // dealt traitor rather than a manually added one (in-memory additions
        // never survive a state-string round-trip).
        var black = g.GetPlayer(Faction.Black)!;
        var sentinelTraitor = black.Traitors[0];
        Fixture.Run(g, new TraitorsSelected
        {
            Initiator = Faction.Black,
            SelectedTraitor = sentinelTraitor,
        }, host: false);

        var state = Fixture.StateString(g);
        Func<int, string> doc = userId => JsonSerializer.Serialize(
            ViewBuilder.Build(state, part, userId), ViewBuilder.Options);

        // Blue sees its own prediction payload (per-faction carve-out).
        var blueLog = JsonDocument.Parse(doc(5)).RootElement.GetProperty("log");
        var bluePred = blueLog.EnumerateArray().First(e => e.GetProperty("type").GetString() == "BluePrediction");
        Assert.IsFalse(bluePred.TryGetProperty("redacted", out _));
        Assert.AreEqual((int)Faction.Green, bluePred.GetProperty("payload").GetProperty("toWin").GetInt32());

        // Yellow sees the same event redacted.
        var yellowLog = JsonDocument.Parse(doc(1)).RootElement.GetProperty("log");
        var yellowPred = yellowLog.EnumerateArray().First(e => e.GetProperty("type").GetString() == "BluePrediction");
        Assert.IsTrue(yellowPred.GetProperty("redacted").GetBoolean());
        Assert.IsFalse(yellowPred.TryGetProperty("payload", out _));

        // TraitorsSelected is redacted even for Black, but Black's me.traitors
        // carries the replayed traitor.
        var blackView = JsonDocument.Parse(doc(3)).RootElement;
        var blackTraitorLog = blackView.GetProperty("log").EnumerateArray()
            .First(e => e.GetProperty("type").GetString() == "TraitorsSelected");
        Assert.IsTrue(blackTraitorLog.GetProperty("redacted").GetBoolean());
        Assert.AreEqual(
            sentinelTraitor.Id,
            blackView.GetProperty("me").GetProperty("traitors")[0].GetProperty("id").GetInt32());

        // An observer sees no payload on any redacted-type entry, and no
        // private values anywhere.
        var observerJson = doc(99);
        var observerLog = JsonDocument.Parse(observerJson).RootElement.GetProperty("log");
        var redactedEntries = observerLog.EnumerateArray()
            .Where(e => e.TryGetProperty("redacted", out var r) && r.GetBoolean())
            .ToList();
        Assert.IsTrue(redactedEntries.Count > 0); // the fixture has redacted events
        foreach (var entry in redactedEntries)
            Assert.IsFalse(entry.TryGetProperty("payload", out _));
        Assert.IsFalse(observerJson.Contains(sentinelTraitor.Id.ToString()));
    }

    [TestMethod]
    public void Battle_PlanNotInLog()
    {
        // Review finding (2026-11-22): a Battle event carries the secret
        // battle plan (hero/weapon/defense) in its payload; the reference
        // client only shows "X finalize their battle plan" while planning.
        // The plan must never appear in the log for any viewer, and the new
        // traitor from a BattleConcluded must be stripped (the log message
        // names it not). Public facts (outcome, board) stay available via
        // the current state.
        var (g, part) = Fixture.TradingFactionsGame();
        const int sentinelHero = 987_610;
        const int sentinelWeapon = 987_611;
        const int sentinelDefense = 987_612;
        const int sentinelNewTraitor = 987_613;

        g.History.Add(new Battle
        {
            Initiator = Faction.Red,
            Hero = new Leader(sentinelHero) { Faction = Faction.Red },
            Weapon = new TreacheryCard(sentinelWeapon, 0, TreacheryCardType.Weapon, Rule.None),
            Defense = new TreacheryCard(sentinelDefense, 0, TreacheryCardType.Weapon, Rule.None),
        });
        var concluded = new BattleConcluded { Initiator = Faction.Green, Kill = true };
        concluded._newTraitorId = sentinelNewTraitor;
        g.History.Add(concluded);

        Func<int, string> doc = userId => JsonSerializer.Serialize(
            ViewBuilder.BuildFromGame(g, part, userId, isHost: userId == 1), ViewBuilder.Options);

        // No plan id, no new-traitor id, for every user and the observer.
        foreach (var userId in new[] { 1, 2, 3, 4, 5, 6, 99 })
        {
            var json = doc(userId);
            Assert.IsFalse(json.Contains(sentinelHero.ToString()),
                $"battle plan hero id leaked to user {userId}");
            Assert.IsFalse(json.Contains(sentinelWeapon.ToString()),
                $"battle plan weapon id leaked to user {userId}");
            Assert.IsFalse(json.Contains(sentinelDefense.ToString()),
                $"battle plan defense id leaked to user {userId}");
            Assert.IsFalse(json.Contains(sentinelNewTraitor.ToString()),
                $"new traitor id leaked to user {userId}");
        }

        // The Battle event is redacted for everyone (no carve-out: even the
        // planner does not need the raw plan in the log — they set it).
        var log = JsonDocument.Parse(doc(1)).RootElement.GetProperty("log");
        var battle = log.EnumerateArray()
            .First(e => e.GetProperty("type").GetString() == "Battle");
        Assert.IsTrue(battle.GetProperty("redacted").GetBoolean());
        Assert.IsFalse(battle.TryGetProperty("payload", out _));

        // BattleConcluded keeps its public outcome; traitor fields stripped.
        var bc = log.EnumerateArray()
            .First(e => e.GetProperty("type").GetString() == "BattleConcluded");
        var payload = bc.GetProperty("payload");
        Assert.IsTrue(payload.GetProperty("kill").GetBoolean());
        Assert.IsFalse(payload.TryGetProperty("_newTraitorId", out _));
        Assert.IsFalse(payload.TryGetProperty("_traitorToReplaceId", out _));
    }

    [TestMethod]
    public void Bidding_SealedBidsPerFaction()
    {
        // Black's sealed black-market bid is private to all but Black
        // (per-faction carve-out).
        var (g, part) = Fixture.TradingFactionsGame();
        g.History.Add(new BlackMarketBid { Initiator = Faction.Black, Amount = 9876 });

        // Black (user 3) sees its own sealed bid.
        var blackJson = JsonSerializer.Serialize(
            ViewBuilder.BuildFromGame(g, part, 3, isHost: false), ViewBuilder.Options);
        var blackLog = JsonDocument.Parse(blackJson).RootElement.GetProperty("log");
        var blackBid = blackLog.EnumerateArray()
            .First(e => e.GetProperty("type").GetString() == "BlackMarketBid");
        Assert.IsFalse(blackBid.TryGetProperty("redacted", out _));
        Assert.AreEqual(9876, blackBid.GetProperty("payload").GetProperty("amount").GetInt32());

        // Everyone else (incl. observers) sees it redacted; the amount is
        // nowhere in their view.
        foreach (var userId in new[] { 1, 2, 4, 5, 6, 99 })
        {
            var json = JsonSerializer.Serialize(
                ViewBuilder.BuildFromGame(g, part, userId, isHost: false), ViewBuilder.Options);
            Assert.IsFalse(json.Contains("9876"),
                $"sealed bid amount leaked to user {userId}");
            var entry = JsonDocument.Parse(json).RootElement.GetProperty("log")
                .EnumerateArray()
                .First(e => e.GetProperty("type").GetString() == "BlackMarketBid");
            Assert.IsTrue(entry.GetProperty("redacted").GetBoolean());
        }
    }

    [TestMethod]
    public void Observer_NoPrivateDataAnywhere()
    {
        var (g, part, _, _) = AlliedPair();
        var json = JsonSerializer.Serialize(
            ViewBuilder.BuildFromGame(g, part, 99, isHost: false), ViewBuilder.Options);

        Assert.IsFalse(json.Contains(MyTraitorId.ToString()));
        Assert.IsFalse(json.Contains(OtherTraitorId.ToString()));
        Assert.IsFalse(json.Contains(MyCardId.ToString()));
        Assert.IsFalse(json.Contains(OtherCardId.ToString()));

        var me = JsonDocument.Parse(json).RootElement.GetProperty("me");
        Assert.IsTrue(me.GetProperty("observer").GetBoolean());
    }

    [TestMethod]
    public void ShipAndMove_SpiceBlowTopCard_Serializes()
    {
        // Regression (Sprint 3 review delta, 2026-11-23): ResourceCard
        // references map-graph objects (Location <-> Territory cycle) that
        // the view's JSON serializer (no ReferenceHandler) cannot traverse —
        // a spice-blow top card (the normal ShipmentAndMove case) crashed
        // the stateview CLI with a cyclic-reference exception, blinding the
        // agent for the whole movement phase. The card must be projected to
        // plain data (see ViewBuilder.ResourceCardView).
        var (g, part) = Fixture.ShipAndMoveGame();

        // Force the worst case: a spice blow on the top of the pile.
        var loc = g.Map.Locations(true).First(l => l.Id == 87); // home city
        g.ResourceCardDeck!.PutOnTop(new ResourceCard(1) { Location = loc });

        var json = JsonSerializer.Serialize(
            ViewBuilder.BuildFromGame(g, part, 2, isHost: true), ViewBuilder.Options);

        StringAssert.Contains(json, "resourceDeckTopCard");

        // The card must be plain data: the expected projected keys, and no
        // map-graph object keys (the Location <-> Territory cycle).
        var card = JsonDocument.Parse(json).RootElement
            .GetProperty("me").GetProperty("resourceDeckTopCard");
        Assert.AreEqual(1, card.GetProperty("skinId").GetInt32());
        Assert.AreEqual(87, card.GetProperty("locationId").GetInt32());
        Assert.IsTrue(card.GetProperty("isSpiceBlow").GetBoolean());
        foreach (var key in new[] { "territory", "locations", "neighbours" })
        {
            Assert.IsFalse(card.TryGetProperty(key, out _),
                $"map-graph key '{key}' must not appear in resourceDeckTopCard");
        }
    }
}
