# Personal search measurements

## Standalone app, December 30, 2026

Version 0.2.0 on an M2 Pro with macOS 26.6. The benchmark gives the same results with the packaged Python 3.13, libraries and model as with the development setup: 35 of 40 searches first, 40 in the top three, and Ask 11 answered and 9 declined.

The app leaves out PyTorch, which only sped up the first index of a large folder. Encoding now uses four threads instead. For 600 passages of 20 to 150 words that took 9.2 seconds, against 23.9 seconds before, and no vector value moved by more than 0.0000002. Peak memory rose from 1.2 to 1.5 GB. One search query still takes 8 ms.

ONNX Runtime was measured too and is not used. Version 1.32.0 encodes about as fast, but its macOS build includes Microsoft telemetry that is on by default, and it needs a second copy of the model.

## Conflicting answers, December 30, 2026

Ask now gives no answer when another passage answers the same question with a different date, time or place, unless the question picks a term, course or version. Same machine, offline, with the on-device model. "Before" is `a00ed98`, described in the next section.

| Benchmark cases | Complete | Partial | Wrong or unsupported choice | Declined |
| --- | ---: | ---: | ---: | ---: |
| Answerable, 1 through 12, before | 11 | 0 | 0 | 1 |
| Answerable, 1 through 12, after | 11 | 0 | 0 | 1 |
| Ambiguous or conflicting, 13 through 17, before | 0 | 1 | 3 | 1 |
| Ambiguous or conflicting, 13 through 17, after | 0 | 0 | 0 | 5 |
| Fact missing, 18 through 20, before and after | 0 | 0 | 0 | 3 |

Cases 13, 14, 15 and 17 show the competing passages. Case 16 declines without naming the conflict, because the model's reply fails an earlier check. Case 8 still wrongly declines.

Nine more synthetic sets were each written before their first run. The author wrote the first two and four independent reviewers the others, in seven rounds. Each round ran on a version fixed after the one before it.

| First runs on new questions | Before | After |
| --- | ---: | ---: |
| Author, 44 questions: wrong or one-sided | 13 | 4 |
| Reviewer, 17 ambiguous questions: one definite answer | 17 | 5 |
| Reviewer, 43 answerable questions: right / wrong / declined | 41 / 1 / 1 | 41 / 1 / 1 |
| Second round, 20 ambiguous questions: one definite answer | 19 | 2 |
| Second round, 24 answerable questions: right / wrong / declined | 24 / 0 / 0 | 22 / 0 / 2 |
| Third round, 25 ambiguous questions: one definite answer | 23 | 2 |
| Third round, 25 answerable questions: right / wrong / declined | 24 / 0 / 1 | 22 / 0 / 3 |
| Fourth round, 15 ambiguous questions: one definite answer | 15 | 0 |
| Fourth round, 15 answerable questions: right / wrong / declined | 15 / 0 / 0 | 14 / 0 / 1 |
| Fifth round, 11 ambiguous questions: one definite answer | 11 | 0 |
| Fifth round, 13 answerable questions: right / wrong / declined | 13 / 0 / 0 | 13 / 0 / 0 |
| Sixth round, 7 ambiguous questions: one definite answer | 7 | 1 |
| Sixth round, 13 answerable questions: right / wrong / declined | 13 / 0 / 0 | 11 / 0 / 2 |
| Seventh round, 5 ambiguous questions: one definite answer | 5 | 4 |
| Seventh round, 11 answerable questions: right / wrong / declined | 9 / 0 / 2 | 8 / 0 / 3 |

Each miss led to a fix, so later runs on the same questions are not held out. The final code withholds 96 of the reviewers' 100 ambiguous questions and answers 139 of the 144 answerable ones, with none wrong. The previous version also got 139 of those 144. The one it misses gives a "choreography showing" at 6 PM when another file says "performances begin 7 PM". The first round's misses came from ordinary wording such as "Essay: October 6", syllabus tables and "you have until". The rule now treats any other date for the same subject as a conflict unless the line is clearly about something else, such as a draft.

One author question still gets "Friday" when another file gives the full date. That is true but partial.

On 94 private questions about real course files, the counts of complete, partial and declined answers did not change. None of those questions triggered a disagreement, so they only show that ordinary answers survive.

File results are unchanged at 35 of 40 first and 40 of 40 in the top three. With 5,020 files they are 35 and 39.

Every round, including targeted checks between rounds, found a few new mistakes, so expect some in daily use. The comparison is made of word rules. It can miss a conflict that names the thing differently, and it can hold back an answer when two passages only look like they are about the same thing.

## Two semesters, December 30, 2026

**Pilot decision at the time.** Package Search for testing. Keep Ask off for students until it stops choosing a single deadline when the evidence disagrees. Search cleared the proposed 90% top-three target. This is a small synthetic test, so confirm the result with students using their own questions.

The engine was at `e7c6b42` on an M2 Pro with 16 GB running macOS 26.6.2. The 40 searches and 20 Ask cases in [semester.py](semester.py) were set before scoring. No ranking or answer logic changed. The same authoring process produced both the files and questions. Several questions target the same file. The terms are simulated and "last fall" refers to Fall 2026. The tests set file modification dates but leave the system clock alone.

