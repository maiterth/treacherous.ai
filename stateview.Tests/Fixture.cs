using Treachery.Shared;

namespace TreacherousStateview.Tests;

/// <summary>
/// In-process game fixtures. Human users 1..6 sit at seats 0..5 and play
/// Yellow, Green, Black, Red, Blue, Grey.
/// </summary>
public static class Fixture
{
    public const int Version = 197;

    public static readonly Faction[] Factions =
    [
        Faction.Yellow, Faction.Green, Faction.Black, Faction.Red, Faction.Blue, Faction.Grey,
    ];

    public static readonly string[] Names = ["Alpha", "Bravo", "Crimson", "Delta", "Ember", "Fog"];

    public static Participation SixPlayers()
    {
        var part = new Participation();
        for (var i = 0; i < 6; i++) part.SeatedPlayers[i + 1] = i;
        part.Hosts.Add(1);
        return part;
    }

    /// <summary>
    /// Established game replayed to the Bidding phase of turn 1 (one card on
    /// the auction) — used for the bidding-prescience view tests.
    /// </summary>
    public static (Game Game, Participation Part) BiddingGame()
    {
        var (g, part) = SelectingFactionsGame();

        // SelectingFactions: everyone picks (seat order 0..5: Red, Green,
        // Black, Yellow, Blue, Orange).
        var seatFactions = new[] { Faction.Red, Faction.Green, Faction.Black, Faction.Yellow, Faction.Blue, Faction.Orange };
        for (var i = 0; i < 6; i++)
            Run(g, new FactionSelected { Seat = i, Faction = seatFactions[i], InitiatorPlayerName = Names[i] }, host: false);

        Run(g, new EndPhase { Initiator = Faction.Red }, host: true); // → TradingFactions
        Run(g, new EndPhase { Initiator = Faction.Red }, host: true); // → BluePredicting
        Run(g, new BluePrediction { Initiator = Faction.Blue, ToWin = Faction.Green, Turn = 5 }, host: false);
        AssertPhase(g, Phase.SelectingTraitors);

        // Every non-Black player designates their traitor.
        foreach (var p in g.Players.Where(p2 => p2.Faction != Faction.Black))
            Run(g, new TraitorsSelected { Initiator = p.Faction, SelectedTraitor = p.Traitors.First() }, host: false);
        AssertPhase(g, Phase.YellowSettingUp);

        // Yellow distributes 10 forces over three world locations.
        var yellow = g.GetPlayer(Faction.Yellow)!;
        var (l1, l2, l3) = (PickLocation(g, 24), PickLocation(g, 78), PickLocation(g, 63));
        Run(g, new PerformYellowSetup(g, Faction.Yellow)
        {
            ForceLocations = new Dictionary<Location, Battalion>
            {
                [l1] = new Battalion(Faction.Yellow, 4, 0, l1),
                [l2] = new Battalion(Faction.Yellow, 3, 0, l2),
                [l3] = new Battalion(Faction.Yellow, 3, 0, l3),
            },
        }, host: false);
        AssertPhase(g, Phase.DiallingStorm);

        // Turn 1 storm: both wheel houses dial.
        Run(g, new StormDialled { Initiator = Faction.Red, Amount = 12 }, host: false);
        Run(g, new StormDialled { Initiator = Faction.Orange, Amount = 3 }, host: false);

        // The host ends every remaining sub-phase (blow, charity, bidding).
        for (var i = 0; i < 10; i++)
        {
            if (g.CurrentPhase == Phase.Bidding) break;
            Run(g, new EndPhase { Initiator = Faction.Red }, host: true);
        }
        AssertPhase(g, Phase.Bidding);
        return (g, part);
    }

    private static Location PickLocation(Game g, int id) =>
        g.Map.Locations(true).First(l => l.Id == id);

    private static void AssertPhase(Game g, Phase expected)
    {
        if (g.CurrentPhase != expected)
            throw new InvalidOperationException($"expected phase {expected}, got {g.CurrentPhase}");
    }

    private static Game NewGame()
    {
        var part = SixPlayers();
        var g = new Game(Version, part);
        for (var i = 0; i < 6; i++) g.AddPlayer(i + 1, Names[i], i);
        return g;
    }

    /// <summary>
    /// Established game (no PlayersChooseFactions rule → random assignment →
    /// TradingFactions) with explicit FactionSelected events over the random
    /// result. Final phase: TradingFactions (30000).
    /// </summary>
    /// <summary>
    /// A BiddingGame advanced to the ShipAndMove main phase of turn 1
    /// (stopping at Phase.BeginningOfShipAndMove, before any ship/move):
    /// every bid is passed (bidding ends, the remaining cards return to the
    /// deck), no revival. Used for the movement-perspicacity view tests
    /// (spice deck top card; display oracle:
    /// Client/MapComponents/CardPiles.razor).
    /// </summary>
    public static (Game Game, Participation Part) ShipAndMoveGame()
    {
        var (g, part) = BiddingGame();

        for (var i = 0; i < 300 && g.CurrentMainPhase != MainPhase.ShipmentAndMove; i++)
        {
            switch (g.CurrentPhase)
            {
                case Phase.Bidding:
                    Run(g, new Bid
                    {
                        Initiator = g.BidSequence!.CurrentPlayer.Faction,
                        Passed = true,
                    }, host: false);
                    break;

                case Phase.NonOrangeShip:
                case Phase.OrangeShip:
                    Run(g, new Shipment
                    {
                        Initiator = g.ShipmentAndMoveSequence!.CurrentPlayer.Faction,
                        Passed = true,
                    }, host: false);
                    break;

                case Phase.NonOrangeMove:
                case Phase.OrangeMove:
                    Run(g, new Move
                    {
                        Initiator = g.ShipmentAndMoveSequence!.CurrentPlayer.Faction,
                        Passed = true,
                    }, host: false);
                    break;

                default:
                    Run(g, new EndPhase { Initiator = Faction.Red }, host: true);
                    break;
            }
        }

        if (g.CurrentMainPhase != MainPhase.ShipmentAndMove)
            throw new InvalidOperationException($"ShipAndMoveGame: stuck at {g.CurrentPhase}");
        return (g, part);
    }

    public static (Game Game, Participation Part) TradingFactionsGame()
    {
        var g = NewGame();
        Run(g, new EstablishPlayers
        {
            Settings = new GameSettings
            {
                NumberOfPlayers = 6,
                MaximumTurns = 10,
                AllowedFactionsInPlay = [.. Factions],
            },
            Seed = 20261122,
        }, host: true);

        for (var i = 0; i < 6; i++)
            Run(g, new FactionSelected
            {
                Seat = i,
                Faction = Factions[i],
                InitiatorPlayerName = Names[i],
            }, host: false);

        return (g, g.Participation);
    }

    /// <summary>Established game with rule 1011 → SelectingFactions (no choices yet).</summary>
    public static (Game Game, Participation Part) SelectingFactionsGame()
    {
        var g = NewGame();
        Run(g, new EstablishPlayers
        {
            Settings = new GameSettings
            {
                NumberOfPlayers = 6,
                MaximumTurns = 10,
                InitialRules = [Rule.PlayersChooseFactions],
                AllowedFactionsInPlay = [.. Factions],
            },
            Seed = 20261122,
        }, host: true);
        return (g, g.Participation);
    }

    public static void Run(Game g, GameEvent e, bool host)
    {
        e.Initialize(g);
        var msg = e.Execute(false, host);
        if (msg is not null)
            throw new InvalidOperationException($"{e.GetType().Name} failed: {msg}");
    }

    public static string StateString(Game g) => GameState.GetStateAsString(g);
}
