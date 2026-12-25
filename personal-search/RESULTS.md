# Offline folder search measurements

Run from the repository root after [setup](README.md).

```sh
/usr/bin/sandbox-exec -p '(version 1)(allow default)(deny network-outbound)' \
  /usr/bin/env -i HOME="$HOME" PATH="$PATH" .venv-semantic/bin/python personal-search/evaluate.py --cold
```

A synthetic Mac run indexed 37 passages from six documents in 3.12 seconds including model load and OCR. The two saved files totaled 90,945 bytes. Peak resident memory was 590.5 MiB for the evaluator and 583.8 MiB for the largest child, measured separately. The evaluator retained a model while launching other processes. These peaks should not be added as a single-process requirement.

| Ranking | Top three | Missed question | Warm median / p95 (ms) | Fresh CLI median / p95 (s) |
|---|---:|---|---:|---:|
| Keyword | 7/8 | Damaged storage | 10.17 / 11.86 | 0.085 / 0.086 |
| Semantic exact | 8/8 | None | 20.32 / 25.04 | 3.557 / 4.598 |
| Semantic IVF | 7/8 | Database architecture | 18.54 / 21.20 | 3.251 / 3.395 |
| Hybrid exact | 7/8 | Damaged storage | 17.81 / 22.25 | 3.565 / 4.068 |
| Hybrid IVF | 7/8 | Database architecture | 20.09 / 21.67 | 3.214 / 3.700 |

The eight fixed questions in evaluate.py were held out from indexing and clustering. A hit requires the expected filename and page, paragraph or line in the first three. The same cases also serve as regression checks. This is a small synthetic comparison with one known location per question. It does not establish a winner for real libraries.

IVF probed two of six clusters. Warm timings cover 24 requests per configuration with the model already loaded, including source validation, worker startup, query encoding where applicable, ranking and location lookup. Fresh CLI timings cover eight separate launches per configuration including model loading and output generation. Nearest-rank p95 is the maximum of eight for the CLI. Other work was running on the Mac during the measurements.
