using System.Reflection;
using System.Text.Json;
using System.Text.Json.Serialization;
using Treachery.Shared;
using Treachery.Shared.Model;

namespace TreacherousStateview;

/// <summary>One legal action with field hints for constructing the `do` JSON.</summary>
public sealed class LegalAction
{
    public string Type { get; set; } = string.Empty;
    /// <summary>camelCase public settable properties (the primary `do` shape).</summary>
    public Dictionary<string, string> Fields { get; set; } = new();
    /// <summary>
    /// Non-public (and public) settable instance fields, exact names — mirrors
    /// the server's protocol serializer (GameEventJsonTypeInfoResolver).
    /// Best-effort; the authoritative check is the server's rejection message.
    /// </summary>
    public Dictionary<string, string> AdvancedFields { get; set; } = new();
}

/// <summary>
/// The per-user filtered view. `me` carries the viewer's own private data;
/// `players` is public-only; `log` redacts private-payload events
/// per-faction; `legalActions` is exactly what the server will accept.
/// </summary>
public sealed class View
{
    public int? Version { get; set; }
    public int? Phase { get; set; }
    public string? PhaseName { get; set; }
    public int? MainPhase { get; set; }
    public string? MainPhaseName { get; set; }
    public int? Turn { get; set; }
    public object? Me { get; set; }
    public List<object>? Players { get; set; }
    /// <summary>
    /// The public board — everything the reference client shows every player:
    /// map locations (visible ones) with neighbours/storm/occupation and the
    /// forces in each, leaders on the board (alive + public corpses), the
    /// storm sector, and public card-pile counts. No private data.
    /// </summary>
    public object? Board { get; set; }
    public List<LegalAction>? LegalActions { get; set; }
    public List<object>? Log { get; set; }
    public List<object>? Chat { get; set; }
    public JsonElement? GameInfo { get; set; }
    /// <summary>Informational (observer note, …).</summary>
    public string? Note { get; set; }
    /// <summary>Problem with the replay/state (partial view is still emitted).</summary>
    public string? Diagnostic { get; set; }
}

public static class ViewBuilder
{
    /// <summary>
    /// Serialization options mirroring the server's protocol serializer
    /// (JsonSerializerDefaults.Web + GameEventJsonTypeInfoResolver: camelCase,
    /// IncludeFields, non-public GameEvent fields).
    /// </summary>
    internal static readonly JsonSerializerOptions Options =
        GameEventJsonTypeInfoResolver.Configure(new JsonSerializerOptions(JsonSerializerDefaults.Web));

    /// <summary>
    /// Player DATA fields (field-backed properties only) for the viewer's own
    /// view. Computed/cross-player properties (AlliedPlayer, AlliedResources,
    /// ForcesInReserve, OccupiedLocations, NoFieldIsActive, …) are deliberately
    /// excluded — Player.AlliedPlayer embeds the ALLY's full private state, so
    /// object-graph serialization of `me` is forbidden.
    /// </summary>
    private static readonly string[] MeFields =
    [
        "Faction", "Seat", "Resources", "Extortion", "Bribes",
        "ResourcesAfterBidding", "BankedResources", "TransferableResources",
        "TreacheryCards", "KnownCards",
        "Traitors", "RevealedTraitors", "ToldTraitors", "ToldNonTraitors",
        "KnownNonTraitors", "DiscardedTraitors",
        "FaceDancers", "RevealedFaceDancers", "ToldFaceDancers", "ToldNonFaceDancers",
        "Leaders", "PredictedFaction", "PredictedTurn",
        "ForcesKilled", "SpecialForcesKilled", "TotalForcesKilledInBattle",
        "Ally", "SpecialKarmaPowerUsed", "TechTokens",
        "MostRecentlyRevivedLeader", "SkillsToChooseFrom", "HomeWorlds",
        "Nexus", "ForcesInLocations",
    ];

    /// <summary>Public-only Player data fields for the `players` array.</summary>
    private static readonly string[] PublicFields =
    [
        "Faction", "Seat", "Resources", "Ally",
        "ForcesInLocations", "Ambassadors", "TechTokens", "HomeWorlds", "Nexus",
        "ForcesKilled", "SpecialForcesKilled", "TotalForcesKilledInBattle",
    ];

