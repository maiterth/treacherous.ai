using System.Text.Json;
using Microsoft.VisualStudio.TestTools.UnitTesting;
using Treachery.Shared;
using TreacherousStateview;

namespace TreacherousStateview.Tests;

[TestClass]
public class ViewTests
{
    [TestMethod]
    public void LegalActions_TradingFactions_MatchEngine()
    {
        var (g, part) = Fixture.TradingFactionsGame();
        var state = Fixture.StateString(g);

        // Host: player action + host phase action (EndPhase in ~30 sub-phases).
        var hostView = ViewBuilder.Build(state, part, 1);
        CollectionAssert.AreEqual(
            new[] { "FactionTradeOffered", "EndPhase" },
            hostView.LegalActions!.Select(a => a.Type).ToList());

        // Non-host: only the player action.
        var playerView = ViewBuilder.Build(state, part, 2);
        CollectionAssert.AreEqual(
            new[] { "FactionTradeOffered" },
            playerView.LegalActions!.Select(a => a.Type).ToList());

        // Exact match against the in-process engine call (the server's own).
        var engine = g.GetApplicableEvents(g.GetPlayer(Faction.Green)!, isHost: false);
        CollectionAssert.AreEqual(
            engine.Select(t => t.Name).ToList(),
            playerView.LegalActions!.Select(a => a.Type).ToList());
    }

    [TestMethod]
    public void Bidding_CardOnAuction_OnlyForPrescientSeats()
    {
        var (g, part) = Fixture.BiddingGame();
        var state = Fixture.StateString(g);
        var top = g.CardsOnAuction!.Top!;

        // Green (user 2, seat 1) has bidding prescience: the card is visible.
        var greenView = ViewBuilder.Build(state, part, 2);
        var greenMe = (Dictionary<string, object?>)greenView.Me!;
        var shown = greenMe.TryGetValue("cardOnAuction", out var card) ? card : null;
        Assert.IsNotNull(shown);
        Assert.AreEqual(top.Id, ((TreacheryCard)shown!).Id);
        Assert.AreEqual(g.CardNumber, (int)greenMe["cardOnAuctionNumber"]!);

        // Red (user 1, seat 0) has no bidding prescience: no auction field.
        var redView = ViewBuilder.Build(state, part, 1);
        var redMe = (Dictionary<string, object?>)redView.Me!;
        Assert.IsFalse(redMe.ContainsKey("cardOnAuction"));
        Assert.IsFalse(redMe.ContainsKey("cardOnAuctionNumber"));

        // Inter-round phase (display oracle: the bidding panel is rendered
        // only in Phase.Bidding / BlackMarketBidding): the next card on the
        // pile must not be visible yet. Complete round 1 — Red bids 1 on its
        // first turn and passes on its second (the round resolves when the
        // high bidder passes); every other seat passes.
        var redTurns = 0;
        for (var i = 0; i < 12 && g.CurrentPhase == Phase.Bidding; i++)
        {
            var next = g.BidSequence!.CurrentPlayer.Faction;
            if (next == Faction.Red) redTurns++;
            Fixture.Run(g, new Bid
            {
                Initiator = next,
                Passed = next != Faction.Red || redTurns > 1,
                Amount = next == Faction.Red && redTurns == 1 ? 1 : 0,
            }, host: false);
        }
        Assert.AreEqual(Phase.WaitingForNextBiddingRound, g.CurrentPhase);
        Assert.IsNotNull(g.CardsOnAuction?.Top, "a next card must be queued");

        var stateAfter = Fixture.StateString(g);
        var greenAfter = (Dictionary<string, object?>)ViewBuilder.Build(stateAfter, part, 2).Me!;
        Assert.IsFalse(greenAfter.ContainsKey("cardOnAuction"));
        Assert.IsFalse(greenAfter.ContainsKey("cardOnAuctionNumber"));
    }

