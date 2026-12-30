# Find documents and answers offline on macOS

Describe a file you half remember, look for a passage, or ask a question about your own documents. Everything runs on your Mac. There is no server, account or API key.

- `find` lists documents. It uses the contents, headings, file and folder names, approximate dates and file types, and it tolerates misspellings.
- `search` lists passages with their page, slide, line or paragraph.
- `ask` answers from cited quotes, using the model built into macOS. When it cannot support an answer it shows the closest passages.

`find` and `search` never use a generative model.

![A vague description finding the right lecture slide, using made-up files](../docs/screenshots/personal-search.png)

## Setup

You need Xcode Command Line Tools, Boost 1.75+, CMake 3.24+ and Python 3.11. Run from the repository root.

```sh
python3.11 -m venv .venv-semantic
.venv-semantic/bin/python -m pip install -e '.[semantic]'
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
cmake --build build --target catalog
swiftc personal-search/pdf.swift -o build/personal-pdf
swiftc personal-search/generate.swift -o build/personal-generate
```

`personal-generate` is only for `ask`. It needs macOS 26 with Apple Intelligence turned on. Rerun the build lines after updating.

Download the search model once (91 MB). Skip this if it is already cached.

```sh
.venv-semantic/bin/hf download sentence-transformers/all-MiniLM-L6-v2 \
  --revision 1110a243fdf4706b3f48f1d95db1a4f5529b4d41 \
  --include '*.json' --include '*.txt' --include 'model.safetensors'
```

To use the commands from any directory, add this to `~/.zshrc` with your own path.

```sh
docs() { ~/catalog-search/.venv-semantic/bin/python ~/catalog-search/personal-search/search.py "$@"; }
```

## Mac app

The app carries its own search engine, Python and search model. Once built, it needs neither this clone nor the setup above, and it never downloads anything.

| | |
| --- | --- |
| Mac | Apple silicon |
| macOS | 14 or later. Tested only on macOS 26.6. |
| Download | 113 MB |
| Disk | 172 MB, plus the index |
| Apple Intelligence | Optional, for Ask. Without it or macOS 26, Ask shows the closest passages instead of an answer. |

To build it you need Xcode Command Line Tools, Boost 1.75+ and CMake 3.24+. The first build downloads about 120 MB of pinned parts and checks each one.

```sh
personal-search/app/build-app.sh
```

Move `personal-search/app/.build/Catalog Search.app` to Applications and open it. The same folder has a zip of the app. It is signed only for the Mac that built it, so another Mac will refuse to open it until it is signed with a Developer ID and notarized. Licenses for everything inside are in `Contents/Resources/licenses`.

On first launch, choose the folders to search. The app shows its progress, then the keys below until you open your first document. After that, press Shift + Command + Space in any app and type what you remember.

| Press | To |
| --- | --- |
| Return | Open the document. PDFs open on the matching page. |
| Command + Return | Ask, with the quote behind each line. Off until you turn it on. |
| Option + Return | Show the file in Finder |
| Up and Down | Move through the results |
| Escape | Go back, cancel an answer or close |

The app checks for changed files every five minutes and when you open it. Add or remove folders, see skipped files, change the shortcut and turn on Ask from the folder button. The search process has no network access.

When the same file is saved in more than one place, **Review copies** lists every exact copy. Select the ones you do not need and confirm to move them to the Trash. The app reads them again first, always keeps one copy, and never changes your files any other way.

The text it reads is stored in `~/Library/Application Support/Catalog Search`. **Clear index** in the same window deletes it and your list of folders. Your files stay where they are. macOS may ask once for access to the folders you chose.

To remove everything, quit the app from its menu bar icon, move it to the Trash, then delete its data and settings. Your own files are not touched.

```sh
rm -r ~/Library/Application\ Support/Catalog\ Search
defaults delete com.zaidbrk.CatalogSearch
```

## Use the terminal

Build an index from folders you choose. Keep the index outside those folders.