    /// <summary>CLI entry: replay a serialized state and build the view.</summary>
    public static View Build(
        string stateJson,
        Participation participation,
        int userId,
        bool? isHost = null,
        string? gameInfoJson = null,
        string? chatJsonl = null)
    {
        var state = GameState.Load(stateJson);
        var host = isHost ?? participation.Hosts.Contains(userId);
        var error = Game.TryLoad(state, participation, false, host, out var game);
        if (game is null)
            return new View
            {
                Diagnostic = error is null ? "Game.TryLoad failed" : error.ToString(),
            };
        return BuildFromGame(game, participation, userId, host, gameInfoJson, chatJsonl);
    }

    /// <summary>Build the view for a replayed game (unit-test entry point).</summary>
    public static View BuildFromGame(
        Game game,
        Participation participation,
        int userId,
        bool isHost,
        string? gameInfoJson = null,
        string? chatJsonl = null)
    {
        var view = new View
        {
            Version = game.Version,
            Phase = (int)game.CurrentPhase,
            PhaseName = Enum.GetName(typeof(Phase), game.CurrentPhase),
            MainPhase = (int)game.CurrentMainPhase,
            MainPhaseName = Enum.GetName(typeof(MainPhase), game.CurrentMainPhase),
            Turn = game.CurrentTurn,
            Players = game.Players.Select(p => (object)PublicView(game, p)).ToList(),
            Chat = ParseChat(chatJsonl),
            GameInfo = string.IsNullOrWhiteSpace(gameInfoJson)
                ? null
                : JsonDocument.Parse(gameInfoJson).RootElement.Clone(),
        };

        if (!participation.SeatedPlayers.TryGetValue(userId, out var seat))
        {
            // Not in SeatedPlayers at all: true observer (e.g. `observe` of
            // another game).
            view.Me = new Dictionary<string, object?> { ["userId"] = userId, ["observer"] = true };
            view.LegalActions = [];
            view.Note = $"userId {userId} is not a seated player of this game (observer view)";
            view.Log = BuildLog(game, viewerFaction: null);
            view.Board = BuildBoard(game);
            return view;
        }

        var me = seat >= 0 ? game.Players.FirstOrDefault(p => p.Seat == seat) : null;
        if (me is null)
        {
            // Joined but no Player object at the seat yet (pre-start: the
            // creator sits at seat -1 until EstablishPlayers seats everyone).
            // The server still accepts this user's host actions
            // (ProcessGameEvent resolves isHost from the calling user), so
            // compute them with a null player — exactly like the server.
            view.Me = new Dictionary<string, object?>
            {
                ["userId"] = userId,
                ["seat"] = seat,
                ["seated"] = seat >= 0,
            };
            view.Diagnostic = seat < 0
                ? $"userId {userId} is joined but not seated yet (pre-start state; seat {seat})"
                : $"no player found at seat {seat} in the replayed game (pre-start state?)";
            // The engine handles a null player (host actions still apply).
            view.LegalActions = game.GetApplicableEvents(null, isHost).Select(Hint).ToList();
            view.Log = BuildLog(game, viewerFaction: null);
            view.Board = BuildBoard(game);
            return view;
        }

        view.Me = (object)MeView(game, me);
        view.LegalActions = game.GetApplicableEvents(me, isHost).Select(Hint).ToList();
        view.Log = BuildLog(game, (int)me.Faction);
        view.Board = BuildBoard(game);

        // Bidding prescience (display oracle: Client/OtherComponents/
        // ActionPanel.razor renders the bidding panel only in Phase.Bidding /
        // Phase.BlackMarketBidding; BiddingPanel.razor CardIsVisible): the top
        // card on the auction is shown to a seat that has bidding prescience
        // (Green, a Green ally with shared prescience, or a public White
        // auction). Outside those phases the next card on the pile must stay
        // hidden (review finding 2026-11-23: it was over-exposed in
        // WaitingForNextBiddingRound). For every other seat the card stays
        // hidden.
        if (game.CurrentPhase is Phase.Bidding or Phase.BlackMarketBidding)
        {
            var auctionTop = game.CardsOnAuction?.Top;
            if (auctionTop is not null && game.HasBiddingPrescience(me))
            {
                var meView = (Dictionary<string, object?>)view.Me;
                meView["cardOnAuction"] = auctionTop;
                meView["cardOnAuctionNumber"] = game.CardNumber;
            }
        }

        // Movement prescience (display oracle: Client/MapComponents/
        // CardPiles.razor + PlayerPanel.razor): during ShipAndMove the top
        // card of the Spice Deck is shown to a seat that has resource-deck
        // prescience (Green, a Green ally with shared prescience, or a
        // ShareResourceDeckPrescience deal), so the house can place against
        // the next spice blow. The deck count is always public (board).
        if (game.CurrentMainPhase == MainPhase.ShipmentAndMove &&
            game.ResourceCardDeck?.Top is { } spiceTop &&
            game.HasResourceDeckPrescience(me))
        {
            // Projected: ResourceCard references map-graph objects
            // (Location <-> Territory cycle) the view's JSON serializer
            // cannot handle (no ReferenceHandler) — same reason as
            // HomeWorldsView/ForcesInLocationsView.
            ((Dictionary<string, object?>)view.Me)["resourceDeckTopCard"] = ResourceCardView(spiceTop);
        }
        return view;
    }