    [TestMethod]
    public void ShipAndMove_ResourceDeckTopCard_OnlyForPrescientSeats()
    {
        var (g, part) = Fixture.ShipAndMoveGame();
        var state = Fixture.StateString(g);
        var top = g.ResourceCardDeck!.Top!;
        Assert.IsNotNull(top);

        // Green (user 2, seat 1) has resource-deck prescience: during
        // ShipAndMove the top card of the spice deck is visible (display
        // oracle: Client/MapComponents/CardPiles.razor + PlayerPanel.razor).
        var greenView = ViewBuilder.Build(state, part, 2);
        var greenMe = (Dictionary<string, object?>)greenView.Me!;
        var shown = greenMe.TryGetValue("resourceDeckTopCard", out var card) ? card : null;
        Assert.IsNotNull(shown);
        Assert.AreEqual(top.SkinId, (int)((Dictionary<string, object?>)shown!)["skinId"]!);

        // Red (user 1, seat 0) has no prescience: no spice card field.
        var redView = ViewBuilder.Build(state, part, 1);
        var redMe = (Dictionary<string, object?>)redView.Me!;
        Assert.IsFalse(redMe.ContainsKey("resourceDeckTopCard"));

        // The deck count stays public for every seat (board.piles.resourceDeck).
        Assert.AreEqual(
            g.ResourceCardDeck!.Items.Count,
            (int)((Dictionary<string, object?>)
                ((Dictionary<string, object?>)redView.Board!)["piles"]!)["resourceDeck"]!);
    }

    [TestMethod]
    public void LegalActions_SelectingFactions_FactionSelected()
    {
        var (g, part) = Fixture.SelectingFactionsGame();
        var state = Fixture.StateString(g);

        var view = ViewBuilder.Build(state, part, 3);
        CollectionAssert.AreEqual(
            new[] { "FactionSelected" },
            view.LegalActions!.Select(a => a.Type).ToList());

        var hint = view.LegalActions![0];
        Assert.IsTrue(hint.Fields.ContainsKey("seat"));
        Assert.IsTrue(hint.Fields.ContainsKey("faction"));
        Assert.IsTrue(hint.Fields.ContainsKey("initiatorPlayerName"));
        StringAssert.Contains(hint.Fields["faction"], "Faction");
    }

    [TestMethod]
    public void PreStart_NoCrash_PartialView()
    {
        var part = Fixture.SixPlayers();
        var g = new Game(Fixture.Version, part);
        var state = Fixture.StateString(g); // no events yet

        // Host: phase AwaitingPlayers, host action EstablishPlayers, no player yet.
        var hostView = ViewBuilder.Build(state, part, 1);
        Assert.AreEqual(10000, hostView.Phase!.Value);
        Assert.AreEqual("AwaitingPlayers", hostView.PhaseName);
        CollectionAssert.AreEqual(
            new[] { "EstablishPlayers" },
            hostView.LegalActions!.Select(a => a.Type).ToArray());
        Assert.IsNotNull(hostView.Diagnostic);

        // Non-host: no actions, no crash.
        var playerView = ViewBuilder.Build(state, part, 2);
        Assert.AreEqual(0, playerView.LegalActions!.Count);
        Assert.IsNotNull(playerView.Diagnostic);
    }

    [TestMethod]
    public void PreStart_HostNotSeated_CanEstablish()
    {
        // Live-discovered (2026-11-22): a created game records the creator in
        // SeatedPlayers with seat -1 (players are seated by EstablishPlayers).
        // The server still resolves isHost from the calling user, so the host
        // MUST see EstablishPlayers — the old code misclassified seat -1 as
        // observer and hid the action.
        var part = new Participation();
        part.SeatedPlayers[2] = -1;
        part.Hosts.Add(2);
        var g = new Game(Fixture.Version, part);
        var view = ViewBuilder.Build(Fixture.StateString(g), part, 2);

        Assert.AreEqual(10000, view.Phase!.Value);
        var meJson = JsonSerializer.Serialize(view.Me!);
        Assert.IsFalse(meJson.Contains("\"observer\":true"));
        CollectionAssert.AreEqual(
            new[] { "EstablishPlayers" },
            view.LegalActions!.Select(a => a.Type).ToArray());

        // A non-host who is seated but has no player object yet sees no actions.
        var otherView = ViewBuilder.Build(Fixture.StateString(g), part, 3);
        Assert.IsTrue(JsonSerializer.Serialize(otherView.Me!).Contains("\"observer\":true"));
        Assert.AreEqual(0, otherView.LegalActions!.Count);
    }

