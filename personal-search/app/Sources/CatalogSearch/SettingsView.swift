import SwiftUI

struct SettingsView: View {
    let model: Model
    @AppStorage("shortcut") private var shortcut = Hotkey.Choice.shiftSpace
    let changed: () -> Bool
    @State private var taken = false

    var body: some View {
        Form {
            Section("Folders") {
                ForEach(model.status?.sources ?? []) { source in
                    HStack {
                        Text(source.name).lineLimit(1).truncationMode(.middle).help(source.path)
                        Spacer()
                        Text(source.missing ? "Not found" : counted(source.documents)).foregroundStyle(.secondary)
                        Button("Remove", role: .destructive) { Task { await model.remove(source) } }
                            .accessibilityLabel("Remove \(source.name)")
                    }
                }
                HStack {
                    if let work = model.work ?? (model.checking ? "Checking for changes" : nil) {
                        ProgressView().controlSize(.small)
                        Text(work).foregroundStyle(.secondary)
                    } else if let problem = model.problem {
                        Text(problem).foregroundStyle(.red)
                    } else if let checked = model.checked {
                        Text("Checked \(checked.formatted(date: .omitted, time: .shortened))").foregroundStyle(.secondary)
                    }
                    Spacer()
                    if model.ready { Button("Check now") { Task { await model.check() } } }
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
            if !model.skipped.isEmpty {
                Section("Skipped files") {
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
                if taken { Text("This shortcut is not available. Choose a different one.").foregroundStyle(.red) }
            }
        }
        .formStyle(.grouped)
        .fontWeight(.medium)
        .frame(minWidth: 520, minHeight: 360)
        .task(id: model.checked) { await model.findCopies() }
    }
}
