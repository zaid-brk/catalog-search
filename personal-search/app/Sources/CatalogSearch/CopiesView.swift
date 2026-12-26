import SwiftUI

/// Exact copies, and which of them to move to the Trash. Nothing starts selected.
struct CopiesView: View {
    let model: Model
    @State private var chosen = Set<String>()
    /// The files named in the open question. Only these can move.
    @State private var asked = [String]()
    @State private var asking = false

    var body: some View {
        VStack(spacing: 0) {
            if model.copies.isEmpty {
                Text("No exact copies").foregroundStyle(.secondary).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                Form { ForEach(model.copies) { group in Section(title(group)) { files(group) } } }
                    .formStyle(.grouped)
            }
            Divider()
            HStack {
                Text(chosen.isEmpty ? model.moved ?? "Select the copies you do not need." : "\(chosen.count) selected")
                    .foregroundStyle(.secondary)
                Spacer()
                if model.moving { ProgressView().controlSize(.small) }
                Button("Move to Trash…") {
                    asked = chosen.sorted()
                    asking = true
                }
                .disabled(chosen.isEmpty || model.moving)
            }
            .padding(14)
        }
        .fontWeight(.medium)
        .frame(minWidth: 520, minHeight: 320)
        // Attached to this window, so it cannot hide behind another app.
        .alert(asked.count == 1 ? "Move this file to the Trash?" : "Move \(asked.count) files to the Trash?", isPresented: $asking) {
            Button("Cancel", role: .cancel) {}.keyboardShortcut(.defaultAction)
            Button("Move to Trash", role: .destructive) { Task { await model.moveToTrash(asked) } }
        } message: {
            Text(asked.map { ($0 as NSString).abbreviatingWithTildeInPath }.joined(separator: "\n"))
        }
        // Whatever left the list can no longer be selected.
        .onChange(of: model.copies.flatMap(\.files).map(\.path)) { _, paths in chosen.formIntersection(paths) }
    }

    private func title(_ group: Copies) -> String {
        "\(group.name), \(group.size.formatted(.byteCount(style: .file)))"
    }

    private func files(_ group: Copies) -> some View {
        ForEach(group.files) { file in
            let last = group.files.allSatisfy { $0.path == file.path || chosen.contains($0.path) }
            HStack {
                Toggle(isOn: Binding { chosen.contains(file.path) } set: { on in
                    if on { chosen.insert(file.path) } else { chosen.remove(file.path) }
                }) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(file.folder)/\(file.name)").lineLimit(2).truncationMode(.middle).help(file.path)
                        Text(detail(file, last)).font(.callout).foregroundStyle(.secondary)
                    }
                }
                .toggleStyle(.checkbox)
                .disabled(last || model.moving)
                Spacer()
                Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: file.path)]) }
                    .accessibilityLabel("Show \(file.folder)/\(file.name) in Finder")
            }
        }
    }

    private func detail(_ file: Copies.File, _ last: Bool) -> String {
        let date = Date(timeIntervalSince1970: file.modified).formatted(date: .abbreviated, time: .omitted)
        return date + (last ? ". This copy stays." : file.project ? ". Part of a code project, so it may be needed there." : "")
    }
}
