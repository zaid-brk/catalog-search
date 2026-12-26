import AppKit
import Observation

@Observable @MainActor
final class Model {
    enum Page { case documents, thinking, answer(Answer), passages(Passages) }

    var text = "" { didSet { if text != oldValue { edited() } } }
    private(set) var page = Page.documents
    private(set) var found = [Document]()
    private(set) var corrected = [String: String]()
    private(set) var searched = ""
    var selection: String?
    private(set) var message: String?

    private(set) var status: Status?
    private(set) var ready: Bool
    private(set) var work: String?
    private(set) var problem: String?
    private(set) var skipped = [String]()
    private(set) var checked: Date?

    /// Changes each time the panel opens, so the field takes focus.
    private(set) var openings = 0

    @ObservationIgnored var close: () -> Void = {}
    @ObservationIgnored var showSettings: () -> Void = {}
    @ObservationIgnored var showWindow: (NSWindow) -> Void = { _ in }
    @ObservationIgnored let setup: Setup
    @ObservationIgnored private let engine: Engine
    @ObservationIgnored private var searching = false
    @ObservationIgnored private var shown = ""
    @ObservationIgnored private var asked = 0
    @ObservationIgnored private var running: Process?

    init(setup: Setup = .shared) {
        self.setup = setup
        engine = Engine(setup: setup)
        ready = setup.ready
    }

    var query: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// With nothing to show, only the search bar is on screen.
    var compact: Bool {
        guard ready, query.isEmpty, message == nil, case .documents = page else { return false }
        return true
    }

    /// Everything the arrow keys can reach on the current page.
    var rows: [String] {
        switch page {
        case .documents, .thinking: found.map(\.id)
        case .answer(let answer): Self.unique(answer.sources + answer.conflicts).map(\.id)
        case .passages(let passages): passages.passages.map(\.id)
        }
    }

    static func unique(_ places: [Place]) -> [Place] {
        var seen = Set<String>()
        return places.filter { seen.insert($0.id).inserted }
    }

    var document: Document? { found.first { $0.id == selection } }

    // MARK: Searching

    func opened() {
        openings += 1
        guard ready else { return }
        if checked.map({ $0.timeIntervalSinceNow < -30 }) ?? true { Task { await update() } }
        // Loads the search model before the first query.
        if status == nil { Task { await readStatus() } }
    }

    private func edited() {
        asked += 1
        if case .thinking = page { engine.cancel() }
        page = .documents
        message = nil
        find()
    }

    private func find() {
        guard ready, !searching else { return }
        searching = true
        Task {
            // One search at a time. Letters typed meanwhile become the next one.
            while query != searched {
                let wanted = query
                if wanted.isEmpty {
                    show(Documents(corrected: [:], documents: []), for: wanted)
                    break
                }
                switch await engine.request("find", wanted) {
                case .documents(let result): show(result, for: wanted)
                case .cancelled: continue
                case .failed(let text):
                    show(Documents(corrected: [:], documents: []), for: wanted)
                    message = text
                default: searched = wanted
                }
            }
            searching = false
        }
    }

    private func show(_ result: Documents, for wanted: String) {
        searched = wanted
        found = result.documents
        corrected = result.corrected
        guard case .documents = page else { return }
        // Keep the selected document when an index update repeats the same search.
        if document == nil || shown != wanted { selection = found.first?.id }
        shown = wanted
    }

    func ask() {
        guard ready, !query.isEmpty else { return }
        if case .thinking = page { return }
        page = .thinking
        message = nil
        asked += 1
        let turn = asked
        Task {
            let reply = await engine.request("ask", query)
            guard turn == asked else { return }
            switch reply {
            case .answer(let answer): page = .answer(answer)
            case .passages(let passages): page = .passages(passages)
            case .documents(let result):
                page = .documents
                show(result, for: query)
            case .failed(let text):
                page = .documents
                message = text
            default: page = .documents
            }
            selection = rows.first
        }
    }

    // MARK: Keys

    func move(_ step: Int) {
        let rows = rows
        guard !rows.isEmpty else { return }
        let now = rows.firstIndex { $0 == selection } ?? (step > 0 ? -1 : rows.count)
        selection = rows[min(max(now + step, 0), rows.count - 1)]
    }

    func back() {
        if case .documents = page { return close() }
        if case .thinking = page { engine.cancel() }
        asked += 1
        page = .documents
        if document == nil { selection = found.first?.id }
    }

