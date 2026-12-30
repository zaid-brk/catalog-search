import SwiftUI

struct SearchView: View {
    @Bindable var model: Model
    @FocusState private var focused: Bool

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 13) {
                Image(systemName: "magnifyingglass").font(Style.font(19, .semibold)).foregroundStyle(Style.quiet)
                    .accessibilityHidden(true)
                TextField(prompt, text: $model.text)
                    .textFieldStyle(.plain)
                    .font(Style.font(24))
                    .foregroundStyle(Style.ink)
                    .focused($focused)
                    .accessibilityLabel(model.asks ? "Describe a document or ask about one" : "Describe a document")
            }
            .padding(.horizontal, 24)
            .frame(height: 68)
            if !model.compact {
                Rectangle().fill(Style.rule).frame(height: 1)
                content.frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            Footer(model: model).environment(\.colorScheme, .dark).background(Style.strip)
        }
        .tint(Style.ink)
        .background(Style.tint)
        .overlay(RoundedRectangle(cornerRadius: Style.radius).strokeBorder(Style.rule))
        .onChange(of: model.openings, initial: true) {
            focused = true
            // Typing replaces the last search.
            DispatchQueue.main.async { NSApp.sendAction(#selector(NSText.selectAll(_:)), to: nil, from: nil) }
        }
    }

    private var prompt: String { model.status.map { "Search \(counted($0.documents))" } ?? "Search your documents" }

    @ViewBuilder private var content: some View {
        if model.needsFolders {
            Start(model: model)
        } else if model.query.isEmpty, model.message == nil, case .documents = model.page {
            Keys(model: model)
        } else if let message = model.message {
            Empty(text: message)
        } else if case .documents = model.page, model.found.isEmpty {
            Empty(text: model.searched == model.query ? "No matching documents" : "")
        } else {
            HStack(spacing: 0) {
                Listing(model: model).frame(width: 318)
                Rectangle().fill(Style.rule).frame(width: 1)
                sheet.frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }

    @ViewBuilder private var sheet: some View {
        switch model.page {
        case .documents:
            if let document = model.document {
                DocumentPage(document: document, open: { model.open($0) }, review: { model.reviewCopies(first: $0) }).id(document.id)
            }
        case .thinking:
            VStack(spacing: 10) {
                ProgressView().controlSize(.small)
                Text("Reading your documents").font(Style.font(13)).foregroundStyle(Style.quiet)
            }
        case .answer(let answer):
            AnswerPage(answer: answer, selection: model.selection, open: { model.open($0) })
        case .passages(let passages):
            PassagesPage(passages: passages, selection: model.selection, open: { model.open($0) })
        }
    }
}

struct Empty<Action: View>: View {
    let text: String
    @ViewBuilder var action: Action

    init(text: String, @ViewBuilder action: () -> Action = { EmptyView() }) {
        self.text = text
        self.action = action()
    }

    var body: some View {
        VStack(spacing: 14) {
            Text(text).foregroundStyle(Style.quiet).multilineTextAlignment(.center)
            action
        }
        .font(Style.font(14))
        .padding(40)
    }
}

// MARK: The list

struct Listing: View {
    let model: Model

    var body: some View {
        ScrollViewReader { scroller in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 2) {
                    if !model.corrected.isEmpty, case .documents = model.page {
                        Text("Also tried " + model.corrected.sorted { $0.key < $1.key }.map(\.value).joined(separator: ", "))
                            .font(Style.font(12)).foregroundStyle(Style.quiet)
                            .padding(.horizontal, 12).padding(.vertical, 5)
                    }
                    if !model.closeMatch, !model.found.isEmpty, case .documents = model.page {
                        Text("No close match. These are the nearest.")
                            .font(Style.font(12)).foregroundStyle(Style.quiet)
                            .padding(.horizontal, 12).padding(.vertical, 5)
                    }
                    rows
                }
                .padding(10)
            }
            .id(isAnswer)
            .onChange(of: model.selection) { _, new in
                if let new { scroller.scrollTo(new) }
            }
        }
    }

    /// Answers and searches can list the same passage with different details.
    private var isAnswer: Bool {
        switch model.page {
        case .documents, .thinking: false
        case .answer, .passages: true
        }
    }

    @ViewBuilder private var rows: some View {
        switch model.page {
        case .documents, .thinking:
            ForEach(model.found) { document in
                row(document.best, short(document.best.folder), day(document.modified))
            }
        case .answer(let answer):
            ForEach(Model.unique(answer.sources + answer.conflicts)) { row($0, short($0.folder), $0.location) }
        case .passages(let passages):
            ForEach(passages.passages) { row($0, short($0.folder), $0.location) }
        }
    }

    private func row(_ place: Place, _ detail: String, _ side: String) -> some View {
        let chosen = model.selection == place.id
        return Button { model.selection = place.id } label: {
            HStack(spacing: 11) {
                FileIcon(path: place.path, size: 32)
                VStack(alignment: .leading, spacing: 2) {
                    Text(place.name).font(Style.font(13.5, .semibold)).foregroundStyle(Style.ink)
                        .truncationMode(.middle)
                    Text(detail).font(Style.font(12)).foregroundStyle(Style.quiet).truncationMode(.head)
                }
                Spacer(minLength: 4)
                Text(side).font(Style.font(12)).foregroundStyle(Style.quiet).fixedSize()
            }
            .lineLimit(1)
            .padding(.horizontal, 11)
            .frame(height: 50)
            .background(chosen ? Style.chosen : .clear, in: RoundedRectangle(cornerRadius: 11))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .simultaneousGesture(TapGesture(count: 2).onEnded { model.open(place.id) })
        .accessibilityLabel("\(place.name), \(detail), \(side)")
        .accessibilityAddTraits(chosen ? .isSelected : [])
        .id(place.id)
    }

    private func short(_ folder: String) -> String {
        folder.split(separator: "/").suffix(2).joined(separator: " / ")
    }

    private func day(_ time: Double) -> String {
        let date = Date(timeIntervalSince1970: time)
        let thisYear = Calendar.current.isDate(date, equalTo: .now, toGranularity: .year)
        return date.formatted(thisYear ? .dateTime.month(.abbreviated).day() : .dateTime.month(.abbreviated).year())
    }
}

// MARK: The page

struct Sheet<Content: View>: View {
    @ViewBuilder var content: Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) { content }
                .padding(24)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

struct DocumentPage: View {
    let document: Document
    let open: (String) -> Void
    let review: (String) -> Void
    @State private var count: Int?

    private var place: Place { document.best }

    /// The matched words, or the reason when none of the words are in the text.
    private var matched: String {
        var seen = Set<String>()
        let words = ([place] + document.more).flatMap(\.text).filter(\.matched).map { $0.text.lowercased() }
            .filter { seen.insert($0).inserted }
        return words.isEmpty ? document.why : words.prefix(8).joined(separator: ", ")
    }

    var body: some View {
        Sheet {
            HStack(alignment: .top, spacing: 20) {
                if place.page != nil { PagePicture(place: place, count: $count, open: open) }
                VStack(alignment: .leading, spacing: 14) {
                    Text(place.name).font(Style.font(19, .bold)).foregroundStyle(Style.ink)
                        .lineLimit(3).textSelection(.enabled)
                    Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 14, verticalSpacing: 7) {
                        fact("Found on", count.map { "\(place.location) of \($0)" } ?? place.location)
                        fact("Folder", place.folder)
                        fact("Modified", Date(timeIntervalSince1970: document.modified).formatted(date: .long, time: .omitted))
                        fact("Matched", matched)
                        ForEach(document.copies) { fact($0.exact ? "Same file" : "Similar", "\($0.folder)/\($0.name)") }
                    }
                    if document.copies.contains(where: \.exact) {
                        Button("Review copies") { review(place.path) }
                            .buttonStyle(Pill()).font(Style.font(12.5)).foregroundStyle(Style.ink)
                    }
                }
            }
            Rectangle().fill(Style.rule).frame(height: 1)
            Marked(pieces: place.text)
            ForEach(document.more) { Quotation(place: $0, name: nil, open: open) }
        }
    }

    private func fact(_ label: String, _ value: String) -> some View {
        GridRow {
            Text(label).foregroundStyle(Style.quiet).fixedSize()
            Text(value).foregroundStyle(Style.ink).lineLimit(2).truncationMode(.middle).textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(Style.font(12.5))
    }
}

/// Words from a document on a raised panel. Clicking the source opens it there.
struct Quotation: View {
    let place: Place
    let name: String?
    var chosen = false
    let open: (String) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            Marked(pieces: place.text, size: 14)
            Button { open(place.target) } label: {
                HStack(spacing: 6) {
                    if let name {
                        FileIcon(path: place.path, size: 16)
                        Text(name).lineLimit(1).truncationMode(.middle)
                    }
                    Text(place.location + (place.ocr ? ", scanned" : "")).foregroundStyle(Style.quiet).fixedSize()
                }
                .font(Style.font(12)).foregroundStyle(Style.ink)
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help("Open here")
            .accessibilityLabel("Open \(place.name) at \(place.location)")
        }
        .padding(14)
        .background(Style.raised, in: RoundedRectangle(cornerRadius: 12))
        .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(chosen ? Style.quiet.opacity(0.6) : Style.rule))
    }
}

