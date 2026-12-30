import Foundation
import Testing
@testable import CatalogSearch

/// Stands in for search.py, so these run without the search model.
private let tool = #"""
import json, os, signal, sys, time
here = os.path.dirname(sys.argv[0])
if sys.argv[1] == "remove":
    open(here + "/removed", "w").close()
    sys.exit(0)
if sys.argv[1] == "update":
    if os.path.exists(here + "/slow"):
        open(here + "/updating", "a").write("x")
        time.sleep(20)
    print("Skipped /a.pdf: Damaged file", file=sys.stderr)
    sys.exit(0)
if sys.argv[1] == "index":
    print("Progress read 1 2", flush=True)
    while not os.path.exists(here + "/go"): time.sleep(0.02)
    os.makedirs(sys.argv[3])
    open(sys.argv[3] + "/state.json", "w").close()
    print("Ignored 1 file of an unsupported type.", file=sys.stderr)
    sys.exit(0)
if sys.argv[1] != "serve":
    sys.exit("Personal search: This overlaps a source that is already selected.")
def stop(*_): raise KeyboardInterrupt
if os.path.exists(here + "/loading"): time.sleep(1)
signal.signal(signal.SIGINT, stop)
print(json.dumps(dict(id=0, kind="status", sources=[])), flush=True)
place = dict(target="hit-1", path="/d/a.pdf", name="a.pdf", folder="~/d", location="page 2", ocr=False,
             text=[["Caf\u00e9 ", False], ["lab", True]])
for line in sys.stdin:
    request = json.loads(line)
    text = request["text"]
    try:
        if request["do"] == "open": open(here + "/opened", "w").close()
        if text == "crash": sys.exit("Personal search: Broken index.")
        if text == "slow": time.sleep(20)
        if text == "brief": time.sleep(0.5)
        reply = dict(kind="documents", corrected={}, close=True, documents=[dict(
            place, name=text, type="pdf", why="text has lab", modified=1.5, more=[place], copies=[])])
        if request["do"] == "status":
            reply = dict(kind="status", sources=[dict(path="/d", name="d", missing=os.path.exists(here + "/unplugged"), denied=False,
                documents=0 if os.path.exists(here + "/unplugged") else 1)])
        if request["do"] == "copies":
            names = open(here + "/copies").read().split()
            reply = dict(kind="copies", groups=[dict(id="1", name="a", size=1, files=[
                dict(path=n, name=n, folder="", modified=1.5, project=False) for n in names])] if len(names) > 1 else [])
        if request["do"] == "removable":
            reply = dict(kind="error", message="A file changed.") if "changed" in text else dict(kind="removable", paths=json.loads(text))
        if request["do"] == "ask":
            reply = dict(kind="answer", lines=[dict(text="Yes", source=0)], sources=[place], conflicts=[])
        if text == "no model": reply = dict(kind="passages", status="On-device Apple model unavailable. Check.", passages=[place])
    except KeyboardInterrupt:
        reply = dict(kind="cancelled")
    print(json.dumps(dict(reply, id=request["id"])), flush=True)