    func open(_ target: String? = nil) {
        guard let target = target ?? selection else { return }
        let words = words(target)
        Task {
            switch await engine.request("open", target) {
            case .open(let opening):
                close()
                launch(opening, words)
            case .failed(let text): message = text
            default: break
            }
        }
    }

    func reveal() {
        guard let target = selection else { return }
        Task {
            switch await engine.request("open", target) {
            case .open(let opening):
                close()
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: opening.path)])
            case .failed(let text): message = text
            default: break
            }
        }
    }

    private func launch(_ opening: Opening, _ words: [String]) {
        let file = URL(fileURLWithPath: opening.path)
        if let page = opening.page.flatMap({ Int($0) }), let window = Reader.window(for: file, page: page, words: words) {
            showWindow(window)
        } else {
            NSWorkspace.shared.open(file)
        }
    }

    /// Matched words of a result on the current page.
    private func words(_ target: String) -> [String] {
        let places: [Place] = switch page {
        case .documents, .thinking: found.flatMap { [$0.best] + $0.more }
        case .answer(let answer): answer.sources + answer.conflicts
        case .passages(let passages): passages.passages
        }
        return places.first { $0.id == target }?.words ?? []
    }

    // MARK: The index

    private func readStatus() async {
        switch await engine.request("status") {
        case .status(let value): status = value
        case .failed(let text): problem = text
        default: break
        }
    }

    /// Runs one index command at a time and refreshes what is on screen.
    private func tool(_ label: String?, _ arguments: [String]) async {
        guard running == nil else { return }
        work = label
        problem = nil
        do {
            let lines = try await setup.run(arguments) { running = $0 }
            skipped = lines.filter { $0.hasPrefix("Skipped ") }.map { String($0.dropFirst(8)) }
            checked = .now
        } catch let failure as Failure {
            problem = failure.message
        } catch {
            problem = "The search tool is missing. Build the app again."
        }
        running = nil
        work = nil
        ready = setup.ready
        guard ready else { return }
        await readStatus()
        if case .documents = page {
            searched = ""
            find()
        }
    }

    func update() async {
        guard ready else { return }
        await tool(nil, ["update", setup.index.path])
    }

    func add(_ urls: [URL]) async {
        guard let first = urls.first else { return }
        if ready {
            for url in urls {
                await tool("Reading \(url.lastPathComponent)", ["add", setup.index.path, url.path])
                if problem != nil { return }
            }
        } else {
            try? FileManager.default.createDirectory(at: setup.index.deletingLastPathComponent(), withIntermediateDirectories: true,
                                                     attributes: [.posixPermissions: 0o700])
            let names = urls.count == 1 ? first.lastPathComponent : "\(urls.count) folders"
            await tool("Reading \(names)", ["index", first.path, setup.index.path] + urls.dropFirst().flatMap { ["--also", $0.path] })
        }
    }

    func remove(_ source: Source) async {
        await tool("Removing \(URL(fileURLWithPath: source.path).lastPathComponent)", ["remove", setup.index.path, source.path])
    }

    func quit() {
        running?.interrupt()
        engine.stop()
    }

    /// Folders that usually hold far more than someone means to pick.
    nonisolated static func isBroad(_ url: URL) -> Bool {
        let path = url.standardizedFileURL.resolvingSymlinksInPath().path
        let home = URL.homeDirectory.resolvingSymlinksInPath().path
        return (home + "/").hasPrefix(path == "/" ? path : path + "/")
            || ["Desktop", "Documents", "Downloads", "Library", "Pictures", "Movies", "Music"].contains { path == home + "/" + $0 }
            || path == "/Volumes" || url.deletingLastPathComponent().path == "/Volumes"
    }

    func choose() {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = true
        panel.allowsMultipleSelection = true
        panel.prompt = "Search these"
        panel.message = "Choose folders or files to search. They are only read."
        showSettings()
        guard panel.runModal() == .OK else { return }
        // With nothing selected, the dialog returns the folder it is showing.
        let broad = panel.urls.filter(Self.isBroad)
        if !broad.isEmpty {
            let alert = NSAlert()
            alert.messageText = "Search everything in \(broad.map(\.lastPathComponent).joined(separator: ", "))?"
            alert.informativeText = "This reads every supported file inside. You can pick smaller folders instead."
            alert.addButton(withTitle: "Cancel")
            alert.addButton(withTitle: "Search everything")
            guard alert.runModal() == .alertSecondButtonReturn else { return }
        }
        Task { await add(panel.urls) }
    }
}