    [TestMethod]
    public void ObserverMode_NotSeated()
    {
        var (g, part) = Fixture.TradingFactionsGame();
        var view = ViewBuilder.Build(Fixture.StateString(g), part, 99);

        var meJson = JsonSerializer.Serialize(view.Me!);
        var meDoc = JsonDocument.Parse(meJson);
        Assert.IsTrue(meDoc.RootElement.GetProperty("observer").GetBoolean());
        Assert.AreEqual(99, meDoc.RootElement.GetProperty("userId").GetInt32());
        Assert.AreEqual(0, view.LegalActions!.Count);
        Assert.AreEqual(6, view.Players!.Count);
        StringAssert.Contains(view.Note!, "observer");
    }

    [TestMethod]
    public void FieldHints_MirrorProtocolResolver()
    {
        // Public settable props, camelCase.
        var bid = ViewBuilder.Hint(typeof(Bid));
        Assert.AreEqual("Bid", bid.Type);
        Assert.IsTrue(bid.Fields.ContainsKey("amount"));
        Assert.AreEqual("int", bid.Fields["amount"]);

        var trade = ViewBuilder.Hint(typeof(FactionTradeOffered));
        Assert.IsTrue(trade.Fields.ContainsKey("initiator"));
        Assert.IsTrue(trade.Fields.ContainsKey("target"));
        StringAssert.Contains(trade.Fields["target"], "Faction");

        // Non-public (underscored) settable field, exact name — the protocol
        // resolver exposes these (GameEventJsonTypeInfoResolver).
        var grey = ViewBuilder.Hint(typeof(GreySelectedStartingCard));
        Assert.IsTrue(grey.AdvancedFields.ContainsKey("_cardId"));
        Assert.AreEqual("int", grey.AdvancedFields["_cardId"]);

        // Dictionary fields describe key AND value types (live run 2026-11-23:
        // the old generic-type rendering showed "list of Faction (enum number)"
        // for RedBidSupport.Amounts (Dictionary<Faction, int>), which left the
        // first-round issuer with no shape to infer from — the log had no
        // prior RedBidSupport event to copy).
        var support = ViewBuilder.Hint(typeof(RedBidSupport));
        Assert.IsTrue(support.Fields.ContainsKey("amounts"));
        Assert.AreEqual("dictionary of Faction (enum number) to int", support.Fields["amounts"]);
    }

