import AppKit
import SwiftUI

/// Frosted glass with real file icons, and the website's amber and black strip.
enum Style {
    static let radius: CGFloat = 14
    static let ink = color((0x16181A, 1), (0xF4F5F6, 1))
    static let quiet = color((0x16181A, 0.66), (0xF4F5F6, 0.62))
    static let rule = color((0x000000, 0.10), (0xFFFFFF, 0.09))
    static let chosen = color((0x000000, 0.09), (0xFFFFFF, 0.13))
    static let raised = color((0xFFFFFF, 0.55), (0xFFFFFF, 0.06))
    static let key = color((0x000000, 0.07), (0xFFFFFF, 0.12))
    /// Keeps text readable whatever is behind the window.
    static let tint = color((0xF6F7F8, 0.62), (0x1A1C1F, 0.58))
    static let mark = color((0x16181A, 1), (0xFFB000, 1))
    static let markGround = color((0xFFB000, 0.55), (0xFFB000, 0))
    static let amber = color((0xFFB000, 1), (0xFFB000, 1))
    /// The black strip from the website. What sits on it always uses the dark colors.
    static let strip = color((0x0A0A0A, 0.92), (0x0A0A0A, 0.6))

    static func font(_ size: CGFloat, _ weight: Font.Weight = .medium) -> Font {
        .system(size: size, weight: weight)
    }

    private static func color(_ light: (Int, CGFloat), _ dark: (Int, CGFloat)) -> Color {
        Color(nsColor: NSColor(name: nil) { appearance in
            let (value, alpha) = appearance.bestMatch(from: [.aqua, .darkAqua]) == .darkAqua ? dark : light
            return NSColor(srgbRed: CGFloat(value >> 16 & 255) / 255, green: CGFloat(value >> 8 & 255) / 255,
                           blue: CGFloat(value & 255) / 255, alpha: alpha)
        })
    }
}

/// Blurs what is behind the window. macOS makes it solid when Reduce Transparency is on.
final class Frost: NSVisualEffectView {
    init(_ content: NSView) {
        super.init(frame: content.frame)
        material = .hudWindow
        blendingMode = .behindWindow
        state = .active
        let radius = Style.radius
        let mask = NSImage(size: NSSize(width: radius * 2 + 1, height: radius * 2 + 1), flipped: false) { box in
            NSBezierPath(roundedRect: box, xRadius: radius, yRadius: radius).fill()
            return true
        }
        mask.capInsets = NSEdgeInsets(top: radius, left: radius, bottom: radius, right: radius)
        mask.resizingMode = .stretch
        maskImage = mask
        content.autoresizingMask = [.width, .height]
        addSubview(content)
    }

    required init?(coder: NSCoder) { nil }
}

/// The app's mark: lines of text with one highlighted.
func drawMark(in box: NSRect, lines: NSColor, mark: NSColor) {
    let unit = box.height / 16
    for (row, width) in [(12.5, 13.0), (7, 9), (1.5, 11)] {
        let highlighted = row == 7
        (highlighted ? mark : lines).setFill()
        let height = highlighted ? 4.6 : 1.8
        NSBezierPath(rect: NSRect(x: box.minX + 1.5 * unit, y: box.minY + (row + 0.9 - height / 2) * unit,
                                  width: (highlighted ? 13 : width) * unit, height: height * unit)).fill()
    }
}

/// Text from a document with the matched words picked out.
struct Marked: View {
    let pieces: [Piece]
    var size: CGFloat = 16

    var body: some View {
        Text(pieces.reduce(into: AttributedString()) { text, piece in
            var part = AttributedString(piece.text)
            if piece.matched {
                part.font = Style.font(size, .bold)
                part.foregroundColor = Style.mark
                part.backgroundColor = Style.markGround
            }
            text += part
        })
        .font(Style.font(size))
        .lineSpacing(size * 0.34)
        .foregroundStyle(Style.ink)
        .textSelection(.enabled)
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct FileIcon: View {
    let path: String
    let size: CGFloat

    var body: some View {
        Image(nsImage: NSWorkspace.shared.icon(forFile: path)).resizable().frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}
