import Foundation

/// Where the search tool and the index live on this Mac.
struct Setup {
    let python, tool, index: URL

    static let shared: Setup = {
        // The app carries everything it needs.
        let environment = ProcessInfo.processInfo.environment
        var repository = Bundle.main.resourceURL ?? URL(fileURLWithPath: "/")
        var python = repository.appending(path: "python-runtime/bin/python3.13")
        #if DEBUG
        // For "swift run" in a clone. A released app must only run its own code.
        if let path = environment["CATALOG_REPOSITORY"] { repository = URL(fileURLWithPath: path) }
        if let path = environment["CATALOG_PYTHON"] { python = URL(fileURLWithPath: path) }
        #endif
        let support = environment["CATALOG_DATA"].map { URL(fileURLWithPath: $0) }
            ?? URL.applicationSupportDirectory.appending(path: "Catalog Search")
        return Setup(python: python,
                     tool: repository.appending(path: "personal-search/search.py"),
                     index: support.appending(path: "index"))
    }()

    /// The index folder as people see it.
    var place: String { (index.deletingLastPathComponent().path as NSString).abbreviatingWithTildeInPath }

    var ready: Bool { FileManager.default.fileExists(atPath: index.appending(path: "state.json").path) }

    /// Takes the index away in one step, so a failure partway cannot leave half of one behind.
    func clear() throws {
        try FileManager.default.moveItem(at: index, to: index.deletingLastPathComponent().appending(path: ".index-\(UUID().uuidString)"))
        try sweep()
    }

    /// Deletes cleared indexes and the unfinished copy left when a first index is cut off.
    func sweep() throws {
        let folder = index.deletingLastPathComponent()
        var failure: Error?
        for name in (try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? [] where name.hasPrefix(".index-") {
            // One that will not go must not keep the others.
            do { try FileManager.default.removeItem(at: folder.appending(path: name)) } catch { failure = error }
        }
        if let failure { throw failure }
    }

    /// The search tool never needs the network, so macOS denies it.
    func process(_ arguments: [String]) throws -> Process {
        guard FileManager.default.isExecutableFile(atPath: python.path), FileManager.default.fileExists(atPath: tool.path) else {
            throw Failure(message: "Part of Catalog Search is missing. Install the app again.")
        }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/sandbox-exec")
        process.arguments = ["-p", "(version 1)(allow default)(deny network*)", python.path, "-E", "-s", "-B", tool.path] + arguments
        // -E, -s and -B ignore other Python settings and packages, and leave the signed app unchanged.
        process.currentDirectoryURL = URL(fileURLWithPath: "/")
        return process
    }

    /// Run one index command. Returns its messages, or throws the last one when it fails.
    @MainActor func run(_ arguments: [String], progress: (Progress) -> Void = { _ in },
                        started: (Process) -> Void) async throws -> [String] {
        let process = try process(arguments)
        process.environment = ProcessInfo.processInfo.environment.merging(["CATALOG_PROGRESS": "1"]) { $1 }
        let output = Pipe()
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = output
        process.standardError = output
        try process.run()
        started(process)
        var lines = [String]()
        for try await line in output.fileHandleForReading.bytes.lines {
            if let step = Progress(line) { progress(step) } else { lines.append(line) }
        }
        await Task.detached { process.waitUntilExit() }.value
        if process.terminationStatus != 0 { throw Failure(message: Failure.clean(lines.last)) }
        return lines
    }
}

/// How far along an index command is.
struct Progress: Equatable {
    let text: String
    let part: Double

    /// Reads "Progress read 3 40".
    init?(_ line: String) {
        let words = line.split(separator: " ")
        guard words.count == 4, words[0] == "Progress", let done = Int(words[2]), let total = Int(words[3]), total > 0 else { return nil }
        text = words[1] == "read" ? "Reading file \(done) of \(total)" : "Preparing passage \(done) of \(total)"
        part = Double(done) / Double(total)
    }
}

struct Failure: Error {
    let message: String

    static func clean(_ line: String?) -> String {
        let prefix = "Personal search: "
        guard let line, line.hasPrefix(prefix) else { return "The search tool stopped. Try again." }
        return String(line.dropFirst(prefix.count))
    }
}

/// One warm search process. It starts when needed and again after a crash.
/// It gets one request at a time, so a cancel can only reach the request it is meant for.
@MainActor
final class Engine {
    private let setup: Setup
    private var process: Process?
    private var input: FileHandle?
    private var run = 0
    private var last = 0
    private var buffer = Data()
    private var errors = Data()
    private var waiting = [Request]()
    private var loaded = false
    private var sent = false

    private struct Request {
        let id: Int, action: String, line: Data
        let reply: CheckedContinuation<Reply, Never>
    }

    init(setup: Setup) { self.setup = setup }

    func request(_ action: String, _ text: String = "") async -> Reply {
        if process?.isRunning != true {
            do { try start() } catch { return .failed("Part of Catalog Search is missing. Install the app again.") }
        }
        last += 1
        let id = last
        guard let line = try? JSONSerialization.data(withJSONObject: ["id": id, "do": action, "text": text]) else {
            return .failed("That search could not be read.")
        }
        return await withCheckedContinuation { continuation in
            waiting.append(Request(id: id, action: action, line: line + Data("\n".utf8), reply: continuation))
            send()
        }
    }

    private func send() {
        guard loaded, !sent, let next = waiting.first else { return }
        sent = true
        do { try input?.write(contentsOf: next.line) } catch { finish(run) }
    }

    /// Stops a question, whether it is being worked on or still waiting. The process stays ready.
    func cancel() {
        guard let index = waiting.lastIndex(where: { $0.action == "ask" }) else { return }
        if index == 0, sent {
            process?.interrupt()
        } else {
            waiting.remove(at: index).reply.resume(returning: .cancelled)
        }
    }

    func stop() {
        try? input?.close()
        process = nil
    }

    private func start() throws {
        // The last process may have died with its end still unread.
        finish(run)
        let process = try setup.process(["serve", setup.index.path])
        let (input, output, errors) = (Pipe(), Pipe(), Pipe())
        process.standardInput = input
        process.standardOutput = output
        process.standardError = errors
        // Writing to a process that just died must not end the app.
        _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        run += 1
        let current = run
        buffer = Data()
        self.errors = Data()
        output.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { MainActor.assumeIsolated {
                if data.isEmpty { self.finish(current) } else { self.receive(data, current) }
            } }
        }
        errors.fileHandleForReading.readabilityHandler = { handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async { MainActor.assumeIsolated {
                if self.run == current { self.errors = (self.errors + data).suffix(4000) }
            } }
        }
        try process.run()
        self.process = process
        self.input = input.fileHandleForWriting
    }

    private func receive(_ data: Data, _ current: Int) {
        guard current == run else { return }
        buffer += data
        while let end = buffer.firstIndex(of: 10) {
            let (id, reply) = Reply.read(buffer[buffer.startIndex..<end])
            buffer = Data(buffer[(end + 1)...])
            if id == 0 { loaded = true }
            if sent, id == waiting.first?.id {
                sent = false
                waiting.removeFirst().reply.resume(returning: reply)
            }
            send()
        }
    }

    private func finish(_ current: Int) {
        guard current == run else { return }
        run += 1
        let line = String(decoding: errors, as: UTF8.self).split(separator: "\n").last.map(String.init)
        let stopped = waiting
        waiting = []
        loaded = false
        sent = false
        process = nil
        input = nil
        stopped.forEach { $0.reply.resume(returning: .failed(Failure.clean(line))) }
    }
}
