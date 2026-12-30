import AppKit
import Carbon.HIToolbox
import SwiftUI

/// Floats over the current app and takes the keyboard without activating this one,
/// so closing it returns to where the user was.
final class SearchPanel: NSPanel {
    var closed: () -> Void = {}

    override func orderOut(_ sender: Any?) {
        super.orderOut(sender)
        closed()
    }

    var handle: (NSEvent) -> Bool = { _ in false }

    override var canBecomeKey: Bool { true }

    override func sendEvent(_ event: NSEvent) {
        // Let an input method finish composing before Return or the arrows mean anything here.
        let composing = (firstResponder as? NSTextView)?.hasMarkedText() ?? false
        if event.type == .keyDown, !composing, handle(event) { return }
        super.sendEvent(event)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuDelegate {
    private let model = Model()
    private var item: NSStatusItem?
    private var hotkey: Hotkey?
    private var settings: NSWindow?
    private var copies: NSWindow?
    private var windows = Set<NSWindow>()
    private var timer: Timer?

    private lazy var panel: SearchPanel = {
        let panel = SearchPanel(contentRect: NSRect(x: 0, y: 0, width: 880, height: 560),
                                styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.isMovableByWindowBackground = true
        panel.hidesOnDeactivate = false
        panel.title = "Catalog Search"
        let content = NSHostingView(rootView: SearchView(model: model))
        content.sizingOptions = []
        content.frame = panel.frame
        panel.contentView = Frost(content)
        panel.delegate = self
        panel.handle = { [weak self] in self?.key($0) ?? false }
        return panel
    }()

    func applicationDidFinishLaunching(_: Notification) {
        model.close = { [weak self] in self?.panel.orderOut(nil) }
        model.showSearch = { [weak self] in self?.show() }
        model.showSettings = { [weak self] in self?.openSettings() }
        panel.closed = { [weak self] in self?.model.closed() }
        model.showWindow = { [weak self] in self?.present($0) }
        model.showCopies = { [weak self] in self?.openCopies() }
        NSApp.mainMenu = editMenu()

        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        let icon = NSImage(size: NSSize(width: 16, height: 16), flipped: false) { box in
            drawMark(in: box, lines: .black, mark: .black)
            return true
        }
        icon.isTemplate = true
        icon.accessibilityDescription = "Catalog Search"
        item.button?.image = icon
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu
        self.item = item

        let hotkey = Hotkey { [weak self] in self?.toggle() }
        self.hotkey = hotkey
        let works = hotkey.use(.saved)
        timer = .scheduledTimer(withTimeInterval: 300, repeats: true) { [model] _ in
            MainActor.assumeIsolated { _ = Task { await model.update() } }
        }
        timer?.tolerance = 60
        fit()
        if works { show() } else { openSettings() }
    }

    func applicationWillTerminate(_: Notification) { model.quit() }

    /// Opening the app again from Finder or the Dock opens the search bar.
    func applicationShouldHandleReopen(_: NSApplication, hasVisibleWindows: Bool) -> Bool {
        show()
        return false
    }

    private func toggle() {
        guard NSApp.modalWindow == nil else { return }
        panel.isVisible ? panel.orderOut(nil) : show()
    }

    /// Grows downward, so the search field stays where it is.
    private func fit() {
        var frame = panel.frame
        let height: CGFloat = model.compact ? 115 : 560
        frame.origin.y += frame.height - height
        frame.size.height = height
        if frame != panel.frame { panel.setFrame(frame, display: true) }
        withObservationTracking { _ = model.compact } onChange: { [weak self] in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.fit() } }
        }
    }

    @objc private func show() {
        let screen = NSScreen.screens.first { $0.frame.contains(NSEvent.mouseLocation) } ?? NSScreen.main
        if let area = screen?.visibleFrame {
            panel.setFrameOrigin(NSPoint(x: area.midX - panel.frame.width / 2,
                                         y: area.maxY - area.height * 0.16 - panel.frame.height))
        }
        panel.makeKeyAndOrderFront(nil)
        model.opened()
    }

    func windowDidResignKey(_ notification: Notification) {
        if notification.object as? NSWindow === panel { panel.orderOut(nil) }
    }

    @objc private func openSettings() {
        if settings == nil {
            let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 600, height: 460),
                                  styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
            window.title = "Catalog Search"
            window.isReleasedWhenClosed = false
            window.contentView = NSHostingView(rootView: SettingsView(model: model) { [weak self] in
                self?.hotkey?.use(.saved) ?? true
            })
            window.center()
            settings = window
        }
        panel.orderOut(nil)
        if let settings { present(settings) }
    }

