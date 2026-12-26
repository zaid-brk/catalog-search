# Search local documents offline on macOS

Select a file or folder, optionally adding more with `--also`. PDFKit extracts each page and Vision runs on pages without alphanumeric text. MiniLM encodes overlapping passages of up to 256 tokens. The C++ worker ranks passages by exact vector search through local pipes by default. Search prints up to three quotes and their physical page numbers. No server or API key is needed.

## Setup

Run from the repository root with Xcode Command Line Tools, Boost 1.75+, CMake 3.24+ and Python 3.11. Skip the environment or C++ build steps if already set up.

```sh
python3.11 -m venv .venv-semantic
source .venv-semantic/bin/activate
python -m pip install -e '.[semantic]'
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
cmake --build build --target catalog
swiftc personal-search/pdf.swift -o build/personal-pdf
swiftc personal-search/fixture.swift -o build/personal-fixture
```

If MiniLM is missing, provision the pinned snapshot once while online. Skip this if already cached.

```sh
hf download sentence-transformers/all-MiniLM-L6-v2 \
  --revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41 \
  --include '*.json' --include '*.txt' --include 'model.safetensors'
```

The default path is the standard Hugging Face cache under ~/.cache/huggingface/hub. For a trusted local snapshot elsewhere, add `--model /path/to/snapshot` before both `index` and `search`. Use the same snapshot for both. Tests use the default path.

## Search a folder

Recompile both Swift tools after updating. Keep the index outside the selected folders. From the repository root with the virtual environment active, replace the example paths with your own.

```sh
python personal-search/search.py index ~/Lectures ~/PrivateIndex --also ~/Reports
python personal-search/search.py search ~/PrivateIndex "Where did we describe the database architecture?" --mode hybrid
python personal-search/search.py search ~/PrivateIndex "QX7RTL" --mode keyword --folder ~/Reports --type txt --since 2026-01-01 --until 2026-12-31
python personal-search/search.py search ~/PrivateIndex "Papers about vector quantization" --strategy ivf --probes 2
```

Use the open command printed under a result. PDFs open on the physical page. The read-only viewer for other files selects the passage in the extracted text. DOCX locations count body paragraphs, including empty ones. UTF-8 Markdown and TXT use line numbers. Original layout, DOCX headers and embedded images are outside the text viewer's scope. OCR can make mistakes. Check codes against the original page.

The folder filter includes descendants. Dates include both endpoints in the Mac's local time. File types are pdf, docx, md and txt. Both rankings use the same eligible files. Keyword uses the catalog's BM25 over passage text. Semantic uses MiniLM. Hybrid combines up to 50 candidates per ranking by reciprocal rank fusion. Overlapping excerpts from the same section are grouped. Use exact search for completeness. IVF searches only selected clusters and can miss a passage.

Index only trusted local folders. The scanner skips symbolic links, unavailable macOS cloud placeholders and unsupported formats with a reason. It does not follow document links. A selected folder includes its subfolders and hidden files. Keep it off network mounts.

## Keeping the index current

Build a new index with this version to enable updates. Previous single-PDF and folder indexes remain readable. Their original folder permissions cannot be reconstructed from file paths alone.

```sh
python personal-search/search.py watch ~/PrivateIndex --interval 2 &
watcher=$!
python personal-search/search.py pause ~/PrivateIndex
python personal-search/search.py retry ~/PrivateIndex
python personal-search/search.py resume ~/PrivateIndex
python personal-search/search.py remove ~/PrivateIndex ~/Reports
kill "$watcher"
```

- Watch scans immediately and then waits the specified number of seconds after each pass. Restart it after closing the shell. One pass runs at a time, so edits during a rebuild are picked up together on the next scan. No login item or service is installed.
- Pause persists across restarts and prevents ordinary updates from publishing. Retry performs one reconciliation even while paused. Resume clears the pause and runs a scan. Start watch again if the process has stopped.
- Remove takes an original selection, including a file or folder that has since disappeared. Use non-overlapping selections. Removing a source denies new results immediately, then publishes a snapshot without its passages and vectors. It leaves originals alone. Already displayed text and open windows are outside the index. There is no answer cache.
- Search and open check current files against the recorded identity, content hash and modification time. Stale results disappear while new passages wait for publication. Use the printed open command for a stable passage reference. A changed or removed passage cannot redirect to another result.

Changed files are extracted again. Unchanged text reuses its embedding with the same model. The writer rebuilds the immutable C++ index, saves passage text for BM25, vectors and source metadata together, then atomically replaces the active snapshot reference. After an interrupted update, restart watch or run retry to clean partial snapshots and reconcile changes. This protects against process interruption, without promising recovery from disk failure.

## Single PDF demo

Use a new directory for each run. The following shell function blocks outbound connections for each command and clears inherited credentials from the environment.

