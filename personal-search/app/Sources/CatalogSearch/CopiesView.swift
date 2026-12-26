import SwiftUI

/// Exact copies, and which of them to move to the Trash. Nothing starts selected.
struct CopiesView: View {
    let model: Model
    /// The files named in the open question. Only these can move.
    @State private var asked = [Copies.File]()
    @State private var asking = false

    var body: some View {
        VStack(spacing: 0) {
            if model.copies?.isEmpty ?? true {
                Text(model.copies == nil ? "Looking for copies" : "No exact copies").foregroundStyle(.secondary).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                Form { ForEach(model.copies ?? []) { group in Section(title(group)) { files(group) } } }
                    .formStyle(.grouped)
            }
            Divider()
            HStack {
                Text(model.moved ?? (model.chosen.isEmpty ? "Select the copies you do not need." : "\(model.chosen.count) selected"))
                    .foregroundStyle(.secondary)
                Spacer()
                if model.moving { ProgressView().controlSize(.small) }
                Button("Move to Trash…") {
                    asked = (model.copies ?? []).flatMap(\.files).filter { model.chosen.contains($0.path) }
                    asking = true
                }
                .disabled(model.chosen.isEmpty || model.moving)
            }
            .padding(14)
        }
        .fontWeight(.medium)
        .frame(minWidth: 520, minHeight: 320)
        // Attached to this window, so it cannot hide behind another app.
        .alert(asked.count == 1 ? "Move this file to the Trash?" : "Move \(asked.count) files to the Trash?", isPresented: $asking) {
            Button("Cancel", role: .cancel) {}
            Button("Move to Trash", role: .destructive) { Task { await model.moveToTrash(asked.map(\.path)) } }
        } message: {
            Text(asked.prefix(12).map { "\($0.folder)/\($0.name)" }.joined(separator: "\n")
                 + (asked.count > 12 ? "\nand \(asked.count - 12) more" : ""))
        }
    }

    private func title(_ group: Copies) -> String {
        "\(group.name), \(group.size.formatted(.byteCount(style: .file)))"
    }

    private func files(_ group: Copies) -> some View {
        ForEach(group.files) { file in
            let last = model.stays(file, in: group)
            HStack {
                Toggle(isOn: Binding { model.chosen.contains(file.path) } set: { model.choose(file, in: group, $0) }) {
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
