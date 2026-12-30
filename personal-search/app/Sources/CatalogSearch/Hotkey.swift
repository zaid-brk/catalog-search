import Carbon.HIToolbox
import Foundation

/// One global shortcut. This needs no Accessibility permission.
@MainActor
final class Hotkey {
    enum Choice: String, CaseIterable, Identifiable {
        case shiftSpace = "Shift + Command + Space"
        case controlSpace = "Control + Option + Space"
        case letter = "Option + Command + J"
        case off = "Menu only"
        var id: String { rawValue }

        var keys: (code: Int, modifiers: Int)? {
            switch self {
            case .shiftSpace: (kVK_Space, shiftKey | cmdKey)
            case .controlSpace: (kVK_Space, controlKey | optionKey)
            case .letter: (kVK_ANSI_J, optionKey | cmdKey)
            case .off: nil
            }
        }

        var symbols: [String] {
            switch self {
            case .shiftSpace: ["⇧", "⌘", "Space"]
            case .controlSpace: ["⌃", "⌥", "Space"]
            case .letter: ["⌥", "⌘", "J"]
            case .off: ["Menu bar"]
            }
        }

        static var saved: Choice { UserDefaults.standard.string(forKey: "shortcut").flatMap(Choice.init) ?? .shiftSpace }
    }

    private var registered: EventHotKeyRef?
    private var handler: EventHandlerRef?
    private let action: () -> Void

    init(action: @escaping () -> Void) {
        self.action = action
        var type = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        InstallEventHandler(GetApplicationEventTarget(), { _, _, context in
            let hotkey = Unmanaged<Hotkey>.fromOpaque(context!).takeUnretainedValue()
            MainActor.assumeIsolated { hotkey.action() }
            return noErr
        }, 1, &type, Unmanaged.passUnretained(self).toOpaque(), &handler)
    }

    /// False when macOS refuses the shortcut. It allows one that another app also uses.
    func use(_ choice: Choice) -> Bool {
        if let registered { UnregisterEventHotKey(registered) }
        registered = nil
        guard let keys = choice.keys else { return true }
        return RegisterEventHotKey(UInt32(keys.code), UInt32(keys.modifiers), EventHotKeyID(signature: 0x43415453, id: 1),
                                   GetApplicationEventTarget(), 0, &registered) == noErr
    }
}