    [TestMethod]
    public void Redaction_ListMatchesSprint1Client()
    {
        // Port parity: the redacted set and per-faction carve-outs must stay
        // in sync with the Sprint 1 Python client (client.py) and the
        // reference client's display behavior. Full-set assertions so any
        // drift (e.g. a moved carve-out) is caught here.
        var expectedRedacted = new HashSet<string>
        {
            // traitors / face dancer
            "TraitorsSelected", "TraitorDiscarded", "MulliganPerformed",
            "FaceDanced", "FaceDancerReplaced", "FaceDancerRevealed",
            // battle plans: secret until resolution
            "Battle",
            // hidden cards / hand state
            "CardGiven", "ReplacedCardWon", "Discarded", "DiscardedSearched",
            "DiscardedTaken", "CardsDetermined", "CardTraded", "SkillAssigned",
            "NexusCardDrawn", "NexusPlayed",
            // green — battle prescience (Prescience.cs MayUsePrescience)
            "Prescience",
            // blue
            "BluePrediction", "ClairVoyancePlayed", "ClairVoyanceAnswered",
            // private communication
            "Voice", "Thought", "ThoughtAnswered",
            // karma (all variants)
            "Karma", "KarmaBrownDiscard", "KarmaFreeRevival", "KarmaHandSwap",
            "KarmaHandSwapInitiated", "KarmaHmsMovement", "KarmaMonster", "KarmaPinkDial",
            "KarmaPrescience", "KarmaRevivalPrevention", "KarmaShipmentPrevention",
            "KarmaWhiteBuy",
            // diplomacy / deals
            "DealOffered", "DealAccepted", "AllyPermission", "SetShipmentPermission",
            "Diplomacy",
            // audits / secrets
            "Bureaucracy", "AuditCancelled", "ResourcesAudited", "AmbassadorActivated",
            "TerrorPlanted", "BlackMarketBid", "RedBidSupport",
            // white (auction/market)
            "WhiteGaveCard", "WhiteSpecifiesAuction", "WhiteAnnouncesAuction",
            "WhiteAnnouncesBlackMarket", "WhiteRevealedNoField", "WhiteKeepsUnsoldCard",
            // grey (secret faction)
            "GreySelectedStartingCard", "GreySwappedCardOnBid", "GreyRemovedCardFromAuction",
            // second edition
            "VendettaCardReturned",
        };
        CollectionAssert.AreEquivalent(expectedRedacted.ToList(),
            Redaction.AllRedactedTypes().ToList());

        var expectedCarveOuts = new Dictionary<int, HashSet<string>>
        {
            [20] = new() { "KarmaPrescience", "Prescience" },   // Green-only (Game_Events.cs / Prescience.cs)
            [60] = new() { "BluePrediction", "ClairVoyancePlayed", "ClairVoyanceAnswered" },
            [70] = new() { "GreySelectedStartingCard", "GreySwappedCardOnBid", "GreyRemovedCardFromAuction" },
            [100] = new() { "WhiteGaveCard", "WhiteSpecifiesAuction", "WhiteAnnouncesAuction",
                            "WhiteAnnouncesBlackMarket", "WhiteRevealedNoField", "WhiteKeepsUnsoldCard",
                            "KarmaWhiteBuy" },
            [30] = new() { "BlackMarketBid" },
            [40] = new() { "RedBidSupport" },
        };
        var actualCarveOuts = Redaction.AllCarveOuts()
            .ToDictionary(kv => kv.Key, kv => kv.Value.ToHashSet());
        Assert.AreEqual(expectedCarveOuts.Count, actualCarveOuts.Count);
        foreach (var (faction, types) in expectedCarveOuts)
        {
            CollectionAssert.AreEquivalent(types.ToList(), actualCarveOuts[faction].ToList());
        }

        // Spot checks (behavior, not just the lists).
        Assert.IsTrue(Redaction.IsRedacted("TraitorsSelected", (int)Faction.Black)); // no carve-out for Black
        Assert.IsFalse(Redaction.IsRedacted("BluePrediction", (int)Faction.Blue));   // Blue carve-out
        Assert.IsTrue(Redaction.IsRedacted("BluePrediction", (int)Faction.Green));
        Assert.IsFalse(Redaction.IsRedacted("GreySelectedStartingCard", (int)Faction.Grey));
        Assert.IsFalse(Redaction.IsRedacted("EstablishPlayers", (int)Faction.Yellow)); // not a private type
        Assert.IsTrue(Redaction.IsRedacted("Karma", (int)Faction.White));
        Assert.IsFalse(Redaction.IsRedacted("KarmaWhiteBuy", (int)Faction.White));    // White carve-out
        // Review finding (2026-11-22): KarmaPrescience is Green's, not Blue's.
        Assert.IsFalse(Redaction.IsRedacted("KarmaPrescience", (int)Faction.Green));
        Assert.IsTrue(Redaction.IsRedacted("KarmaPrescience", (int)Faction.Blue));
        // Sprint 3 (2026-11-22): Prescience (the battle reveal) is Green's
        // action (Prescience.cs MayUsePrescience), shown to the battle's
        // participants on the battle wheel — mis-classified under Blue.
        Assert.IsFalse(Redaction.IsRedacted("Prescience", (int)Faction.Green));
        Assert.IsTrue(Redaction.IsRedacted("Prescience", (int)Faction.Blue));
        Assert.IsTrue(Redaction.IsRedacted("Battle", (int)Faction.Red));              // plans: no carve-out at all
    }