### File and passage results

| Library | First file | Top three | First file and passage | Matching passage within eight |
| --- | ---: | ---: | ---: | ---: |
| 20 files | 35/40 | 40/40 | 33/40 | 38/40 |
| 1,020 files | 35/40 | 39/40 | 33/40 | 37/40 |
| 5,020 files | 35/40 | 39/40 | 33/40 | 37/40 |

Only the primary document of each result counts. For passage credit the expected words must appear in that document's best passage and in its original section. The test selects the correct file automatically when it appears in the first eight. This measures what the engine offers, not how often a person will pick it.

"Last fall's lecture on indirect blocks" found the right Week 4 PDF and page 27 first. The spring query put a schedule ahead of the right lecture. A description of a missing memory page found the file but jumped to page 10 instead of 2. The nearest-neighbor slide search also missed its target slide. With extra files the sample label question fell out of the first eight.

### Speed and size

| Files / passages | Index time | Index MiB | Peak MiB, parent / largest exited child | Warm results, median / p95 | Through source load, median / p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20 / 81 | 1.0 s | 0.32 | 393 / 109 | 9 / 11 ms | 10 / 273 ms |
| 1,020 / 1,081 | 6.3 s | 4.54 | 401 / 109 | 15 / 18 ms | 16 / 287 ms |
| 5,020 / 5,081 | 8.8 s | 21.38 | 774 / 111 | 45 / 52 ms | 46 / 389 ms |

One fresh offline process per row. The first run included Ask after retrieval. The additional files are short, repetitive weather records. This tests file count, not thousands of full-length textbooks. Memory figures are separate high-water marks, not total system memory. Warm time includes result formatting. Source load starts at the same query, resolves the result and re-extracts the file, including OCR where needed. It counts successful passages only and excludes human selection and drawing the window. P95 uses nearest rank.

A separate local check sent the first eight queries through the Swift app's warm Engine, selected the expected file and opened its best page in an offscreen Reader window. Seven landed on the right page. From query dispatch through PDF view layout, the seven successes took 29 ms median and 227 ms p95. The first open was the slowest. This small check excludes typing, selection time and external apps.

### Ask

The on-device model answered 15 of 20 questions. Median time was 679 ms and p95 was 815 ms. I compared each returned claim with its actual quote and expected file. An answer that picks one disputed date fails even if it also displays a warning.

| Cases in order | Complete | Partial | Wrong or unsupported choice | Declined |
| --- | ---: | ---: | ---: | ---: |
| Answerable, 1 through 12 | 11 | 0 | 0 | 1 |
| Ambiguous or conflicting, 13 through 17 | 0 | 1 | 3 | 1 |
| Fact missing, 18 through 20 | 0 | 0 | 0 | 3 |

Case 8 missed a batch size. Cases 13 and 14 picked one of two report deadlines or exam times. Case 15 gave both pond dates without identifying the terms. Case 16 correctly declined. Case 17 led with October 12 even though the revised schedule said October 15 and another semester had a different date. The revision appeared below as a conflict. The safe outcome in all five ambiguous cases was a refusal. Model outputs can vary.

### Other search tools

All tools received the same 40 unedited search strings against the same 20 synthetic files. Only file retrieval is comparable here.

| Tool | Right file first | In first three | In first eight |
| --- | ---: | ---: | ---: |
| Personal Search, hybrid exact | 35 | 40 | 40 |
| Omni 0.25.3, Nano | 34 | 37 | 38 |

Omni used an isolated index with 20 files and the bundled CLI's grouped results, without optional OCR or decision models. One first-place result separates the tools. This sample cannot establish a general advantage.

Spotlight's folder-scoped `mdfind -interpret` returned the expected file anywhere for 4 of 40 queries (17, 23, 30 and 34). Plain `mdfind` returned the same four. All 20 filenames were indexed and ten single-word controls each returned content matches. This is a test of unchanged natural-language strings against the command-line interface. It does not measure the Spotlight panel's ranking or a user's ability to shorten a query. [Fenn](https://www.usefenn.com/) listed paid licenses and was excluded from the free comparison.

### Repeat the benchmark

After the [normal setup](README.md), rebuild the fixture helper and install the optional PowerPoint writer in the benchmark environment. Run from the repository root.

```sh
swiftc personal-search/fixture.swift -o build/personal-fixture
.venv-semantic/bin/python -m pip install python-pptx==1.0.2
cd personal-search
../.venv-semantic/bin/python evaluate.py --semester --ask --show
../.venv-semantic/bin/python evaluate.py --semester --extra-files 1000
../.venv-semantic/bin/python evaluate.py --semester --extra-files 5000
```

Read the printed claims and quotes against the expected answers. For a competitor run, create a new folder with `semester.create(path)` using a pathlib Path. Index just that folder and verify coverage. For each row of `semester.SEARCHES`, run `omni --json search "$q" --top-k 8` or `mdfind -onlyin "$folder" -interpret "$q"`. Match the exact relative path in `doc`. Keep private libraries out of these comparisons.

## December 26 baseline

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
