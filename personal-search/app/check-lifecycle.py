"""Takes a packaged app through upgrade, lost permission, removal and interruption with made-up files.

Any internet connection or name lookup kills the process that tries it. Ask is left to check-app.sh,
because its own network block cannot start inside this one.
Usage: check-lifecycle.py <new app> <personal-fixture> <older app>
"""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile

NEW, OLD = (Path(path).resolve() / "Contents/Resources" for path in (sys.argv[1], sys.argv[3]))
TRAP = """(version 1)(allow default)(deny network-outbound (remote ip) (with send-signal SIGKILL))
(deny network-outbound (literal "/private/var/run/mDNSResponder") (with send-signal SIGKILL))"""
root = Path(tempfile.mkdtemp(dir="/private/tmp", prefix="catalog-lifecycle."))
ENV = dict(HOME=str(root / "home"), TMPDIR=str(root / "tmp"), PATH="/usr/bin:/bin", CATALOG_PROGRESS="1")


def command(*arguments, app=NEW):
    return ["/usr/bin/sandbox-exec", "-p", TRAP, app / "python-runtime/bin/python3.13", "-E", "-s", "-B",
            app / "personal-search/search.py", *arguments]


def tool(*arguments, **options):
    result = subprocess.run(command(*arguments, **options), capture_output=True, text=True, env=ENV)
    if result.returncode:
        sys.exit(f"{arguments[0]} failed: {result.stderr}")
    return result.stdout + result.stderr


def ask(index, action, text=""):
    line = json.dumps(dict(id=1, do=action, text=text)) + "\n"
    result = subprocess.run(command("serve", index), input=line, capture_output=True, text=True, env=ENV)
    if result.returncode:
        sys.exit(f"{action} failed: {result.stderr}")
    return json.loads(result.stdout.splitlines()[-1])


def names(index, text):
    return [item["name"] for item in ask(index, "find", text)["documents"]]


def stored(folder, text):
    return any(text.encode() in path.read_bytes() for path in folder.rglob("*") if path.is_file())


def cut_off(how, *arguments):
    """Stop the tool while it prepares passages."""
    process = subprocess.Popen(command(*arguments), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=ENV)
    if not any(line.startswith("Progress prepare") for line in process.stdout):
        sys.exit("The tool finished before it could be stopped.")
    process.send_signal(how)
    if process.wait() not in (130, -signal.SIGKILL):
        sys.exit("The tool was not cut off.")


def check(name, passed):
    if not passed:
        sys.exit(f"FAILED: {name}")
    print("ok:", name)


def main():
    school, club, notes, index = root / "school", root / "club", root / "notes", root / "data/index"
    for folder in (school, club, notes, index.parent, root / "home", root / "tmp"):
        folder.mkdir()
    subprocess.run([sys.argv[2], school / "L07.pdf"], check=True)
    (school / "lab.md").write_text("The kernel lab is due October 30.")
    (club / "herons.txt").write_text("Heron counts at the wetland. OTTER")
    for i in range(150):
        (notes / f"{i}.md").write_text("\n\n".join(f"Note {i}.{k} BADGER on paging, locks and sockets. " * 6 for k in range(8)))

    for kind, host in (("a name lookup", "example.com"), ("a connection", "127.0.0.1")):
        attempt = [*command()[:3], "/usr/bin/nc", "-z", "-w", "1", host, "443"]
        check(f"the trap catches {kind}", subprocess.run(attempt, capture_output=True).returncode == -signal.SIGKILL)
    originals = {path: path.read_bytes() for folder in (school, club, notes) for path in folder.iterdir()}
    output = tool("index", school, index, "--also", club)
    check("fresh index", "from 3 documents" in output and "Skipped" not in output and stored(index, "OTTER"))
    hit = ask(index, "find", "semaphore maintains a counter")["documents"][0]
    check("PDF opens on its page", hit["name"] == "L07.pdf" and ask(index, "open", hit["target"])["page"] == "14")

    earlier = root / "earlier/index"
    earlier.parent.mkdir()
    tool("index", club, earlier, app=OLD)
    tool("update", earlier)
    check("index from the older app", names(earlier, "heron counts") == ["herons.txt"])

    club.chmod(0)
    gone = "herons.txt" not in names(index, "heron counts")
    tool("update", index)
    club.chmod(0o700)
    check("lost permission hides results and deletes their text", gone and not stored(index, "OTTER"))
    tool("update", index)
    check("permission given back", "herons.txt" in names(index, "heron counts") and stored(index, "OTTER"))
    tool("remove", index, club)
    check("removed folder", "herons.txt" not in names(index, "heron counts") and not stored(index, "OTTER"))

    for how in (signal.SIGINT, signal.SIGKILL):
        first = root / f"first{how}/index"
        first.parent.mkdir()
        cut_off(how, "index", notes, first)
        check(f"first index stopped by {how.name}", not first.exists())
        tool("index", school, first)
        cut_off(how, "add", index, notes)
        check(f"adding stopped by {how.name}, older results stay", "lab.md" in names(index, "kernel lab due"))
        tool("update", index)
        check("the next check finishes it", ask(index, "status")["sources"][-1]["documents"] == 150 and stored(index, "BADGER"))
        tool("remove", index, notes)
        check("and it can be removed", not stored(index, "BADGER"))
    check("nothing left in home or temporary folders", not any([*(root / "home").iterdir(), *(root / "tmp").iterdir()]))
    check("originals unchanged", originals == {path: path.read_bytes() for folder in (school, club, notes) for path in folder.iterdir()})


# A background shell job ignores Control-C, and the tool would inherit that.
signal.signal(signal.SIGINT, signal.default_int_handler)
try:
    main()
finally:
    subprocess.run(["chmod", "-R", "u+rwX", root], check=True)
    shutil.rmtree(root)
