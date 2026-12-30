import SwiftUI

struct SettingsView: View {
    let model: Model
    @AppStorage("shortcut") private var shortcut = Hotkey.Choice.shiftSpace
    @AppStorage("ask") private var asks = false
    let changed: () -> Bool
    @State private var taken = false
    @State private var clearing = false

    var body: some View {
        Form {
            Section("Folders") {
                ForEach(model.status?.sources ?? []) { source in
                    HStack {
                        Text(source.name).lineLimit(1).truncationMode(.middle).help(source.path)
                        Spacer()
                        Text(state(source)).foregroundStyle(.secondary)
                        Button("Remove", role: .destructive) { Task { await model.remove(source) } }
                            .accessibilityLabel("Remove \(source.name)")
                    }
                }
                HStack {
                    if let work = model.work ?? (model.checking ? "Checking for changes" : nil) {
                        ProgressView().controlSize(.small)
                        Text(model.work == nil ? work : model.progress?.text ?? work).monospacedDigit().foregroundStyle(.secondary)
                    } else if let problem = model.problem {
                        Text(problem).foregroundStyle(.red)
                    } else if let checked = model.checked {
                        Text("Checked \(checked.formatted(date: .omitted, time: .shortened))").foregroundStyle(.secondary)
                    }
                    Spacer()
                    if model.ready { Button("Check now") { Task { await model.check() } } }
                    if model.denied { Button("Open Privacy settings", action: openPrivacy) }
                    Button("Add folder", action: model.choose)
                }
            }
            .disabled(model.work != nil)
            if let copies = model.copies, !copies.isEmpty {
                Section("Copies") {
                    HStack {
                        Text(copies.count == 1 ? "1 document is saved more than once"
                             : "\(copies.count) documents are saved more than once")
                        Spacer()
                        Button("Review copies") { model.reviewCopies() }
                    }
                }
            }
            if !model.skipped.isEmpty || model.ignored != nil {
                Section(model.skipped.isEmpty ? "Skipped files" : "Skipped files (\(model.skipped.count))") {
                    if let ignored = model.ignored {
                        Text(ignored + " Supported: PDF, Word, PowerPoint, text, Markdown and web pages.")
                            .font(.callout).foregroundStyle(.secondary)
                    }
                    ForEach(model.skipped.prefix(100), id: \.self) { line in
                        Text(line).font(.callout).foregroundStyle(.secondary).textSelection(.enabled)
                    }
                    if model.skipped.count > 100 { Text("And \(model.skipped.count - 100) more") }
                }
            }
            Section {
                Picker("Shortcut", selection: $shortcut) {
                    ForEach(Hotkey.Choice.allCases) { Text($0.rawValue).tag($0) }
                }
                .onChange(of: shortcut) { taken = !changed() }
                if taken {
                    Text("This shortcut is not available. Choose a different one.").foregroundStyle(.red)
                } else if shortcut != .off {
                    Text("If another app answers to it, choose a different one.").font(.callout).foregroundStyle(.secondary)
                }
            }
            Section {
                Toggle("Ask", isOn: $asks).onChange(of: asks) { model.asks = asks }
                Text(Ask.problem ?? "Command + Return answers a question from your documents. It can be wrong, so check the quotes.")
                    .font(.callout).foregroundStyle(.secondary)
            }
            if model.ready {
                Section {
                    LabeledContent("Stored text", value: model.setup.place)
                    HStack {
                        Text("Removing a folder or clearing the index never touches your files.").font(.callout).foregroundStyle(.secondary)
                        Spacer()
                        Button("Clear index", role: .destructive) { clearing = true }.disabled(model.work != nil)
                    }
                }
            }
        }
        .formStyle(.grouped)
        .fontWeight(.medium)
        .frame(minWidth: 520, minHeight: 360)
        .onAppear { taken = !changed() }
        .alert("Clear the index?", isPresented: $clearing) {
            Button("Clear index", role: .destructive) { Task { await model.clearIndex() } }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This deletes the stored text and your list of folders. Your files stay where they are.")
        }
        .task(id: model.checked) { await model.findCopies() }
    }

    private func state(_ source: Source) -> String {
        if source.missing { return "Not found" }
        if source.denied == true { return "No permission" }
        return source.documents == 0 ? "Nothing to search" : counted(source.documents)
    }
}