    [TestMethod]
    public void Board_PublicDataComplete()
    {
        var (g, part) = Fixture.TradingFactionsGame();
        var yellow = g.GetPlayer(Faction.Yellow)!;
        yellow.Traitors.Add(new Leader(987_700) { Faction = Faction.Yellow });

        var playerView = ViewBuilder.BuildFromGame(g, part, 1, isHost: true);   // Yellow (user 1)
        var observerView = ViewBuilder.BuildFromGame(g, part, 99, isHost: false);
        Assert.IsNotNull(playerView.Board);

        var boardJson = JsonSerializer.Serialize(playerView.Board!, ViewBuilder.Options);
        var root = JsonDocument.Parse(boardJson).RootElement;

        // Storm sector matches the in-process game (the oracle).
        Assert.AreEqual(g.SectorInStorm, root.GetProperty("stormSector").GetInt32());

        var locations = root.GetProperty("locations");
        Assert.IsTrue(locations.GetArrayLength() > 0);

        // A known location's metadata matches the in-process Map (the oracle).
        var oracle = g.Map.LocationLookup.Find(6)!;
        var loc = locations.EnumerateArray()
            .First(l => l.GetProperty("locationId").GetInt32() == 6);
        Assert.AreEqual(oracle.Sector, loc.GetProperty("sector").GetInt32());
        Assert.AreEqual(oracle.Territory.Id, loc.GetProperty("territory").GetInt32());
        var neighbours = loc.GetProperty("neighbours")
            .EnumerateArray().Select(n => n.GetInt32()).OrderBy(x => x).ToArray();
        CollectionAssert.AreEqual(
            oracle.Neighbours.Select(n => n.Id).OrderBy(x => x).ToArray(), neighbours);

        // Every location entry carries forces and storm data.
        foreach (var l in locations.EnumerateArray())
        {
            Assert.IsTrue(l.TryGetProperty("forces", out _));
            Assert.IsTrue(l.TryGetProperty("storm", out _));
        }

        // The board carries NO private data (for anyone's view).
        Assert.IsFalse(boardJson.Contains("987700"));
        var otherView = ViewBuilder.BuildFromGame(g, part, 2, isHost: false); // Green (user 2)
        Assert.IsFalse(
            JsonSerializer.Serialize(otherView, ViewBuilder.Options).Contains("987700"));
        Assert.IsFalse(
            JsonSerializer.Serialize(observerView, ViewBuilder.Options).Contains("987700"));

        // The board is viewer-independent public data: identical for player
        // and observer (same serializer options → exact match).
        var observerBoard = JsonSerializer.Serialize(observerView.Board!, ViewBuilder.Options);
        Assert.AreEqual(boardJson, observerBoard);
    }

    [TestMethod]
    public void Cli_Run_ProducesView()
    {
        var dir = Directory.CreateTempSubdirectory("stateview-test").FullName;
        try
        {
            var (g, part) = Fixture.TradingFactionsGame();
            var statePath = Path.Combine(dir, "state.json");
            var partPath = Path.Combine(dir, "participation.json");
            var chatPath = Path.Combine(dir, "chat.jsonl");
            File.WriteAllText(statePath, Fixture.StateString(g));
            // camelCase (hub format) — the client's dump shape.
            File.WriteAllText(partPath, JsonSerializer.Serialize(part, ViewBuilder.Options));
            File.WriteAllText(chatPath, """{"time":1,"kind":"game","message":{"body":"hi"}}""" + "\n");

            var rc = Program.Run([statePath, "--participation", partPath, "--user", "1", "--chat", chatPath]);
            Assert.AreEqual(0, rc);

            var stdout = new System.IO.StringWriter();
            var original = Console.Out;
            Console.SetOut(stdout);
            try
            {
                rc = Program.Run([statePath, "--participation", partPath, "--user", "1"]);
            }
            finally
            {
                Console.SetOut(original);
            }
            Assert.AreEqual(0, rc);
            var view = JsonSerializer.Deserialize<View>(stdout.ToString(), ViewBuilder.Options);
            Assert.IsNotNull(view);
            Assert.AreEqual(197, view.Version!.Value);
            Assert.AreEqual(30000, view.Phase!.Value);
            Assert.AreEqual("TradingFactions", view.PhaseName);
            Assert.AreEqual("FactionTradeOffered", view.LegalActions![0].Type);
            var meJson = JsonSerializer.Serialize(view.Me!);
            var meDoc = JsonDocument.Parse(meJson);
            Assert.AreEqual(10, meDoc.RootElement.GetProperty("faction").GetInt32());
        }
        finally
        {
            Directory.Delete(dir, recursive: true);
        }
    }

    [TestMethod]
    public void Cli_Run_ErrorExitCodes()
    {
        var err = new System.IO.StringWriter();
        var original = Console.Error;
        Console.SetError(err);
        try
        {
            Assert.AreEqual(2, Program.Run([])); // usage
            Assert.AreEqual(1, Program.Run(
                ["/nonexistent/state.json", "--participation", "/nonexistent/p.json", "--user", "1"]));
        }
        finally
        {
            Console.SetError(original);
        }
    }
}
