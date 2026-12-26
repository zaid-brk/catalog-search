import PDFKit
import SwiftUI

/// The matching page of a PDF, drawn from the file with the matched words highlighted.
struct PagePicture: View {
    let place: Place
    @Binding var count: Int?
    let open: (String) -> Void
    @State private var image: CGImage?
    @State private var drawn = false
    @Environment(\.displayScale) private var scale

    var body: some View {
        ZStack {
            if !drawn {
                // Holds the place of an upright page while the file is read.
                RoundedRectangle(cornerRadius: 6).fill(Style.raised).frame(width: 168, height: 218)
            } else if let image {
                let wide = image.width > image.height
                Button { open(place.target) } label: {
                    Image(decorative: image, scale: scale).resizable().aspectRatio(contentMode: .fit)
                        .frame(maxWidth: wide ? 260 : 168, maxHeight: 218)
                        .clipShape(RoundedRectangle(cornerRadius: 6))
                        .shadow(color: .black.opacity(0.28), radius: 9, y: 5)
                }
                .buttonStyle(.plain)
                .help("Open this page")
                .accessibilityLabel("Open \(place.name) at \(place.location)")
            }
        }
        .task(id: place) {
            let words = place.words
            let (path, number, pixels) = (place.path, place.page, 260 * scale)
            let result = await Task.detached(priority: .userInitiated) {
                Self.draw(path, number, words, pixels)
            }.value
            guard !Task.isCancelled else { return }
            image = result?.image
            count = result?.count
            drawn = true
        }
    }

    private struct Drawn: Sendable { let image: CGImage; let count: Int }

    nonisolated private static func draw(_ path: String, _ number: Int?, _ words: [String], _ pixels: CGFloat) -> Drawn? {
        guard let number, let document = PDFDocument(url: URL(fileURLWithPath: path)),
              let page = document.page(at: number - 1) else { return nil }
        let bounds = page.bounds(for: .cropBox)
        let turned = page.rotation % 180 != 0
        let shape = turned ? CGSize(width: bounds.height, height: bounds.width) : bounds.size
        guard shape.width > 0, shape.height > 0 else { return nil }
        let zoom = pixels / max(shape.width, shape.height * 0.8)
        let (width, height) = (Int(shape.width * zoom), Int(shape.height * zoom))
        guard width > 0, height > 0, width < 4000, height < 4000,
              let context = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                      space: CGColorSpace(name: CGColorSpace.sRGB)!,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return nil }
        context.setFillColor(CGColor(gray: 1, alpha: 1))
        context.fill(CGRect(x: 0, y: 0, width: width, height: height))
        context.scaleBy(x: zoom, y: zoom)
        context.saveGState()
        page.draw(with: .cropBox, to: context)
        context.restoreGState()
        context.concatenate(page.transform(for: .cropBox))
        context.setBlendMode(.multiply)
        context.setFillColor(CGColor(srgbRed: 1, green: 0.69, blue: 0, alpha: 0.55))
        for line in Reader.matches(words, on: page).flatMap({ $0.selectionsByLine() }) {
            context.fill(line.bounds(for: page).insetBy(dx: -1, dy: -0.5))
        }
        return context.makeImage().map { Drawn(image: $0, count: document.pageCount) }
    }
}
