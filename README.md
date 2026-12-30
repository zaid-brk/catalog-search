# Catalog Search

A product search engine built in C++ which I'm using to explore how vector search works, especially when queries also have filters. The same engine also runs [Personal Search](#personal-search), a Mac app that finds your own documents offline.

**Try the product search:** https://catalog-search-web.onrender.com

The engine supports exact search and an IVF index that groups similar products together. You can search for a brand to filter by, change how many groups get searched, and compare the results and timings. There's also a simple planner that chooses between checking every eligible product and using the index.

C++ handles vector indexing, filtering, and retrieval. Python handles data preparation, MiniLM embeddings, keyword ranking, and rank fusion. The Vite demo uses a FastAPI service to connect to the C++ API.

## Demo

Hybrid search for "winter boots" with the Timberland brand filter on the 10,000-product Amazon ESCI catalog. The timing readout sits above the ranked products.

![Hybrid search results for winter boots filtered to Timberland, with ranking and timing details](docs/screenshots/catalog-search-hybrid.png)

<details>
<summary>IVF search example</summary>

The same query with IVF and eight clusters selected.

![IVF search results for winter boots filtered to Timberland, with eight clusters selected](docs/screenshots/catalog-search-ivf.png)

</details>

## Personal Search

Press Shift + Command + Space in any Mac app and describe a file you half remember. It searches PDFs, slides, Word documents, notes and saved web pages in the folders you choose, then opens the PDF on the matching page.

![Personal Search finding the right lecture slide from a vague description, using made-up course files](docs/screenshots/personal-search.png)

- **Private:** searching and asking run on the Mac with network access blocked. No account, API key or server.
- **Vague searches:** it combines meaning, keywords, file names, dates and file types, and tolerates typos.
- **Ask:** the model built into macOS drafts an answer, and code checks each line against a quote from your files. It can still be wrong, so the quotes are shown.
- **Copies:** it lists files saved more than once and moves the extras to the Trash only after you confirm.

I tested it on a semester of my own course files with 38 questions set aside until the end. The right document came first for 84% and in the first five for all of them, with a 13 ms median. The questions came from the same author as the code, so treat that as weaker evidence than questions from other people. The [full results](personal-search/RESULTS.md) include what it got wrong.

It needs macOS 14 or later and is built from source. Ask needs macOS 26 with Apple Intelligence. See the [setup guide](personal-search/README.md).

## Running it

This sets up the product search. The Mac app has its own [setup guide](personal-search/README.md).

You need a C++20 compiler, Boost 1.75+, Python 3.11, and Node 22.12+.

```sh
git clone https://github.com/zaid-brk/catalog-search.git
cd catalog-search
python3 scripts/setup_semantic.py
```

