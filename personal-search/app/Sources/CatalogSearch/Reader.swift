import PDFKit

/// A window with one PDF, open at the matching page with the matched words highlighted.
@MainActor
enum Reader {
    static func window(for file: URL, page number: Int, words: [String]) -> NSWindow? {
        guard let document = PDFDocument(url: file), let page = document.page(at: number - 1) else { return nil }
        let height = min(900, (NSScreen.main?.visibleFrame.height ?? 900) - 40)
        let shape = page.bounds(for: .cropBox)
        let wide = (shape.width > shape.height) != (page.rotation % 180 != 0)
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: wide ? 1000 : 760, height: wide ? min(660, height) : height),
                              styleMask: [.titled, .closable, .resizable, .miniaturizable], backing: .buffered, defer: false)
        let view = PDFView(frame: window.contentLayoutRect)
        view.autoresizingMask = [.width, .height]
        view.displayMode = .singlePageContinuous
        view.autoScales = true
        view.document = document
        view.highlightedSelections = matches(words, on: page).map {
            $0.color = NSColor(srgbRed: 1, green: 0.69, blue: 0, alpha: 0.55)
            return $0
        }
        window.contentView = view
        window.title = file.lastPathComponent
        window.representedURL = file
        window.isReleasedWhenClosed = false
        window.center()
        // The view scrolls to the first page while it lays out, so go to the match after that.
        DispatchQueue.main.async { view.go(to: page) }
        return window
    }

    nonisolated static func matches(_ words: [String], on page: PDFPage) -> [PDFSelection] {
        let text = (page.string ?? "") as NSString
        return Set(words.map { $0.lowercased() }).flatMap { word in
            var found = [PDFSelection](), from = 0
            while from < text.length {
                let range = text.range(of: word, options: .caseInsensitive, range: NSRange(location: from, length: text.length - from))
                if range.location == NSNotFound || range.length == 0 { break }
                if let selection = page.selection(for: range) { found.append(selection) }
                from = NSMaxRange(range)
            }
            return found
        }
    }
}