```sh
offline_pdf() {
  /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)' \
    /usr/bin/env -i HOME="$HOME" PATH="$PATH" .venv-semantic/bin/python personal-search/search.py "$@"
}
demo=$(mktemp -d)
build/personal-fixture "$demo/lecture.pdf"
offline_pdf index "$demo/lecture.pdf" "$demo/index"
offline_pdf search "$demo/index" "How does a filesystem handle files that are too big?"
offline_pdf open "$demo/index" 27
```

The open command shows the original PDF in a PDFKit window. Close it to return to the shell. Each command starts a fresh process. Search reuses the saved index.

Excerpt from the original synthetic offline demo, with paths and open commands omitted:

```text
Indexed 28 passages from 28 pages.
1. lecture.pdf, page 27
Operating systems / Page 27
How can a filesystem address large files?
An indirect block contains pointers to other disk blocks,
allowing the filesystem to address larger files.

2. lecture.pdf, page 23
Operating systems / Page 23
A disk partition divides storage into separate volumes.

3. lecture.pdf, page 6
Operating systems / Page 6
Paging splits virtual memory into fixed size pages.

Opened page 27 of 28.
```

## Storage and limits

Keep indexes in a private, local directory outside version control and cloud sync. The directory contains selected paths, a vector index, an embedding cache and a plaintext JSON file with the original path, document hash, quotes and character offsets into each extracted page. Passage IDs combine the document hash, page and offsets. Removing this directory removes the saved index and leaves the PDF intact. Queries passed on the command line may appear in shell history and process listings.

Build a fresh index for a different model or new source selection. A renamed file within a watched folder is tracked automatically. Search checks the source, metadata and model fingerprints. Encrypted PDFs are rejected. Pages with no usable text after OCR are skipped.

## Tests

Run `python personal-search/evaluate.py` for the synthetic folder comparison, or add `--cold` to include 40 separate CLI launches. See [measurements](RESULTS.md).


```sh
/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)' \
  /usr/bin/env -i HOME="$HOME" PATH="$PATH" .venv-semantic/bin/python personal-search/test_search.py -v
/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)' \
  /usr/bin/env -i HOME="$HOME" PATH="$PATH" .venv-semantic/bin/python personal-search/test_updates.py -v
```

## Optional offline Ask

Ask requires a managed index, macOS 26 with Apple Intelligence already enabled and its on-device model available, and an SDK with Foundation Models. Search does not depend on this helper. Compile with the current macOS SDK. From the repository root after setup, try the synthetic assignment.

```sh
source .venv-semantic/bin/activate
swiftc personal-search/generate.swift -o build/personal-generate
swiftc personal-search/fixture.swift -o build/personal-fixture
swiftc personal-search/pdf.swift -o build/personal-pdf
demo=$(mktemp -d)
build/personal-fixture "$demo/Assignment 4.pdf" assignment
python personal-search/search.py index "$demo/Assignment 4.pdf" "$demo/index"
question="When is my operating systems assignment due?"
python personal-search/ask.py "$demo/index" "$question" --llm apple --view
python personal-search/search.py search "$demo/index" "$question" --mode hybrid
```

Use Open source to jump to page 2. Omit `--view` for terminal output only. The printed open command checks the stable passage again before opening. Press Ctrl-C to cancel. Drop `--llm apple` to keep Ask off. There is no persistent setting, answer cache, download, network listener or cloud fallback. If the model is missing, busy or fails, use the last command. The optional `--model` path selects MiniLM only. Ask accepts the same folder, type and date filters as Search.

Ask uses hybrid exact retrieval. It checks the snapshot, source permissions and file fingerprints before and after inference. Each request uses a fresh on-device session with at most six choices, no tools or inherited credentials and outbound networking denied. Recompile the Swift generation helper after updating.

- For direct facts like "When is the history essay due?", Ask checks for a matching statement and competing values among up to 50 grouped hits. It accepts only the complete value or statement from the referenced passage. Conflicts can produce two citations or a warning if a source is suspect.
- For questions like "Why do the greenhouse vents open automatically?", Ask ranks shorter excerpts by word overlap and MiniLM similarity. The model selects a numbered excerpt or declines. The displayed answer uses the selected source text with whitespace simplified. A separate citation preserves the literal text. When a retrieved Markdown heading provides context, it gets its own citation.

Ask can use wrapped prose, short lists and explanations containing "if" or "not". It filters suspected instructions and checks neighboring sections for misleading context. These checks are conservative heuristics. They can miss attacks, hide valid passages, or return a related passage that only partly answers the question. Precise values such as deadlines still require supported phrasing. Ask does not resolve every contradiction, calculate new results or combine arbitrary passages into an essay. Check the original, especially for OCR, tables and diagrams.

Run the offline checks below after compiling the helpers. The excerpt tests and evaluator exercise the actual system model. See [measurements and limitations](RESULTS.md).

```sh
offline_test() {
  /usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)' \
    /usr/bin/env -i HOME="$HOME" PATH="$PATH" .venv-semantic/bin/python "$@"
}
offline_test personal-search/test_ask.py -v
offline_test personal-search/test_excerpts.py -v
offline_test personal-search/evaluate_ask.py
```
