import AppKit
import Observation

@Observable @MainActor
final class Model {
    enum Page { case documents, thinking, answer(Answer), passages(Passages) }

    var text = "" { didSet { if text != oldValue { edited() } } }
    private(set) var page = Page.documents
    private(set) var found = [Document]()
    private(set) var corrected = [String: String]()
    private(set) var closeMatch = true
    private(set) var searched = ""
    var selection: String?
    private(set) var message: String?

    private(set) var status: Status?
    private(set) var ready: Bool
    private(set) var work: String?
    /// A background check is running. It never blocks adding or removing.
    private(set) var checking = false
    private(set) var problem: String?
    private(set) var progress: Progress?
    private(set) var skipped = [String]()
    /// What was left out without an error, such as files of unsupported types.
    private(set) var ignored: String?
    private(set) var checked: Date?

    /// Nil until the first look.
    private(set) var copies: [Copies]?
    /// Paths ticked in the Copies window.
    private(set) var chosen = Set<String>()
    private(set) var moving = false
    /// What happened the last time files were moved.
    private(set) var moved: String?

    /// Changes each time the panel opens, so the field takes focus.
    private(set) var openings = 0

    /// False until the first document is opened from a search. Until then the panel shows the keys.
    private(set) var learned = UserDefaults.standard.bool(forKey: "learned")

    /// Ask is off until it is turned on in Settings. Turning it off drops an answer on screen or on its way.
    var asks = UserDefaults.standard.bool(forKey: "ask") {
        didSet {
            if asks { return }
            if case .documents = page { return }
            back()
        }
    }

    @ObservationIgnored var close: () -> Void = {}
    @ObservationIgnored var showSearch: () -> Void = {}
    @ObservationIgnored var showSettings: () -> Void = {}
    @ObservationIgnored var showWindow: (NSWindow) -> Void = { _ in }
    @ObservationIgnored var showCopies: () -> Void = {}
    @ObservationIgnored var trash: (URL) throws -> Void = { try FileManager.default.trashItem(at: $0, resultingItemURL: nil) }
    @ObservationIgnored var askProblem: () -> String? = { Ask.problem }
    @ObservationIgnored let setup: Setup
    @ObservationIgnored private let engine: Engine
    @ObservationIgnored private var searching = false
    @ObservationIgnored private var shown = ""
    @ObservationIgnored private var asked = 0
    @ObservationIgnored private var stale = false
    @ObservationIgnored private var whenFound: (() -> Void)?
    @ObservationIgnored private var running: Process?
    @ObservationIgnored private var commands: Task<Void, Never>?
    @ObservationIgnored private var pending = 0
    @ObservationIgnored private var removing = [String]()
    @ObservationIgnored private var interrupted = false
    @ObservationIgnored private var keepProblem = false

    init(setup: Setup = .shared) {
        self.setup = setup
        engine = Engine(setup: setup)
        ready = setup.ready
        try? setup.sweep()
    }

    var query: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    /// With nothing to show, only the search bar is on screen.
    var compact: Bool {
        guard !needsFolders, learned, query.isEmpty, message == nil, case .documents = page else { return false }
        return true
    }

    /// Nothing can be found until a folder with readable documents is added.
    var needsFolders: Bool { !ready || status?.documents == 0 }

    /// The reason an index is empty, when there is one.
    var trouble: String? {
        if let problem { return problem }
        guard let sources = status?.sources, !sources.isEmpty, needsFolders else { return nil }
        func names(_ sources: [Source]) -> String {
            sources.map { URL(fileURLWithPath: $0.path).lastPathComponent }.joined(separator: ", ")
        }
        let locked = sources.filter { $0.denied == true }, missing = sources.filter(\.missing)
        if !locked.isEmpty { return "No permission to read \(names(locked))." }
        if !missing.isEmpty { return "\(names(missing)) was not found. Put it back, or choose another folder." }
        return "Nothing to search in \(names(sources))."
    }