```sh
docs index ~/Documents/School ~/.school-index --also ~/Documents/Trips
docs find ~/.school-index "slides from October about how zombies get cleaned up"
docs search ~/.school-index "QX7RTL" --mode keyword --folder ~/Documents/Trips
docs ask ~/.school-index "When is the lab report due?"
```

For repeated use, keep one process open. It loads once and answers until you quit.

```sh
docs session ~/.school-index
```

Type what you remember. It lists files unless the text reads like a question. Start with `/find`, `/search` or `/ask` to choose. Type a result's number to open it.

Each result shows why it matched and a command that opens it. PDFs open on the page. Other files open as extracted text with the passage selected. Copies and near copies appear under one result.

Filters work with all three commands: `--folder`, `--type` (pdf, docx, pptx, html, md or txt), `--since` and `--until` with dates like 2026-10-01.

## Keep it current

```sh
docs update ~/.school-index
docs watch ~/.school-index --interval 30
docs pause ~/.school-index
docs resume ~/.school-index
docs add ~/.school-index ~/Documents/Work
docs remove ~/.school-index ~/Documents/Trips
```

`update` runs once and `watch` keeps going until you stop it. Neither installs anything. Only new or edited text is encoded again, and a renamed file keeps its passages. A changed or deleted file disappears from results at once, even before the next update. `add` indexes one more file or folder. `remove` stops results from a source immediately and deletes its passages from the index. It never touches the original files.

`pause` stops watch from publishing changes until `resume`. `retry` runs one update even while paused.

To choose different folders, build a new index and delete the old directory. Indexes from earlier versions need to be rebuilt.

## What Ask checks

The model only drafts an answer. Code then checks each line against your documents and drops any line that fails.

- Every number, date and name must appear in one short quote or its headings, along with most of the other words. A name can also come from your question, and a number from both your question and the file name. "December 1" counts as one value.
- If the question names a course, person or number, the source of each line must mention it. A comparison may take each side from a different source.
- The quote cannot reverse the line, and cannot sit under a label such as "obsolete" or before a condition such as "only if approved".
- Text matching common patterns of instructions to a model is not sent to it. Unusual wording can get through. The document can still count as a disagreement.
- If Ask finds another passage in your library that answers the same question with a different date, time or place, it gives no answer. You get the competing passages instead. It compares words with fixed rules, so it can still miss a conflict, most often when files name the same thing differently. Name the term, course or version ("revised", "original") to pick one. Other numbers, such as points, are compared only among the closest passages, and different people's names are not compared.
- Sources are checked again after the model finishes. If one changed or was removed, there is no answer.

These checks compare words, not meaning. An answer can pass and still be incomplete, mix up who did what, or come from a practice exam instead of a syllabus. Read the quote under it. Long comparisons, calculations and whole-document summaries are weak.

The model helper has no tools and no network access, and nothing is saved between questions.

## Limits

- Scanned pages use OCR, which makes mistakes. Text inside images on a page that already has text is not read.
- Spreadsheets, email, Apple Notes, code and old .doc or .ppt files are not indexed.
- Hidden folders, package folders and build output are ignored. Symbolic links and cloud placeholders are skipped.
- Dates mean the file's modified date.
- The index holds your documents' text without encryption. Keep it in a private local folder, outside version control and cloud sync.
- Queries given on the command line can appear in shell history. The session does not save them.

## Tests and measurements

```sh
swiftc personal-search/fixture.swift -o build/personal-fixture
cd personal-search
../.venv-semantic/bin/python -m unittest test_search test_serve test_updates test_ask test_evaluate
swift test --package-path app
app/check-app.sh app/.build/Catalog-Search-0.2.0-arm64.zip ../build/personal-fixture
../.venv-semantic/bin/python evaluate.py --ask --show
```

`check-app.sh` runs the packaged app with the network, your home folder, Homebrew and the developer tools blocked.

To measure your own documents, write questions as described at the top of `evaluate.py` and pass the index and the file. Results are in [RESULTS.md](RESULTS.md).
