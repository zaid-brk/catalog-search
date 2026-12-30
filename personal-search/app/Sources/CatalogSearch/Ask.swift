import FoundationModels

/// Why Ask cannot answer on this Mac right now. Nil when it can.
enum Ask {
    static var problem: String? {
        guard #available(macOS 26.0, *) else { return "Ask needs macOS 26 or later. Search works without it." }
        return switch SystemLanguageModel.default.availability {
        case .available: nil
        case .unavailable(.deviceNotEligible): "Ask does not work on this Mac. Search works without it."
        case .unavailable(.appleIntelligenceNotEnabled):
            "Ask needs Apple Intelligence. Turn it on in System Settings. Search works without it."
        case .unavailable(.modelNotReady): "Apple Intelligence is still getting ready. Try Ask again later. Search works now."
        case .unavailable: "Ask is not available right now. Search works without it."
        }
    }
}