"""#

@MainActor
struct EngineTests {
    let setup: Setup

    init() throws {
        let folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let file = folder.appending(path: "search.py")
        try Data(tool.utf8).write(to: file)
        setup = Setup(python: URL(fileURLWithPath: "/usr/bin/python3"), tool: file, index: folder.appending(path: "index"))
    }

    private func names(_ reply: Reply) -> [String]? {
        if case .documents(let result) = reply { result.documents.map(\.best.name) } else { nil }
    }

    @Test func repliesMatchTheirRequests() async {
        let engine = Engine(setup: setup)
        async let first = engine.request("find", "one")
        async let second = engine.request("find", "two \"quoted\"\nline")
        #expect(await names(first) == ["one"])
        #expect(await names(second) == ["two \"quoted\"\nline"])
        if case .documents(let result) = await engine.request("find", "x") {
            #expect(result.documents[0].more[0].plain == "Café lab")
            #expect(result.documents[0].more[0].text[1].matched)
        }
        engine.stop()
    }

    @Test(.timeLimit(.minutes(1))) func cancelsAndRecovers() async throws {
        let engine = Engine(setup: setup)
        _ = await engine.request("find", "ready")
        let slow = Task { await engine.request("ask", "slow") }
        try await Task.sleep(for: .milliseconds(300))
        engine.cancel()
        guard case .cancelled = await slow.value else { Issue.record("not cancelled"); return }
        guard case .failed(let message) = await engine.request("find", "crash") else { Issue.record("no failure"); return }
        #expect(message == "Broken index.")
        #expect(await names(engine.request("find", "again")) == ["again"])
        engine.stop()
    }

    @Test func toolMessages() async throws {
        #expect(try await setup.run(["update"]) { _ in } == ["Skipped /a.pdf: Damaged file"])
        await #expect(throws: Failure.self) { try await setup.run(["add"]) { _ in } }
        #expect(Failure.clean("Personal search: Broken index.") == "Broken index.")
        #expect(Failure.clean("Traceback") == "The search tool stopped. Try again.")
    }

    @Test func wholeHomeFoldersNeedAQuestion() {
        let home = URL.homeDirectory
        for url in [home, home.appending(path: "Documents"), home.appending(path: "Downloads/"), URL(fileURLWithPath: "/"),
                    URL(fileURLWithPath: "/Users"), URL(fileURLWithPath: "/Volumes/Backup")] {
            #expect(Model.isBroad(url), "\(url.path)")
        }
        #expect(!Model.isBroad(home.appending(path: "Documents/School")))
        #expect(!Model.isBroad(URL(fileURLWithPath: "/tmp/School")))
    }

    /// A question asked and dropped while the search model loads must not end the process or hold up a search.
    @Test(.timeLimit(.minutes(1))) func cancelsBeforeTheToolIsReady() async throws {
        try mark("loading")
        let engine = Engine(setup: setup)
        let slow = Task { await engine.request("ask", "slow") }
        try await Task.sleep(for: .milliseconds(100))
        engine.cancel()
        guard case .cancelled = await slow.value else { Issue.record("not cancelled"); return }
        #expect(await names(engine.request("find", "next")) == ["next"])
        engine.stop()
    }

    /// A question waiting behind a search is dropped, and the search still finishes.
    @Test(.timeLimit(.minutes(1))) func cancelLeavesASearchAlone() async throws {
        let engine = Engine(setup: setup)
        _ = await engine.request("find", "ready")
        let search = Task { await engine.request("find", "brief") }
        let question = Task { await engine.request("ask", "slow") }
        try await Task.sleep(for: .milliseconds(200))
        engine.cancel()
        guard case .cancelled = await question.value else { Issue.record("not cancelled"); return }
        #expect(await names(search.value) == ["brief"])
        engine.stop()
    }

    @Test(.timeLimit(.minutes(1))) func aRequestIsAnsweredWhenTheToolDiesUnnoticed() async throws {
        let engine = Engine(setup: setup)
        _ = await engine.request("find", "ready")
        let lost = Task { await engine.request("find", "crash") }
        try await Task.sleep(for: .milliseconds(5))
        usleep(500_000) // The main thread is busy while the process ends.
        let next = await engine.request("find", "next")
        guard case .failed = await lost.value else { Issue.record("no failure"); return }
        #expect(names(next) == ["next"])
        engine.stop()
    }

    @Test(.timeLimit(.minutes(1))) func removingWorksDuringACheckAndClearsTheAnswer() async throws {
        try FileManager.default.createDirectory(at: setup.index, withIntermediateDirectories: true)
        try Data().write(to: setup.index.appending(path: "state.json"))
        let model = Model(setup: setup)
        model.asks = true
        model.text = "door code"
        model.ask()
        try await until { if case .answer = model.page { true } else { false } }

        try mark("slow")
        let check = Task { await model.update() }
        try await until { exists("updating") }
        let source = try JSONDecoder().decode(Source.self, from: Data(#"{"path":"/d","name":"d","missing":false,"documents":1}"#.utf8))
        let removal = Task { await model.remove(source) }
        try await until { model.work != nil }
        guard case .documents = model.page else { Issue.record("the answer is still on screen"); return }
        #expect(model.found.isEmpty)
        try FileManager.default.removeItem(at: folder.appending(path: "slow"))
        await removal.value
        await check.value
        #expect(exists("removed"))
        #expect(model.problem == nil)
        #expect(model.work == nil)
        // The interrupted check runs again.
        try await until { model.skipped == ["/a.pdf: Damaged file"] }
        model.quit()
    }

    /// An error from adding a folder survives the check that runs after it.
    @Test(.timeLimit(.minutes(1))) func aFailedAddStaysVisible() async throws {
        try FileManager.default.createDirectory(at: setup.index, withIntermediateDirectories: true)
        try Data().write(to: setup.index.appending(path: "state.json"))
        let model = Model(setup: setup)
        await model.add([URL(fileURLWithPath: "/d")])
        #expect(model.problem == "This overlaps a source that is already selected.")
        await model.update()
        #expect(model.problem == "This overlaps a source that is already selected.")
        await model.check()
        #expect(model.problem == nil)
        model.quit()
    }

    /// Return waits for new results, and closing the bar drops it.
    @Test(.timeLimit(.minutes(1))) func closingDropsAWaitingReturn() async throws {
        try FileManager.default.createDirectory(at: setup.index, withIntermediateDirectories: true)
        try Data().write(to: setup.index.appending(path: "state.json"))
        let model = Model(setup: setup)
        model.text = "brief"
        model.open()
        model.closed()
        try await until { !model.found.isEmpty }
        try await Task.sleep(for: .milliseconds(300))
        #expect(!exists("opened"))
        model.text = "brief again"
        model.open()
        try await until { exists("opened") }
        model.quit()
    }

    /// Files move only after the check, and a failure part way through is reported.
    @Test(.timeLimit(.minutes(1))) func movesOnlyCheckedCopies() async throws {
        let model = Model(setup: setup)
        var trashed = [String]()
        model.trash = { url in
            if url.lastPathComponent == "locked" { throw CocoaError(.fileWriteNoPermission) }
            trashed.append(url.path)
        }
        try Data().write(to: folder.appending(path: "copies"))
        await model.moveToTrash(["/d/a", "/d/changed"])
        #expect(trashed.isEmpty)
        #expect(model.moved == "A file changed.")
        await model.moveToTrash(["/d/a", "/d/b"])
        #expect(trashed == ["/d/a", "/d/b"])
        #expect(model.moved == "Moved 2 documents to the Trash.")
        await model.moveToTrash(["/d/c", "/d/locked", "/d/z"])
        #expect(trashed == ["/d/a", "/d/b", "/d/c"])
        #expect(model.moved?.hasPrefix("Moved 1 document to the Trash, then stopped.") == true)
        #expect(!model.moving)
        model.quit()
    }

    /// The last copy cannot be ticked, a refusal is shown, and a changed copy never locks the list.
    @Test(.timeLimit(.minutes(1))) func ticksFollowTheCopies() async throws {
        func write(_ names: String) throws { try Data(names.utf8).write(to: folder.appending(path: "copies")) }
        let model = Model(setup: setup)
        try write("a b c")
        await model.findCopies()
        let group = try #require(model.copies?.first)
        #expect(model.chosen.isEmpty)
        for file in group.files { model.choose(file, in: group, true) }
        #expect(model.chosen == ["a", "b"])
        #expect(group.files.map { model.stays($0, in: group) } == [false, false, true])

        // The copy that stays was edited, so it left the group and every other one was ticked.
        try write("a b")
        await model.findCopies()
        #expect(model.chosen.isEmpty)

        try write("a changed c")
        await model.findCopies()
        let next = try #require(model.copies?.first)
        model.choose(next.files[1], in: next, true)
        await model.moveToTrash(model.chosen.sorted())
        #expect(model.moved == "A file changed.")
        #expect(model.chosen.isEmpty)
        model.choose(next.files[0], in: next, true)
        #expect(model.moved == nil)
        model.quit()
    }

    /// The first folder shows its progress. Clearing the index removes it from disk and from the screen, and it can start over.
    @Test(.timeLimit(.minutes(1))) func indexesClearsAndStartsOver() async throws {
        let model = Model(setup: setup)
        #expect(model.needsFolders)
        let add = Task { await model.add([URL(fileURLWithPath: "/d")]) }
        try await until { model.progress?.text == "Reading file 1 of 2" }
        #expect(model.progress?.part == 0.5)
        try mark("go")
        await add.value
        #expect(!model.needsFolders)
        #expect(model.progress == nil)
        #expect(model.ignored == "Ignored 1 file of an unsupported type.")
        model.text = "lecture"
        try await until { !model.found.isEmpty }

        // Clearing wins over a search that is still running, and takes an unfinished index with it.
        try mark(".index-cut")
        model.text = "brief"
        await model.clearIndex()
        try await Task.sleep(for: .milliseconds(700))
        #expect(!exists("index"))
        #expect(!exists(".index-cut"))
        #expect(model.rows.isEmpty)
        #expect(model.needsFolders)
        #expect(model.found.isEmpty)
        #expect(model.status == nil)
        #expect(model.problem == nil)
        #expect(Model(setup: setup).needsFolders)

        await model.add([URL(fileURLWithPath: "/d")])
        #expect(!model.needsFolders)
        try mark("unplugged")
        await model.check()
        #expect(model.trouble == "d was not found. Put it back, or choose another folder.")
        model.quit()
    }

    /// Clearing takes effect even when a file cannot be deleted, and the next launch finishes the job.
    @Test func clearingFinishesAtTheNextLaunch() async throws {
        let stuck = setup.index.appending(path: "snapshot")
        try FileManager.default.createDirectory(at: stuck, withIntermediateDirectories: true)
        try Data().write(to: setup.index.appending(path: "state.json"))
        try Data("text".utf8).write(to: stuck.appending(path: "passages.json"))
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: stuck.path)
        let model = Model(setup: setup)
        await model.clearIndex()
        #expect(!exists("index"))
        #expect(model.needsFolders)
        #expect(model.problem?.hasPrefix("Some stored text could not be deleted.") == true)
        #expect(model.work == nil)

        // The stuck one does not keep others from going.
        for name in ["0", "m", "z"] { try mark(".index-" + name) }
        #expect(throws: (any Error).self) { try setup.sweep() }
        #expect(try leftovers().count == 1)
        let left = try #require(try leftovers().first)
        try FileManager.default.setAttributes([.posixPermissions: 0o700],
                                              ofItemAtPath: folder.appending(path: left).appending(path: "snapshot").path)
        _ = Model(setup: setup)
        #expect(try leftovers().isEmpty)
    }

    /// When the index cannot be moved, it stays usable and the message says so.
    @Test func aFailedClearKeepsTheIndex() async throws {
        try FileManager.default.createDirectory(at: setup.index, withIntermediateDirectories: true)
        try Data().write(to: setup.index.appending(path: "state.json"))
        let model = Model(setup: setup)
        try FileManager.default.setAttributes([.posixPermissions: 0o500], ofItemAtPath: folder.path)
        await model.clearIndex()
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: folder.path)
        #expect(model.problem?.hasPrefix("The index could not be cleared.") == true)
        #expect(model.ready)
        #expect(!model.needsFolders)
        model.quit()
    }

    private func leftovers() throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: folder.path).filter { $0.hasPrefix(".index-") }
    }

    /// Without Apple's model, Ask says why and still shows the closest passages.
    @Test(.timeLimit(.minutes(1))) func askSaysWhyItCannotAnswer() async throws {
        try FileManager.default.createDirectory(at: setup.index, withIntermediateDirectories: true)
        try Data().write(to: setup.index.appending(path: "state.json"))
        let model = Model(setup: setup)
        model.asks = true
        model.askProblem = { "Turn it on." }
        model.text = "no model"
        model.ask()
        try await until { if case .passages = model.page { true } else { false } }
        guard case .passages(let result) = model.page else { return }
        #expect(result.status == "Turn it on.")
        #expect(result.passages.count == 1)
        model.quit()
    }

    /// Ask does nothing until it is on, and turning it off takes the answer away.
    @Test(.timeLimit(.minutes(1))) func askIsOffUntilTurnedOn() async throws {
        try FileManager.default.createDirectory(at: setup.index, withIntermediateDirectories: true)
        try Data().write(to: setup.index.appending(path: "state.json"))
        let model = Model(setup: setup)
        #expect(!model.asks)
        model.text = "door code"
        model.ask()
        guard case .documents = model.page else { Issue.record("Ask ran while it was off"); return }
        try await until { !model.found.isEmpty }
        model.asks = true
        model.ask()
        try await until { if case .answer = model.page { true } else { false } }
        model.asks = false
        guard case .documents = model.page else { Issue.record("the answer is still on screen"); return }
        #expect(model.selection == model.found.first?.id)
        model.asks = true
        model.ask()
        model.asks = false
        try await Task.sleep(for: .milliseconds(300))
        guard case .documents = model.page else { Issue.record("a late answer came back"); return }
        model.quit()
    }

    private var folder: URL { setup.tool.deletingLastPathComponent() }
    private func mark(_ name: String) throws { try Data().write(to: folder.appending(path: name)) }
    private func exists(_ name: String) -> Bool { FileManager.default.fileExists(atPath: folder.appending(path: name).path) }
    private func until(_ done: () -> Bool) async throws {
        for _ in 0..<500 where !done() { try await Task.sleep(for: .milliseconds(20)) }
        #expect(done())
    }
}
