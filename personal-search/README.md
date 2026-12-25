# Search a text PDF offline on macOS

Choose one local PDF per index. PDFKit extracts each page. MiniLM encodes overlapping passages of up to 256 tokens. The C++ worker ranks passages by exact vector search through local pipes. Search prints up to three quotes and their physical page numbers. No server or API key is needed.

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

## Demo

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

Recorded output from the synthetic offline demo, with model loading progress omitted:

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

Keep indexes in a private, local directory outside version control and cloud sync. The directory contains a vector index and a plaintext JSON file with the original path, document hash, quotes and character offsets into each extracted page. Passage IDs combine the document hash, page and offsets. Removing this directory removes the saved index and leaves the PDF intact. Queries passed on the command line may appear in shell history and process listings.

Reindex into a new directory if the PDF moves, its contents change or the model changes. Search checks the source, metadata and model fingerprints. Encrypted PDFs are rejected. Pages without text are skipped. A PDF with no usable text needs OCR before indexing.

## Tests

```sh
/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)' \
  /usr/bin/env -i HOME="$HOME" PATH="$PATH" .venv-semantic/bin/python personal-search/test_search.py -v
```