    private func openCopies() {
        // A new window each time, so an old selection never comes back.
        copies?.close()
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 680, height: 480),
                              styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        window.title = "Copies"
        window.tabbingMode = .disallowed
        window.isReleasedWhenClosed = false
        window.contentView = NSHostingView(rootView: CopiesView(model: model))
        window.center()
        copies = window
        panel.orderOut(nil)
        present(window)
    }

    /// The app has a Dock icon only while one of its windows is open, so windows are easy to find again.
    private func present(_ window: NSWindow) {
        windows.insert(window)
        // Without this macOS may open it on another Space, where nobody sees it.
        window.collectionBehavior.insert(.moveToActiveSpace)
        window.delegate = self
        NSApp.setActivationPolicy(.regular)
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowWillClose(_ notification: Notification) {
        guard let window = notification.object as? NSWindow, windows.remove(window) != nil else { return }
        if windows.isEmpty { NSApp.setActivationPolicy(.accessory) }
    }

    private func key(_ event: NSEvent) -> Bool {
        let flags = event.modifierFlags.intersection([.command, .option, .control, .shift])
        switch (Int(event.keyCode), flags) {
        case (kVK_DownArrow, []): model.move(1)
        case (kVK_UpArrow, []): model.move(-1)
        case (kVK_Escape, _): model.back()
        case (kVK_Return, []), (kVK_ANSI_KeypadEnter, []): model.needsFolders ? model.choose() : model.open()
        case (kVK_Return, .command): model.ask()
        case (kVK_Return, .option): model.reveal()
        case (kVK_ANSI_Comma, .command): openSettings()
        default: return false
        }
        return true
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        menu.addItem(withTitle: "Search", action: #selector(show), keyEquivalent: "").target = self
        menu.addItem(withTitle: "Folders and Settings", action: #selector(openSettings), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Quit Catalog Search", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
    }

    /// Without a main menu, Command-C, V, A and Z do nothing in the search field.
    private func editMenu() -> NSMenu {
        let edit = NSMenu(title: "Edit")
        edit.addItem(withTitle: "Undo", action: Selector(("undo:")), keyEquivalent: "z")
        edit.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        edit.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        edit.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        edit.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        let window = NSMenu(title: "Window")
        window.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        window.addItem(withTitle: "Quit Catalog Search", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        let main = NSMenu()
        for menu in [edit, window] { main.addItem(withTitle: menu.title, action: nil, keyEquivalent: "").submenu = menu }
        return main
    }
}

@main
struct Main {
    @MainActor static func main() {
        if CommandLine.arguments.count == 3, CommandLine.arguments[1] == "--icon" {
            return writeIcon(to: CommandLine.arguments[2])
        }
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        withExtendedLifetime(delegate) { app.run() }
    }

    /// Used by build-app.sh.
    @MainActor static func writeIcon(to path: String) {
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 1024, pixelsHigh: 1024, bitsPerSample: 8,
                                      samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                                      bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        NSColor(srgbRed: 0.98, green: 0.985, blue: 0.985, alpha: 1).setFill()
        NSBezierPath(roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 185, yRadius: 185).fill()
        drawMark(in: NSRect(x: 262, y: 262, width: 500, height: 500), lines: NSColor(srgbRed: 0.08, green: 0.09, blue: 0.1, alpha: 1),
                 mark: NSColor(srgbRed: 1, green: 0.84, blue: 0.2, alpha: 1))
        try? bitmap.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: path))
    }
}