The setup script installs the Python/build dependencies, runs the C++ tests, builds the frontend, and prepares 10,000 products from the [Amazon ESCI dataset](https://github.com/amazon-science/esci-data). It downloads the full source files before sampling.

Wait for `Real semantic catalog ready`, then start the app:

```sh
.venv-semantic/bin/python scripts/dev.py --dataset data/esci-10000
```

Open http://127.0.0.1:8000. Use Ctrl + C to stop both.

The app searches the loaded catalog instead of the live internet. The optional brand filter suggests matching brands as you type. If you leave it blank you search all brands, and it doesn't extract constraints like price from your search text.

Use **Search mode** to compare Keyword (BM25 over product titles), Semantic (the default vector search), and Hybrid (both rankings combined). The brand filter applies in all three modes. Vector search settings apply to Semantic and Hybrid.

For a small offline demo after building:

```sh
.venv-semantic/bin/python -m catalog_search.prepare --source fixture --output data/fixture
build/catalog build --input data/fixture/catalog.jsonl --output data/fixture/catalog.csidx --clusters 16
.venv-semantic/bin/python scripts/dev.py
```

That fixture has 216 handwritten products and uses word hashing instead of a language model, the interface allows you to see which mode is running.

## Deploy

The repo deploys to [Render](https://render.com) for free: the API as a web service from the `Dockerfile`, and the page as a static site. The image runs the C++ engine and the gateway in one 512 MB container and encodes queries with the ONNX export of the same MiniLM model, so it doesn't need PyTorch.

1. In the Render dashboard, choose **New**, then **Blueprint**, and connect this repository.
2. Render reads `render.yaml` and creates the free Docker web service and the static site. Apply it and wait for the first deploy to finish.
3. If your API URL differs, set `VITE_API_URL` on the static site to it and redeploy the static site.
4. Open the static site's `onrender.com` URL.

The build downloads the prebuilt 10,000-product catalog from the `data-esci-10000-v1` release and the model from Hugging Face, and checks both against fixed SHA-256 hashes. A free web service sleeps after 15 minutes without traffic. The static page still opens instantly and shows WAKING until the API is back, usually within a minute.

To run the same image locally:

```sh
docker build -t catalog-search .
docker run --rm -p 10000:10000 catalog-search
```

The catalog data is derived from the [Shopping Queries Dataset (ESCI)](https://github.com/amazon-science/esci-data) by Amazon Science, licensed under Apache 2.0. The release includes its license, notice, and a description of the changes.

## Tests

```sh
.venv-semantic/bin/ctest --test-dir build --output-on-failure
.venv-semantic/bin/python -m unittest discover -s python/tests -v
.venv-semantic/bin/python scripts/smoke_http.py
```

The tests cover ranking, filters, invalid inputs, concurrent reads, index files, and comparison against a NumPy baseline. The HTTP test needs the offline fixture prepared first. The ONNX encoder test runs when `onnxruntime` is installed and `CATALOG_ONNX_MODEL` points to a folder holding the model's `onnx/model.onnx` and `tokenizer.json`.

## Benchmarks

The [hybrid search benchmark](docs/HYBRID_SEARCH.md) compares the three modes on held-out Amazon ESCI relevance judgments and measures search latency through the gateway.

The benchmark scripts compare exact search, IVF, and the planner using separate development and test queries. They record recall, latency, comparisons, and the machine/configuration used.

```sh
.venv-semantic/bin/python -m catalog_search.prepare --source synthetic --limit 100000 --output data/synthetic-100k
build/catalog build --input data/synthetic-100k/catalog.jsonl --output data/synthetic-100k/catalog.csidx --clusters 64
.venv-semantic/bin/python -m catalog_search.evaluate --dataset data/synthetic-100k --index data/synthetic-100k/catalog.csidx --output benchmarks/runs/test
```

Saved runs include the original [synthetic experiment](benchmarks/example-synthetic-100k/REPORT.md) and real Amazon ESCI catalogs with [10,000](benchmarks/example-esci-10k/REPORT.md) and [100,000](benchmarks/example-esci-100k/REPORT.md) products. The [real-data results](docs/REAL_DATA_RESULTS.md) explain development-only planner calibration, held-out recall/latency, FAISS references, and reproduction commands. Retrieval timings exclude text encoding and HTTP, recall measures agreement with exact vector neighbors, not shopper relevance.

A [profile-guided scoring optimization](docs/VECTOR_SCORING.md) includes paired before/after measurements on those real catalogs. On the measured 100k workload, unfiltered exact retrieval improved from 21.94 ms to 7.56 ms median with the same returned IDs.

There's also a small C++ allocation benchmark:

```sh
cmake --build build --target catalog-allocation-bench
build/catalog-allocation-bench data/synthetic-100k/catalog.csidx 200
```

Search now uses `std::span` to read a single filter's existing posting list without copying it. Unfiltered searches skip the eligibility list entirely, and unfiltered IVF also skips the eligibility mask. Combined filters still build a request-local intersection so concurrent searches don't share mutable buffers.

On the 100,000-vector, 64-dimension synthetic index above, using the same benchmark against `fae97e9` and the updated engine:

| Unfiltered search | Requested bytes/query before | After | Allocations before → after |
| --- | ---: | ---: | ---: |
| Exact | 400,752 | 752 | 12 → 11 |
| IVF | 501,264 | 1,264 | 14 → 12 |

These are C++ `new` allocation requests during search, averaged over 200 repetitions of one fixed query in a Release build on macOS with Apple Clang. They exclude index loading and allocator overhead; they aren't peak memory usage or a general latency result. The executable also measures single-brand and single-color filters.

More on the [implementation](docs/ARCHITECTURE.md) and [benchmark measurements](docs/BENCHMARKS.md).

## License

The code is under the [MIT License](LICENSE). The Amazon ESCI data stays under Apache 2.0, and the parts bundled in the Mac app keep [their own licenses](personal-search/app/licenses/README.txt).