    /// macOS or the file's permissions keep the app out.
    var denied: Bool {
        problem?.hasPrefix("No permission") == true || status?.sources.contains { $0.denied == true } == true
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

    /// A Return still waiting for results must not open anything once the bar is gone.
    func closed() { whenFound = nil }

    private func edited() {
        asked += 1
        if case .thinking = page { engine.cancel() }
        page = .documents
        message = nil
        whenFound = nil
        find()
    }

    private func find() {
        guard ready, !searching else { return }
        searching = true
        Task {
            // One search at a time. Letters typed meanwhile become the next one.
            while query != searched || stale {
                let wanted = query
                stale = false
                if wanted.isEmpty {
                    show(Documents(corrected: [:], close: true, documents: []), for: wanted)
                    break
                }
                switch await engine.request("find", wanted) {
                case .documents(let result): show(result, for: wanted)
                case .cancelled: continue
                case .failed(let text):
                    show(Documents(corrected: [:], close: true, documents: []), for: wanted)
                    if wanted == query { message = text }
                default: searched = wanted
                }
            }
            searching = false
            whenFound?()
            whenFound = nil
        }
    }

    private func show(_ result: Documents, for wanted: String) {
        searched = wanted
        // A search may finish after the index was cleared.
        found = result.documents.filter { document in
            setup.ready && !removing.contains { document.best.path == $0 || document.best.path.hasPrefix($0 + "/") }
        }
        corrected = result.corrected
        closeMatch = result.close
        guard case .documents = page else { return }
        // Keep the selected document when an index update repeats the same search.
        if document == nil || shown != wanted { selection = found.first?.id }
        shown = wanted
    }

    func ask() {
        guard asks, !needsFolders, !query.isEmpty else { return }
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
            case .passages(let passages):
                // The tool only knows that Apple's model did not start. The app knows why.
                let reason = passages.status.hasPrefix("On-device Apple model unavailable") ? askProblem() : nil
                page = .passages(Passages(status: reason ?? passages.status, passages: passages.passages))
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
        whenFound = nil
        if case .documents = page { return close() }
        if case .thinking = page { engine.cancel() }
        asked += 1
        page = .documents
        if document == nil { selection = found.first?.id }
    }

    func open(_ target: String? = nil) {
        // Return pressed right after typing means the new results, not the old ones.
        if target == nil, searching, query != searched, case .documents = page { return whenFound = { self.open() } }
        guard let target = target ?? selection else { return }
        let words = words(target)
        Task {
            switch await engine.request("open", target) {
            case .open(let opening):
                learned = true
                UserDefaults.standard.set(true, forKey: "learned")
                close()
                launch(opening, words)
            case .failed(let text): message = text
            default: break
            }
        }
    }

    func reveal() {
        if searching, query != searched, case .documents = page { return whenFound = { self.reveal() } }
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

    // MARK: Copies

    /// Finds exact copies. With a path, the group holding that file comes first.
    func findCopies(first path: String? = nil) async {
        guard case .copies(let found) = await engine.request("copies") else { return }
        copies = found.filter { $0.files.contains { $0.path == path } } + found.filter { !$0.files.contains { $0.path == path } }
        // Keep ticks that still make sense. A group with every copy ticked starts over.
        chosen = found.reduce(into: []) { kept, group in
            let paths = Set(group.files.map(\.path)), ticked = chosen.intersection(paths)
            if ticked != paths { kept.formUnion(ticked) }
        }
    }

    /// The one copy left unticked in its group, which cannot be ticked.
    func stays(_ file: Copies.File, in group: Copies) -> Bool {
        !chosen.contains(file.path) && group.files.allSatisfy { $0.path == file.path || chosen.contains($0.path) }
    }

    func choose(_ file: Copies.File, in group: Copies, _ on: Bool) {
        moved = nil
        if !on { chosen.remove(file.path) } else if !stays(file, in: group) { chosen.insert(file.path) }
    }

    func reviewCopies(first path: String? = nil) {
        moved = nil
        chosen = []
        showCopies()
        Task { await findCopies(first: path) }
    }

    /// Nothing moves unless every file still matches and a copy of each one stays.
    func moveToTrash(_ paths: [String]) async {
        guard !moving, let list = try? JSONEncoder().encode(paths) else { return }
        moving = true
        switch await engine.request("removable", String(decoding: list, as: UTF8.self)) {
        case .removable(let checked) where Set(checked) == Set(paths):
            var count = 0
            do {
                for path in checked {
                    try trash(URL(fileURLWithPath: path))
                    count += 1
                }
                moved = "Moved \(counted(count)) to the Trash."
            } catch {
                moved = "Moved \(counted(count)) to the Trash, then stopped. \(error.localizedDescription)"
            }
        case .failed(let text): moved = text
        default: moved = "The files could not be checked. Nothing was moved."
        }
        // Start over after every attempt, so the result is what the window shows.
        chosen = []
        await findCopies()
        moving = false
        await update()
    }

    // MARK: The index

    private func readStatus() async {
        let reply = await engine.request("status")
        guard setup.ready else { return }
        switch reply {
        case .status(let value): status = value
        case .failed(let text): if !keepProblem { problem = text }
        default: break
        }
    }

    /// Runs one index command at a time. What the user asked for has a label and goes before a background check.
    private func tool(_ label: String?, _ arguments: [String]) async {
        if label == nil {
            guard pending == 0 else { return }
        } else if work == nil, pending > 0 {
            interrupted = true
            running?.interrupt()
        }
        if label != nil { work = label }
        pending += 1
        let earlier = commands
        let command = Task {
            await earlier?.value
            await execute(label, arguments)
            pending -= 1
        }
        commands = command
        await command.value
        if interrupted, pending == 0 {
            interrupted = false
            Task { await update() }
        }
    }

    private func execute(_ label: String?, _ arguments: [String]) async {
        if label == nil, interrupted { return }
        if label != nil { work = label }
        checking = label == nil
        // A background check must not wipe an error from something the user did.
        if label != nil || !keepProblem { problem = nil }
        do {
            if arguments[0] == "clear" {
                engine.stop()
                defer {
                    ready = setup.ready
                    if !ready { (status, copies, skipped, ignored, checked) = (nil, nil, [], nil, nil) }
                }
                try setup.clear()
                (work, keepProblem) = (nil, false)
                return
            }
            let lines = try await setup.run(arguments, progress: { if label != nil { progress = $0 } }) { running = $0 }
            if arguments[0] != "remove" {
                ignored = lines.first { $0.hasPrefix("Ignored ") }
                skipped = lines.filter { $0.hasPrefix("Skipped ") }.map { String($0.dropFirst(8)) }
            }
            checked = .now
        } catch let failure as Failure {
            if label != nil || !(interrupted || keepProblem) { problem = failure.message }
        } catch {
            if label != nil || !keepProblem {
                problem = if arguments[0] != "clear" {
                    "The search tool did not start. Try again."
                } else if setup.ready {
                    "The index could not be cleared. \(error.localizedDescription)"
                } else {
                    "Some stored text could not be deleted. Open Catalog Search again to retry. \(error.localizedDescription)"
                }
            }
        }
        running = nil
        progress = nil
        checking = false
        if label != nil {
            work = nil
            keepProblem = problem != nil
        }
        ready = setup.ready
        guard ready, label != nil || !interrupted else { return }
        await readStatus()
        if case .documents = page {
            stale = true
            find()
        }
    }

    /// "Check now" also clears the last error.
    func check() async {
        keepProblem = false
        problem = nil
        await update()
    }

    func update() async {
        guard ready else { return }
        await tool(nil, ["update", setup.index.path])
    }

    func add(_ urls: [URL]) async {
        guard let first = urls.first else { return }
        // The first folder leads straight to the first search, unless the user has moved on to another app.
        let starting = needsFolders
        defer { if starting, !needsFolders, problem == nil, NSApp?.isActive == true { showSearch() } }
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

    /// Nothing from a removed folder may stay on screen, including an answer.
    private func clear() {
        if case .thinking = page { engine.cancel() }
        asked += 1
        page = .documents
        found = []
        selection = nil
    }

    func remove(_ source: Source) async {
        clear()
        skipped.removeAll { $0.hasPrefix(source.path + "/") || $0.hasPrefix(source.path + ": ") }
        removing.append(source.path)
        await tool("Removing \(URL(fileURLWithPath: source.path).lastPathComponent)", ["remove", setup.index.path, source.path])
        removing.removeAll { $0 == source.path }
        // A question may have been asked before the folder was gone.
        if case .documents = page {} else { clear() }
        stale = true
        find()
    }

    /// Deletes the stored text and the folder list. The user's own files are not touched.
    func clearIndex() async {
        clear()
        await tool("Clearing the index", ["clear"])
        clear()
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
        guard work == nil else { return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = true
        panel.allowsMultipleSelection = true
        panel.prompt = "Search these"
        panel.message = "Choose folders or files to search. Nothing in them changes unless you ask."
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