    // ------------------------------------------------------------------ views

    private static Dictionary<string, object?> MeView(Game game, Player p)
    {
        var d = PlayerDict(p, MeFields);
        d["name"] = p.Name;
        d["userId"] = game.UserIdInSeat(p.Seat);
        return d;
    }

    private static Dictionary<string, object?> PublicView(Game game, Player p)
    {
        var d = PlayerDict(p, PublicFields);
        d["name"] = p.Name;
        var userId = game.UserIdInSeat(p.Seat);
        d["userId"] = userId >= 0 ? userId : null;
        return d;
    }

    private static Dictionary<string, object?> PlayerDict(Player p, string[] fields)
    {
        var d = new Dictionary<string, object?>();
        foreach (var field in fields)
        {
            var value = field switch
            {
                // Map-graph objects (Location.Territory.Locations... cycle):
                // project to plain data — locationId is the stable key the
                // client UI resolves to a name via skin data.
                "HomeWorlds" => (object?)HomeWorldsView(p),
                "ForcesInLocations" => ForcesInLocationsView(p),
                _ => PropValue(p, field),
            };
            d[Camel(field)] = value;
        }
        return d;
    }

    private static object? PropValue(Player p, string field)
    {
        var prop = typeof(Player).GetProperty(field)
            ?? throw new InvalidOperationException($"Player.{field} not found");
        return prop.GetValue(p);
    }

    private static List<object?> HomeWorldsView(Player p) =>
        p.HomeWorlds.Select(hw => (object?)new Dictionary<string, object?>
        {
            ["locationId"] = hw.Id,
            ["world"] = hw.World,
            ["threshold"] = hw.Threshold,
            ["isHomeOfNormalForces"] = hw.IsHomeOfNormalForces,
            ["isHomeOfSpecialForces"] = hw.IsHomeOfSpecialForces,
            ["resourceAmount"] = hw.ResourceAmount,
            ["faction"] = hw.Faction,
        }).ToList();

    private static List<object?> ForcesInLocationsView(Player p) =>
        p.ForcesInLocations.Select(kvp => (object?)new Dictionary<string, object?>
        {
            ["locationId"] = kvp.Key.Id,
            ["faction"] = kvp.Value.Faction,
            ["amountOfForces"] = kvp.Value.AmountOfForces,
            ["amountOfSpecialForces"] = kvp.Value.AmountOfSpecialForces,
        }).ToList();

