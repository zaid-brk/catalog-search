import AppKit
import PDFKit
import Vision

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

func recognize(_ page: PDFPage) throws -> String {
    let image = page.thumbnail(of: NSSize(width: 2200, height: 2200), for: .cropBox)
    guard let bitmap = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        throw CocoaError(.fileReadCorruptFile)
    }
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: bitmap, options: [:]).perform([request])
    return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }
        .joined(separator: "\n")
}

let args = CommandLine.arguments
guard args.count >= 3 else { fail("Expected action and PDF path.") }
let url = URL(fileURLWithPath: args[2])
if args[1] == "citation" {
    let data = FileHandle.standardInput.readDataToEndOfFile()
    let lines = try JSONDecoder().decode([String].self, from: data)
    guard lines.count >= 2 else { fail("Missing citation.") }
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let alert = NSAlert()
    alert.messageText = lines[0]
    alert.informativeText = lines.dropFirst().joined(separator: "\n\n")
    for i in 1..<lines.count {
        alert.addButton(withTitle: lines.count == 2 ? "Open source" : "Open [\(i)]")
    }
    alert.addButton(withTitle: "Close").keyEquivalent = "\u{1b}"
    app.activate(ignoringOtherApps: true)
    print(alert.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue)
    exit(0)
}
if args[1] == "section" {
    guard args.count == 4 else { fail("Expected section location.") }
    // Display only extracted text. Never activate links or embedded objects.
    let parts = try JSONDecoder().decode([String].self, from: FileHandle.standardInput.readDataToEndOfFile())
    guard parts.count == 3 else { fail("Invalid section.") }
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 720, height: 640),
                          styleMask: [.titled, .closable, .resizable, .miniaturizable],
                          backing: .buffered, defer: false)
    let scroll = NSTextView.scrollableTextView()
    let text = scroll.documentView as! NSTextView
    text.isEditable = false
    text.font = .systemFont(ofSize: 16)
    text.textContainerInset = NSSize(width: 18, height: 18)
    text.string = parts.joined()
    window.contentView = scroll
    window.title = url.lastPathComponent + " | " + args[3]
    window.center()
    NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification,
                                           object: window, queue: .main) { _ in
        NSApplication.shared.terminate(nil)
    }
    window.makeKeyAndOrderFront(nil)
    app.activate(ignoringOtherApps: true)
    let range = NSRange(location: parts[0].utf16.count, length: parts[1].utf16.count)
    text.setSelectedRange(range)
    text.scrollRangeToVisible(range)
    print("Opened \(args[3]).")
    fflush(stdout)
    app.run()
    exit(0)
}
guard let document = PDFDocument(url: url) else { fail("Cannot read PDF.") }
guard !document.isEncrypted else { fail("Protected PDF is not supported.") }

switch args[1] {
case "extract":
    var pages: [[String: String]] = []
    for index in 0..<document.pageCount {
        autoreleasepool {
            guard let page = document.page(at: index) else {
                pages.append(["text": "", "method": "unreadable"])
                return
            }
            let text = page.string ?? ""
            let bounds = page.bounds(for: .cropBox)
            let turned = page.rotation % 180 != 0
            let shape = (bounds.width > bounds.height) != turned ? "wide" : "tall"
            if text.rangeOfCharacter(from: .alphanumerics) != nil {
                pages.append(["text": text, "method": "text", "shape": shape])
            } else if let recognized = try? recognize(page) {
                pages.append(["text": recognized, "method": "ocr", "shape": shape])
            } else {
                pages.append(["text": "", "method": "OCR failed"])
            }
        }
    }
    FileHandle.standardOutput.write(try JSONEncoder().encode(pages))
case "open":
    guard args.count == 4, let number = Int(args[3]), number > 0,
          number <= document.pageCount, let page = document.page(at: number - 1)
    else { fail("Invalid page.") }
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 720, height: 840),
                          styleMask: [.titled, .closable, .resizable, .miniaturizable],
                          backing: .buffered, defer: false)
    let view = PDFView(frame: window.contentView!.bounds)
    view.displayMode = .singlePage
    view.autoScales = true
    view.document = document
    window.contentView = view
    window.title = url.lastPathComponent
    window.center()
    NotificationCenter.default.addObserver(forName: NSWindow.willCloseNotification,
                                           object: window, queue: .main) { _ in
        NSApplication.shared.terminate(nil)
    }
    window.makeKeyAndOrderFront(nil)
    app.activate(ignoringOtherApps: true)
    view.go(to: page)
    guard view.currentPage === page else { fail("Could not navigate to the requested page.") }
    print("Opened page \(number) of \(document.pageCount).")
    fflush(stdout)
    app.run()
default:
    fail("Unknown PDF action.")
}
