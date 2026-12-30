import Foundation

/// What `personal-search/serve.py` sends back.
struct Piece: Decodable, Hashable {
    let text: String
    let matched: Bool

    init(from decoder: Decoder) throws {
        var parts = try decoder.unkeyedContainer()
        text = try parts.decode(String.self)
        matched = try parts.decode(Bool.self)
    }
}

struct Place: Decodable, Hashable, Identifiable {
    let target, path, name, folder, location: String
    let ocr: Bool
    let text: [Piece]
    var id: String { target }
    /// The page number, for PDFs.
    var page: Int? { path.lowercased().hasSuffix(".pdf") ? location.split(separator: " ").last.flatMap { Int($0) } : nil }
    /// The matched words.
    var words: [String] { text.filter(\.matched).map(\.text) }
    var plain: String { text.map(\.text).joined() }
}

struct Copy: Decodable, Hashable, Identifiable {
    let path, folder, name: String
    let exact: Bool
    var id: String { path }
}

struct Document: Decodable, Hashable, Identifiable {
    let best: Place
    let type, why: String
    let modified: Double
    let more: [Place]
    let copies: [Copy]
    var id: String { best.id }

    private enum Key: String, CodingKey { case type, why, modified, more, copies }

    init(from decoder: Decoder) throws {
        best = try Place(from: decoder)
        let values = try decoder.container(keyedBy: Key.self)
        type = try values.decode(String.self, forKey: .type)
        why = try values.decode(String.self, forKey: .why)
        modified = try values.decode(Double.self, forKey: .modified)
        more = try values.decode([Place].self, forKey: .more)
        copies = try values.decode([Copy].self, forKey: .copies)
    }
}

struct Documents: Decodable {
    let corrected: [String: String]
    /// False when the documents are only the nearest ones, not likely matches.
    let close: Bool
    let documents: [Document]
}

struct Answer: Decodable {
    struct Line: Decodable, Hashable { let text: String; let source: Int }
    let lines: [Line]
    let sources, conflicts: [Place]
}

struct Passages: Decodable {
    let status: String
    let passages: [Place]
}

struct Source: Decodable, Identifiable {
    let path, name: String
    let missing: Bool
    var denied: Bool?
    let documents: Int
    var id: String { path }
}

struct Status: Decodable {
    let sources: [Source]
    var documents: Int { sources.reduce(0) { $0 + $1.documents } }
}

func counted(_ documents: Int) -> String { documents == 1 ? "1 document" : "\(documents) documents" }

/// Files with exactly the same bytes.
struct Copies: Decodable, Identifiable {
    struct File: Decodable, Identifiable {
        let path, name, folder: String
        let modified: Double
        let project: Bool
        var id: String { path }
    }
    let id, name: String
    let size: Int64
    let files: [File]
}

struct Opening: Decodable {
    let path: String
    let page: String?
}

enum Reply {
    case documents(Documents), answer(Answer), passages(Passages), status(Status), open(Opening)
    case copies([Copies]), removable([String])
    case cancelled
    case failed(String)

    private struct Groups: Decodable { let groups: [Copies] }
    private struct Paths: Decodable { let paths: [String] }
    private struct Head: Decodable { let id: Int?; let kind: String; let message: String? }

    static func read(_ line: Data) -> (id: Int?, reply: Reply) {
        let decoder = JSONDecoder()
        do {
            let head = try decoder.decode(Head.self, from: line)
            let reply: Reply = switch head.kind {
            case "documents": .documents(try decoder.decode(Documents.self, from: line))
            case "answer": .answer(try decoder.decode(Answer.self, from: line))
            case "passages": .passages(try decoder.decode(Passages.self, from: line))
            case "status": .status(try decoder.decode(Status.self, from: line))
            case "open": .open(try decoder.decode(Opening.self, from: line))
            case "copies": .copies(try decoder.decode(Groups.self, from: line).groups)
            case "removable": .removable(try decoder.decode(Paths.self, from: line).paths)
            case "cancelled": .cancelled
            default: .failed(head.message ?? "Search failed. Try again.")
            }
            return (head.id, reply)
        } catch {
            return ((try? decoder.decode(Head.self, from: line))?.id, .failed("The search process sent something unexpected."))
        }
    }
}