    /// <summary>
    /// Projects a <see cref="ResourceCard"/> to plain data. The card
    /// references map-graph objects (Location ↔ Territory cycle) that the
    /// view's JSON serializer cannot handle (no ReferenceHandler) — same
    /// reason as HomeWorldsView/ForcesInLocationsView. locationId is the
    /// stable key the client UI resolves to a name via skin data.
    /// </summary>
    private static Dictionary<string, object?> ResourceCardView(ResourceCard card) =>
        new()
        {
            ["skinId"] = card.SkinId,
            ["isSandTrout"] = card.IsSandTrout,
            ["isGreatMaker"] = card.IsGreatMaker,
            ["isLittleMaker"] = card.IsLittleMaker,
            ["isShaiHulud"] = card.IsShaiHulud,
            ["isSpiceBlow"] = card.IsSpiceBlow,
            ["isDiscovery"] = card.IsDiscovery,
            ["locationId"] = card.Location?.Id,
            ["location2Id"] = card.Location2?.Id,
            ["discoveryLocationId"] = card.DiscoveryLocation?.Id,
        };

    // ------------------------------------------------------------------- log

    private static List<object> BuildLog(Game game, int? viewerFaction)
    {
        var log = new List<object>();
        for (var i = 0; i < game.History.Count; i++)
        {
            var e = game.History[i];
            var type = e.GetType().Name;
            if (Redaction.IsRedacted(type, viewerFaction))
            {
                log.Add(new Dictionary<string, object?>
                {
                    ["nr"] = i,
                    ["type"] = type,
                    ["time"] = e.Time,
                    ["redacted"] = true,
                });
            }
            else
            {
                var payload = JsonSerializer.SerializeToElement(e, Options);
                var strip = Redaction.StrippedFieldsFor(type);
                if (strip is not null && payload.ValueKind == JsonValueKind.Object)
                    payload = JsonSerializer.SerializeToElement(
                        payload.EnumerateObject()
                            .Where(p => !strip.Contains(p.Name))
                            .ToDictionary(p => p.Name, p => p.Value.Clone()));
                log.Add(new Dictionary<string, object?>
                {
                    ["nr"] = i,
                    ["type"] = type,
                    ["time"] = e.Time,
                    ["payload"] = payload,
                });
            }
        }
        return log;
    }

    // --------------------------------------------------------------- board

    /// <summary>
    /// The public board — everything the reference client shows every player
    /// and observer: visible map locations with neighbours/storm/occupation
    /// and the forces in each, leaders on the board (alive + public corpses),
    /// the storm sector, and public card-pile counts. Reads the same Shared
    /// Map/Game objects the client renders; no private data.
    /// </summary>
    private static object BuildBoard(Game game)
    {
        var locations = new List<object?>();
        foreach (var l in game.Map.Locations(true).OrderBy(l2 => l2.Id))
        {
            // Discovery visibility: undiscovered/undeployed locations are not
            // on the board (AttachedLocation.Visible; the HiddenMobileStronghold
            // is visible to everyone while deployed — Grey moves it, they do
            // not exclusively see it).
            if (!l.Visible)
                continue;

            var loc = new Dictionary<string, object?>
            {
                ["locationId"] = l.Id,
                ["sector"] = l.Sector,
                ["territory"] = l.Territory.Id,
                ["neighbours"] = l.Neighbours.Select(n => (object)n.Id).ToList(),
                ["isHomeworld"] = l.IsHomeworld,
                ["isStronghold"] = l.IsStronghold,
                ["isProtectedFromStorm"] = l.IsProtectedFromStorm,
                // Public: the reference client shows per-location spice on the
                // map (Client/MapComponents/ResourcesOnPlanet.razor).
                ["resources"] = game.ResourcesOnPlanet.GetValueOrDefault(l, 0),
                ["storm"] = game.IsInStorm(l),
            };
            if (l is Homeworld hw)
            {
                loc["homeworldOf"] = hw.Faction;
                var occupier = game.OccupierOf(hw.World);
                loc["occupier"] = occupier is null ? null : (object)occupier.Faction;
            }
            loc["forces"] = game.BattalionsIn(l).Select(b => (object)new Dictionary<string, object?>
            {
                ["faction"] = b.Faction,
                ["amountOfForces"] = b.AmountOfForces,
                ["amountOfSpecialForces"] = b.AmountOfSpecialForces,
            }).ToList();
            locations.Add(loc);
        }