struct AnswerPage: View {
    let answer: Answer
    let selection: String?
    let open: (String) -> Void

    /// Each source once, under the lines that use it.
    private struct Entry: Identifiable { let id: Int; let lines: [String]; let place: Place }

    private var entries: [Entry] {
        var order = [Int](), lines = [Int: [String]]()
        for line in answer.lines where answer.sources.indices.contains(line.source) {
            if lines[line.source] == nil { order.append(line.source) }
            lines[line.source, default: []].append(line.text)
        }
        return order.map { Entry(id: $0, lines: lines[$0] ?? [], place: answer.sources[$0]) }
    }

    var body: some View {
        Sheet {
            ForEach(entries) { entry in
                VStack(alignment: .leading, spacing: 10) {
                    ForEach(entry.lines, id: \.self) { line in
                        Text(line).font(Style.font(17, .bold)).foregroundStyle(Style.ink)
                            .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
                    }
                    quote(entry.place)
                }
            }
            if !answer.conflicts.isEmpty {
                Label("Your documents disagree. Check these too.", systemImage: "exclamationmark.triangle")
                    .font(Style.font(14, .bold)).foregroundStyle(Style.ink)
                ForEach(answer.conflicts) { quote($0) }
            }
        }
    }

    private func quote(_ place: Place) -> some View {
        Quotation(place: place, name: place.name, chosen: selection == place.id, open: open)
    }
}

