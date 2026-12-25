import AppKit
import PDFKit

func fail(_ message: String) -> Never {
    FileHandle.standardError.write(Data((message + "\n").utf8))
    exit(1)
}

let args = CommandLine.arguments
guard args.count >= 3 else { fail("Expected action and PDF path.") }
let url = URL(fileURLWithPath: args[2])
guard let document = PDFDocument(url: url) else { fail("Cannot read PDF.") }
guard !document.isEncrypted else { fail("Protected PDF is not supported.") }

switch args[1] {
case "extract":
    let pages = (0..<document.pageCount).map { document.page(at: $0)?.string ?? "" }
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
