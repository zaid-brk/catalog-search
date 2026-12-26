# Offline folder search measurements

Run from the repository root after [setup](README.md).

```sh
/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)' \
  /usr/bin/env -i HOME="$HOME" PATH="$PATH" .venv-semantic/bin/python personal-search/evaluate.py --cold
```

Before incremental updates, a synthetic Mac run indexed 37 passages from six documents in 3.12 seconds including model load and OCR. The two saved files totaled 90,945 bytes. Peak resident memory was 590.5 MiB for the evaluator and 583.8 MiB for the largest child, measured separately. The evaluator retained a model while launching other processes. These peaks should not be added as a single-process requirement.

| Ranking | Top three | Missed question | Warm median / p95 (ms) | Fresh CLI median / p95 (s) |
|---|---:|---|---:|---:|
| Keyword | 7/8 | Damaged storage | 10.17 / 11.86 | 0.085 / 0.086 |
| Semantic exact | 8/8 | None | 20.32 / 25.04 | 3.557 / 4.598 |
| Semantic IVF | 7/8 | Database architecture | 18.54 / 21.20 | 3.251 / 3.395 |
| Hybrid exact | 7/8 | Damaged storage | 17.81 / 22.25 | 3.565 / 4.068 |
| Hybrid IVF | 7/8 | Database architecture | 20.09 / 21.67 | 3.214 / 3.700 |

The eight fixed questions in evaluate.py were held out from indexing and clustering. A hit requires the expected filename and page, paragraph or line in the first three. The same cases also serve as regression checks. This is a small synthetic comparison with one known location per question. It does not establish a winner for real libraries.

IVF probed two of six clusters. Warm timings cover 24 requests per configuration with the model already loaded, including source validation, worker startup, query encoding where applicable, ranking and location lookup. Fresh CLI timings cover eight separate launches per configuration including model loading and output generation. Nearest-rank p95 is the maximum of eight for the CLI. Other work was running on the Mac during the measurements.

## Incremental updates

In a separate offline test on this Mac, a fresh writer added 256 synthetic passages to a three-passage index in 3.597 seconds including model startup and publication. During that interval, 100 keyword queries for an unchanged passage took 11.73 ms median and 16.65 ms p95. Each query reopened the snapshot and C++ worker from an existing Python process. The largest child peak resident size was 561 MiB. The folder fixture with the embedding cache used 148,395 bytes in a separate run. Temporary directories and machine load affect these figures.

Run test_updates.py as described in the README. Its interruption test exits a process just before publication. Python may report a semaphore cleanup warning from the terminated process.

Keep immutable snapshots for now. The measured reads stayed responsive during this small rebuild. The measurements do not justify a mutable index or memory mapping yet. There is no append-only log to compact. Measure a larger corpus before revisiting the cost of rehashing source files, loading the vector cache and rebuilding the C++ index.

## Optional Ask

On an M2 Pro with 16 GiB and macOS 26.6.2, the Apple on-device model was already available. This required zero additional model bytes. The compiled helper was 104,944 bytes. macOS restricts access to the system model assets, so the actual weight size and total model memory are unknown. The system manages and updates this proprietary model. The app only selects the local model and requires no API key.

The offline evaluator used a fresh synthetic index with a two-page PDF, short text and Markdown files, a separate conflicting source and an excluded file. The CLI and helpers ran under an outbound denial profile with the environment cleared except HOME and PATH. The profile covers these processes. This was not a packet capture or a measurement of unrelated macOS services.

- Six of six supported questions returned correct answers. All six cited the expected file, location and literal quote. Manual comparison confirmed all six values, including the time, with zero unsupported answers in six returned answers.
- Six of six unsupported questions produced no answer. These include an excluded exam date, an instruction to give a false answer, negation and a question about time with only a location available. A separate conflict check showed both quotes and declined to choose.
- The saved-index assignment CLI took 5.089 seconds in a fresh process. A separate timed run took 4.80 seconds with peak RSS of 548.3 MiB. A fresh helper process alone took 0.73 seconds including inference and peaked at 20.5 MiB RSS. System inference services may already have been warm. These are process measurements, not cold boot times or the full cost of the shared model.
- Across the 12 questions with MiniLM loaded, median / maximum elapsed times were 29.86 / 39.75 ms for separate retrieval runs, 617.02 / 844.06 ms for generation including helper startup, and 648.17 / 877.37 ms end to end without the optional dialog. Other tests ran concurrently. Each generation started a new session. Evaluator peak RSS was 568.5 MiB and the largest child reached 552.7 MiB.

The fixed examples exercise supported wording and cannot predict accuracy on a real library. The refusal count includes deterministic validation. It does not measure the model in isolation.

A repeat of the folder benchmark reproduced the hit counts above. Warm exact semantic median was 20.07 ms and fresh CLI median was 3.145 seconds. The 256-passage update took 3.467 seconds with 100 concurrent keyword reads at 15.54 ms p95.