struct PassagesPage: View {
    let passages: Passages
    let selection: String?
    let open: (String) -> Void

    var body: some View {
        Sheet {
            VStack(alignment: .leading, spacing: 4) {
                Text(passages.status).font(Style.font(17, .bold)).foregroundStyle(Style.ink)
                if !passages.passages.isEmpty {
                    Text("These are the closest passages.").font(Style.font(13)).foregroundStyle(Style.quiet)
                }
            }
            ForEach(passages.passages) { Quotation(place: $0, name: $0.name, chosen: selection == $0.id, open: open) }
        }
    }
}

// MARK: First launch

/// Shown until there is something to search.
struct Start: View {
    let model: Model

    var body: some View {
        VStack(alignment: .leading, spacing: 22) {
            Text(model.work ?? model.trouble ?? "Choose folders to search").font(Style.font(22, .bold)).foregroundStyle(Style.ink)
                .fixedSize(horizontal: false, vertical: true)
            if model.work != nil {
                ProgressLine(progress: model.progress)
            } else {
                Grid(alignment: .leadingFirstTextBaseline, horizontalSpacing: 22, verticalSpacing: 11) {
                    fact("Reads", "PDF, Word, PowerPoint, text, Markdown and web pages")
                    fact("Access", "Only what you choose, to find the text inside. macOS may ask you to allow it.")
                    fact("Privacy", "Your files stay on this Mac and are never changed by searching.")
                    fact("Stores", "The text it reads, in \(model.setup.place)")
                }
                HStack(spacing: 10) {
                    Button(action: model.choose) {
                        HStack(spacing: 8) { Text("Choose folders"); Keycap(name: "↩") }
                    }
                    .buttonStyle(Pill())
                    if model.denied { Button("Open Privacy settings", action: openPrivacy).buttonStyle(Pill()) }
                }
                .font(Style.font(13)).foregroundStyle(Style.ink)
            }
        }
        .frame(maxWidth: 600, alignment: .leading)
        .padding(40)
    }

    private func fact(_ label: String, _ value: String) -> some View {
        GridRow {
            Text(label).foregroundStyle(Style.quiet).fixedSize()
            Text(value).foregroundStyle(Style.ink).fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(Style.font(14))
    }
}

/// The keys, until the first document is opened.
struct Keys: View {
    let model: Model
    @AppStorage("shortcut") private var shortcut = Hotkey.Choice.shiftSpace

