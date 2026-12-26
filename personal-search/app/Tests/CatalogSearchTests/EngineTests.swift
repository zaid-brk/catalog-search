import Foundation
import Testing
@testable import CatalogSearch

/// Stands in for search.py, so these run without the search model.
private let tool = #"""
import json, os, signal, sys, time
if sys.argv[1] == "update":
    print("Skipped /a.pdf: Damaged file", file=sys.stderr)
    sys.exit(0)
if sys.argv[1] != "serve":
    sys.exit("Personal search: This overlaps a source that is already selected.")
def stop(*_): raise KeyboardInterrupt
signal.signal(signal.SIGINT, stop)
print(json.dumps(dict(id=0, kind="status", sources=[])), flush=True)
place = dict(target="hit-1", path="/d/a.pdf", name="a.pdf", folder="~/d", location="page 2", ocr=False,
             text=[["Caf\u00e9 ", False], ["lab", True]])
for line in sys.stdin:
    request = json.loads(line)
    text = request["text"]
    try:
        if text == "crash": sys.exit("Personal search: Broken index.")
        if text == "slow": time.sleep(20)
        reply = dict(kind="documents", corrected={}, documents=[dict(
            place, name=text, type="pdf", why="text has lab", modified=1.5, more=[place], copies=[])])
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
}
