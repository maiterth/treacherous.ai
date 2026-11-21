namespace TreacherousStateview;

/// <summary>
/// Per-faction redaction of private-payload events in the view's log — an
/// exact port of the Sprint 1 Python client's semantics
/// (treacherous_ai/client.py: REDACTED_TYPES + PER_FACTION_PRIVATE, verified
/// against Shared/Events/ on 2026-11-21, extended 2026-11-22 after review:
/// Battle plans are secret until the battle resolves — the reference client
/// only shows "X finalize their battle plan" while planning — and
/// KarmaPrescience and Prescience are Green-only (Game_Events.cs /
/// Prescience.cs), not Blue-only.
/// An event is shown to viewer V iff it is not in REDACTED_TYPES, or V's own
/// faction has the carve-out for it. Over-redaction is the safe direction
/// (private data hidden, never added).
/// </summary>
public static class Redaction
{
    private static readonly HashSet<string> RedactedTypes = new()
    {
        // traitors / face dancer
        "TraitorsSelected", "TraitorDiscarded", "MulliganPerformed",
        "FaceDanced", "FaceDancerReplaced", "FaceDancerRevealed",
        // battle plans: secret until resolution (public facts remain in the
        // current state: BattleConcluded outcome + forces on the board)
        "Battle",
        // hidden cards / hand state
        "CardGiven", "ReplacedCardWon", "Discarded", "DiscardedSearched",
        "DiscardedTaken", "CardsDetermined", "CardTraded", "SkillAssigned",
        "NexusCardDrawn", "NexusPlayed",
        // blue
        "BluePrediction", "ClairVoyancePlayed", "ClairVoyanceAnswered",
        // green — battle prescience (Prescience.cs MayUsePrescience)
        "Prescience",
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
        // second edition: card returned to the recipient's hand (SE disabled locally)
        "VendettaCardReturned",
    };

    // viewer faction ordinal -> event types that faction may see (its private info)
    private static readonly Dictionary<int, HashSet<string>> PerFactionPrivate = new()
    {
        [20] = new() { "KarmaPrescience", "Prescience" },
        [60] = new() { "BluePrediction", "ClairVoyancePlayed", "ClairVoyanceAnswered" },
        [70] = new() { "GreySelectedStartingCard", "GreySwappedCardOnBid", "GreyRemovedCardFromAuction" },
        [100] = new() { "WhiteGaveCard", "WhiteSpecifiesAuction", "WhiteAnnouncesAuction",
                        "WhiteAnnouncesBlackMarket", "WhiteRevealedNoField", "WhiteKeepsUnsoldCard",
                        "KarmaWhiteBuy" },
        [30] = new() { "BlackMarketBid" },
        [40] = new() { "RedBidSupport" },
    };

    /// <summary>
    /// Private fields stripped from the payload of non-redacted event types
    /// (the reference client's log message names them not; the event itself
    /// stays visible): BattleConcluded's traitor replacement, the specific
    /// karma card instance used in Bid/Shipment (the use is announced, the
    /// instance is not), and a player's private automation settings.
    /// Payload property names are as serialized (fields keep exact names,
    /// properties are camelCase).
    /// </summary>
    private static readonly Dictionary<string, HashSet<string>> StrippedFields = new()
    {
        ["BattleConcluded"] = new() { "_newTraitorId", "_traitorToReplaceId" },
        ["Bid"] = new() { "_karmaCardId" },
        ["Shipment"] = new() { "_karmaCardId" },
        ["AutomationConfigured"] = new()
        {
            "automationRuleId", "action", "ruleType",
            "biddingAboveAmount", "biddingWinningFaction",
        },
    };

    public static bool IsRedacted(string eventType, int? viewerFaction)
    {
        if (!RedactedTypes.Contains(eventType)) return false;
        if (viewerFaction is not int faction) return true;
        return !PerFactionPrivate.TryGetValue(faction, out var carveOut)
               || !carveOut.Contains(eventType);
    }

    public static HashSet<string>? StrippedFieldsFor(string eventType)
        => StrippedFields.TryGetValue(eventType, out var fields) ? fields : null;

    // Read-only snapshots for the parity tests.
    public static IReadOnlyCollection<string> AllRedactedTypes() => RedactedTypes;
    public static IReadOnlyDictionary<int, IReadOnlyCollection<string>> AllCarveOuts()
        => PerFactionPrivate.ToDictionary(kv => kv.Key, kv => (IReadOnlyCollection<string>)kv.Value);
}