    var body: some View {
        VStack(alignment: .leading, spacing: 22) {
            VStack(alignment: .leading, spacing: 5) {
                Text(model.status.map { "Ready to search \(counted($0.documents))" } ?? "Search your documents")
                    .font(Style.font(22, .bold)).foregroundStyle(Style.ink)
                if !model.skipped.isEmpty || model.ignored != nil {
                    Button(leftOut, action: model.showSettings).buttonStyle(.plain)
                        .font(Style.font(13)).foregroundStyle(Style.quiet).underline()
                }
            }
            Grid(alignment: .leading, horizontalSpacing: 22, verticalSpacing: 11) {
                row(shortcut.symbols, shortcut == .off ? "Open search from the menu bar icon" : "Open search from any app")
                row(["Type"], "Words you remember, or what the document is about")
                row(["↑", "↓"], "See the passage each result matched")
                row(["↩"], "Open the document. PDFs open on the right page.")
            }
        }
        .frame(maxWidth: 600, alignment: .leading)
        .padding(40)
    }

    private var leftOut: String {
        model.skipped.isEmpty ? "Some files were left out" : "\(model.skipped.count) could not be read"
    }

    private func row(_ keys: [String], _ text: String) -> some View {
        GridRow {
            HStack(spacing: 4) { ForEach(keys, id: \.self) { Keycap(name: $0) } }.foregroundStyle(Style.quiet)
            Text(text).font(Style.font(14)).foregroundStyle(Style.ink).frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

struct ProgressLine: View {
    let progress: Progress?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ProgressView(value: progress?.part ?? 0).progressViewStyle(.linear).tint(Style.amber)
                .accessibilityLabel("Indexing")
            Text(progress?.text ?? "Starting").monospacedDigit().font(Style.font(13)).foregroundStyle(Style.quiet)
        }
    }
}

struct Keycap: View {
    let name: String

    var body: some View {
        Text(name).font(Style.font(11)).frame(minWidth: 20, minHeight: 20)
            .padding(.horizontal, name.count > 1 ? 5 : 0)
            .background(Style.key, in: RoundedRectangle(cornerRadius: 5))
    }
}

@MainActor func openPrivacy() {
    NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders")!)
}

// MARK: The footer

/// A button that looks like one, and lights up under the pointer.
struct Pill: ButtonStyle {
    @State private var over = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .padding(.horizontal, 10).frame(height: 28)
            .background(Style.key, in: RoundedRectangle(cornerRadius: 7))
            .brightness(configuration.isPressed ? -0.05 : over ? 0.08 : 0)
            .overlay(RoundedRectangle(cornerRadius: 7).strokeBorder(Style.quiet.opacity(over ? 0.6 : 0.25)))
            .contentShape(Rectangle())
            .onHover { over = $0 }
    }
}

struct Footer: View {
    let model: Model

    var body: some View {
        HStack(spacing: 18) {
            Button(action: model.showSettings) {
                HStack(spacing: 7) {
                    Image(systemName: "folder")
                    Text("Folders").foregroundStyle(Style.ink)
                    if let note {
                        Text(note).foregroundStyle(model.work ?? model.problem == nil ? Style.amber : Style.ink)
                            .lineLimit(1).truncationMode(.middle)
                    }
                }
            }
            .buttonStyle(Pill()).help("Folders and settings").accessibilityLabel("Folders and settings. \(note ?? "")")
            Spacer()
            if case .documents = model.page {} else { key("Back", ["esc"], model.back) }
            if model.asks, !model.needsFolders, !model.query.isEmpty { key("Ask", ["⌘", "↩"], model.ask) }
            if model.selection != nil, !model.rows.isEmpty {
                key("Show in Finder", ["⌥", "↩"], model.reveal)
                key("Open", ["↩"]) { model.open() }
            }
        }
        .font(Style.font(12.5))
        .foregroundStyle(Style.quiet)
        .padding(.horizontal, 18)
        .frame(height: 46)
    }

    private var note: String? {
        if !model.ready { return nil }
        if model.work != nil, let progress = model.progress { return progress.text }
        if let text = model.work ?? model.problem { return text }
        return model.status.map { counted($0.documents) }
    }

    private func key(_ name: String, _ keys: [String], _ action: @escaping () -> Void) -> some View {
        Button(action: action) {
            HStack(spacing: 4) {
                Text(name).foregroundStyle(Style.ink).padding(.trailing, 3)
                ForEach(keys, id: \.self) { Keycap(name: $0) }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(name)
    }
}