        var leaders = new List<object?>();
        foreach (var (hero, state) in game.LeaderState)
        {
            if (hero is not Leader leader) continue;
            // Face-down dead leaders (face-dancer deaths) stay hidden; dead
            // leaders are public (corpses on the board); only leaders on the
            // board are shown.
            if (!state.Alive && state.IsFaceDownDead) continue;
            if (state.Alive && state.CurrentTerritory is null) continue;
            leaders.Add(new Dictionary<string, object?>
            {
                ["id"] = leader.Id,
                ["faction"] = leader.Faction,
                ["heroType"] = leader.HeroType,
                ["alive"] = state.Alive,
                ["territory"] = state.CurrentTerritory is null ? null : (object)state.CurrentTerritory.Id,
                ["inFrontOfShield"] = state.InFrontOfShield,
            });
        }

        return new Dictionary<string, object?>
        {
            ["stormSector"] = game.SectorInStorm,
            ["locations"] = locations,
            ["leaders"] = leaders,
            ["piles"] = new Dictionary<string, object?>
            {
                ["resourceDeck"] = game.ResourceCardDeck?.Items.Count ?? 0,
            },
        };
    }

    // ------------------------------------------------------------- field hints

    /// <summary>
    /// Field hints for one event type, mirroring the server's protocol
    /// resolver: camelCase public settable properties + (non-)public settable
    /// instance fields with exact names (skipping CompilerGenerated and
    /// [JsonIgnore]; [JsonPropertyName] overrides the name).
    /// </summary>
    public static LegalAction Hint(Type eventType)
    {
        var la = new LegalAction { Type = eventType.Name };

        foreach (var prop in eventType.GetProperties(BindingFlags.Public | BindingFlags.Instance))
        {
            if (!prop.CanWrite) continue;
            if (prop.IsDefined(typeof(JsonIgnoreAttribute))) continue;
            la.Fields[JsonName(prop, Camel(prop.Name))] = Describe(prop.PropertyType);
        }

        for (var t = eventType; t != null && t != typeof(object); t = t.BaseType)
        {
            foreach (var field in t.GetFields(
                BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance | BindingFlags.DeclaredOnly))
            {
                if (field.IsDefined(typeof(System.Runtime.CompilerServices.CompilerGeneratedAttribute))) continue;
                if (field.IsDefined(typeof(JsonIgnoreAttribute))) continue;
                // System.Text.Json sets private fields — including readonly
                // ones (the protocol replay relies on it), so do not skip
                // IsInitOnly here.
                la.AdvancedFields[JsonName(field, field.Name)] = Describe(field.FieldType);
            }
        }

        return la;
    }

    private static string JsonName(MemberInfo member, string fallback)
        => member.GetCustomAttribute<JsonPropertyNameAttribute>()?.Name ?? fallback;

    private static string Camel(string s)
        => s.Length == 0 ? s : char.ToLowerInvariant(s[0]) + s[1..];

    private static string Describe(Type t)
    {
        if (t == typeof(bool)) return "bool";
        if (t == typeof(int)) return "int";
        if (t == typeof(string)) return "string";
        if (t.IsEnum) return $"{t.Name} (enum number)";
        if (t.IsArray) return $"array of {Describe(t.GetElementType()!)}";
        if (t.IsGenericType && t.GetGenericTypeDefinition() == typeof(Dictionary<,>))
            return $"dictionary of {Describe(t.GetGenericArguments()[0])} to {Describe(t.GetGenericArguments()[1])}";
        if (t.IsGenericType) return $"list of {Describe(t.GetGenericArguments()[0])}";
        return t.Name;
    }

    // ------------------------------------------------------------------ chat

    private static List<object> ParseChat(string? chatJsonl)
    {
        var list = new List<object>();
        if (string.IsNullOrWhiteSpace(chatJsonl)) return list;
        foreach (var line in chatJsonl.Split('\n'))
        {
            var l = line.Trim();
            if (l.Length == 0) continue;
            try
            {
                list.Add(JsonSerializer.Deserialize<object>(l, Options)!);
            }
            catch (JsonException)
            {
                list.Add(new Dictionary<string, object?> { ["raw"] = l });
            }
        }
        return list;
    }
}
