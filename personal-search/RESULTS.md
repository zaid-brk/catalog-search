# Personal search measurements

Measured December 26, 2026 on an M2 Pro with 16 GB and macOS 26.6.2, with outbound network access denied. "Before" is the previous version of this tool (`634ba13`) run on the same files and questions.

## Private questions about real documents

The test library is one semester of course files: slides, PDFs, Word documents, notes and web pages. The questions, answers and file names stay off GitHub.

There were 175 questions. 92 were used while building. The other 83 were frozen first and run once at the end, on commit `bbe345b`. The author of the code wrote both sets and knew their contents, so this is weaker evidence than questions from someone else. Two development labels were corrected after they were found to be wrong, and both versions were scored with the corrected ones.

### Finding a document

| | Held-out before | Held-out after | Development before | Development after |
|---|---:|---:|---:|---:|
| Questions | 38 | 38 | 43 | 43 |
| Right document first | 50% | 84% | 63% | 86% |
| In the first three | 63% | 95% | 72% | 98% |
| In the first five | 71% | 100% | 77% | 98% |
| MRR | 0.596 | 0.899 | 0.684 | 0.922 |
| Repeated documents in the first five | 35% | 0% | 36% | 0% |
| Median time | 570 ms | 13 ms | 539 ms | 12 ms |

### Finding the passage behind an answer, held-out, 31 questions

| | Before | After |
|---|---:|---:|
| First passage has a needed fact | 39% | 65% |
| In the first three | 52% | 81% |
| Share of needed facts in the first eight | 59% | 77% |

### Ask

| | Held-out before | Held-out after | Development before | Development after |
|---|---:|---:|---:|---:|
| Answerable questions | 31 | 31 | 39 | 39 |
| Answer includes every expected fact | 12 | 22 | 20 | 32 |
| Wrongly declined | 10 | 5 | 10 | 3 |
| Unanswerable questions declined | 12 of 14 | 14 of 14 | 7 of 10 | 10 of 10 |
| Median time | 1.1 s | 1.5 s | 1.1 s | 1.8 s |
| 95th percentile | 1.5 s | 4.8 s | 1.8 s | 4.8 s |

Expected facts are matched by pattern in the answer and its quotes, which is generous. Every answer was also read against its quotes. Of the 26 held-out answers, one was wrong, one was right but cited an unrelated sentence, one was circular and three were partial.

Those first two led to stricter checks after the held-out run. An independent reviewer then wrote 26 more Ask questions with answers known in advance or known to be missing. It got 14 of 18 right, one wrong and three declined, and 7 of 8 unanswerable questions declined. The errors were a date assembled from unrelated numbers, a rule from the wrong course and a room taken from the wrong form field. All three now decline.

A second reviewer aimed 25 questions at the revised checks. Of 15 answerable ones, 10 were right, three wrong, one was not a real answer and one was declined. Of 10 unanswerable ones, eight were declined. Two invented course policies led to one more fix, and now decline. Expect more errors in daily use than the table suggests.

With every later fix, checking the same saved model output again, the held-out questions give 24 answers, 21 complete, and 14 of 14 declined. The one lost was a circular definition that the pattern had counted as complete. Development questions give 31 complete and 10 of 10 declined. Neither is a held-out result any more. The table above is from `bbe345b`.

An earlier hand count of 36 development answers found 28 good, four partial and four wrong or unhelpful.

### Ranking choices, held-out documents

| | First | First three | First five | MRR |
|---|---:|---:|---:|---:|
| Keyword | 84% | 95% | 100% | 0.898 |
| Semantic | 68% | 87% | 89% | 0.779 |
| Hybrid, exact | 84% | 95% | 100% | 0.899 |
| Hybrid, IVF | 82% | 92% | 92% | 0.869 |

Keyword alone matches hybrid for documents here, partly because every mode shares the name, date and file type signals. Hybrid is better for passages (81% against 71% in the first three). Exact search costs the same as IVF at this size and misses less, so it stays the default.

### Tried and dropped

Measured on development questions only.

- A cross-encoder reranker (ms-marco-MiniLM-L6-v2) added about 490 ms for 12 passages and lowered the first-document rate from 86% to 72% when used alone. Blending it in did not help either.
- bge-small-en-v1.5 and snowflake-arctic-embed-s stayed within a few questions of MiniLM.
- Qwen3-4B gave 29 complete answers against 33 for the Apple model on the same prompts and checks. It took 4.8 s per answer and 3.4 GB of memory.

## Cost

| | Before | After |
|---|---:|---:|
| Documents and passages indexed | 319 / 18,364 | 135 / 6,554 |
| Time to build | 43.6 s | 23.0 s |
| Peak memory while building | 778 MB | 805 MB |
| Index size | 68 MB | 30 MB |

The earlier index held 213 files from package folders and build output, and no slides or web pages. A separate `find` command takes 0.27 s including startup and peaks at 275 MB. Checking for changes takes 0.13 s.

The peak while building comes from PyTorch, which now loads only for 1,500 or more new passages.

## Larger libraries

`evaluate.py --scale` repeats synthetic notes with shuffled wording. Queries use a loaded session with hybrid exact ranking.

| Passages | Build | Index | Median / p95 | Separate `find` command | Session peak memory |
|---:|---:|---:|---:|---:|---:|
| 6,554 (real) | 23 s | 30 MB | 13 / 16 ms | 0.27 s | not measured |
| 19,905 | 42 s | 84 MB | 25 / 28 ms | 0.41 s | 908 MB, with the build |
| 59,659 | 120 s | 252 MB | 52 / 62 ms | 0.73 s | 1.2 GB, with the build |

With this many near-identical distractors, hybrid search ranks the right document first for 9 of 11 questions at 19,905 passages and 8 of 11 at 59,659, down from 11 of 11 on the small set. All 11 stay in the first five at 59,659, and 10 at 19,905.

The 59,659 run shared the machine with other tests. An update rewrites the whole index, so its cost grows with the library even when one file changes.

## Synthetic check

`python evaluate.py --ask` builds nine small files. Hybrid search ranks the right document first for 11 of 11 questions. Ask answers 5 of 5 and declines 4 of 4, at 0.6 s median. These files are short and clean, so treat this as a regression check and not as expected accuracy.
