# 002 — Gold set and evaluation harness (M1)

Status: draft, awaiting the owner's approval. No code is written until it's approved.

Milestone: M1 in [PROJECT.MD](../../PROJECT.MD#milestones): "The gold set is written and checked. The harness computes every metric above from a run's saved output."

## Goal

Make every later change measurable before any of it is built. After M1, M3 (retrieval) and M4 (answers) can each save a run's output in one format, and one command turns that output, plus the grades for it, into every metric in PROJECT.MD's Quality section, per split and per question type.

M1 builds no retrieval, no answering and no API client. It doesn't call the Anthropic API.

## Scope

1. **The gold set:** 50 questions over 20–30 papers the owner picks, each with an answer and the evidence that supports it, drafted by Claude and checked by the owner.
2. **Its storage:** the committed part in `evals/gold/` (questions, answers, paper identities, pages), and the verbatim evidence quotes in a local file git ignores.
3. **A validator** (`make gold-check`) for the gold set's format, and, where the PDFs and the local quotes are present, for every quote being on the page it names.
4. **The run format:** what M3 and M4 save for each question, and the format of grade files.
5. **The harness** (`make eval-report RUN=<dir>`): every metric from a run's saved output and its grades.
6. **The judge decision:** which model grades answers, and how it is checked against the owner's grades. It is built in M4, with the LLM client and the cost ledger.
7. **The measured-prompt check** that CLAUDE.md asks for ("Changing a measured prompt ... fails a test until it's measured again"), deferred from M0 to M1 by spec 001 ("It needs the evaluation folders from M1").

### Not in scope

- Producing runs: retrieval is M3, answers are M4. M1's tests use small hand-written runs.
- Building the judge or making any API call (M4: Invariant 3 puts every call behind the LLM client and its ledger).
- Ingestion and the library folder's final location (M2).
- Scoring multi-hop questions against a bar. They are tagged and reported, and get bars with the multi-hop spec after v1.

## Decisions already made

| Decision | Source |
|---|---|
| About 50 questions over 20–30 papers; Claude drafts, the owner checks every one | PROJECT.MD, Quality |
| `dev` for tuning, a held-out split run once per measured change | PROJECT.MD, Quality; CLAUDE.md, Prompts |
| Metrics: retrieval recall, citation precision, answer correctness, abstention, cost per answer, 95th-percentile latency | PROJECT.MD, Quality |
| Evaluation runs are local commands; CI can't run them | PROJECT.MD, Quality |
| No paper text committed; papers named by DOI or title | PROJECT.MD, Invariant 5 |
| Mix: 20 single-paper, 15 multi-paper, 7 multi-hop (tagged, not scored against a bar in v1), 8 unanswerable. Split: 30 `dev`, 20 held-out, stratified by type and spread across papers | Owner, 2026-12-11 |
| Committed: questions, answers, paper identities and pages. Local only, git-ignored: the verbatim evidence quotes | Owner, 2026-12-11 |
| Claude reads the papers the owner picks, in Claude Code sessions, to draft the gold set. This sends their text to Anthropic outside Papyr's own pipeline; it is an explicit, one-off exception to Invariant 5, recorded there | Owner, 2026-12-11 |
| The judge is decided in this spec and built in M4: Claude Sonnet 5.5 on the Batch API, accepted only if it agrees with the owner's grades often enough (see Judge) | Owner, 2026-12-11 |

## Design

### Identifying papers and evidence

Passages don't exist until M2, and their size isn't chosen until M3, so the gold set can't point at passages. It points at **evidence**: a paper, a page and a verbatim quote.

- **A paper** is identified by the SHA-256 of its PDF file. That is stable across parsers and ingestion runs, says nothing about the content, and lets the harness match a run's passages to the gold set without a shared database ID. `papers.jsonl` also records the DOI (when there is one) and the title, so a person can tell which paper it is.
- **A page** is the PDF's physical page, counted from 1, not the number printed on it.
- **A quote** is a verbatim span from that page, normally one to three sentences. It lives only in the local file.

Text is compared after **normalisation**: Unicode NFKC, lower case, a hyphen at a line end joined to the next word, and every run of whitespace collapsed to one space. Words are the normalised text split on spaces.

### Files

```
evals/gold/papers.jsonl          # committed: one line per paper
evals/gold/questions.jsonl       # committed: one line per question
evals/gold/evidence.local.jsonl  # local only (.gitignore: *.local.*): the quotes
```

`papers.jsonl`:

```json
{"paper": "p01", "sha256": "<64 hex>", "doi": "10.1109/...", "title": "...", "year": 2023}
```

`questions.jsonl`:

```json
{"id": "q001", "split": "dev", "type": "single", "status": "checked",
 "question": "...", "answer": "...",
 "evidence": [{"id": "q001-e1", "paper": "p01", "page": 4}]}
```

- `split` is `dev`, `heldout`, or `unassigned` while drafting (a `checked` question can't be `unassigned` once splits are assigned; see Drafting process); `type` is `single`, `multi`, `multihop` or `unanswerable`; `status` is `draft` or `checked`.
- `single` has evidence from one paper, `multi` and `multihop` from at least two, `unanswerable` none.
- `answer` is a paraphrase, never a quote: for an unanswerable question it says what the library lacks.

`evidence.local.jsonl`:

```json
{"id": "q001-e1", "quote": "..."}
```

### Validator: `make gold-check`

It always checks the committed files, and CI runs that part through a test:

- every line parses, with exactly the fields above, and IDs are unique;
- every evidence `paper` is in `papers.jsonl`; evidence counts match each type;
- no committed file has a `quote` field.

When `evidence.local.jsonl` and the PDFs are present (located through `PAPYR_LIBRARY_DIR`, matched by SHA-256), it also checks:

- every evidence ID has exactly one quote, and every quote one evidence ID;
- every quote is found, after normalisation, in the text PyMuPDF extracts from the page it names;
- no committed answer shares a run of 12 or more words with any quote, so answers stay paraphrases.

It prints the mix by split and type, and the number of questions still `draft`. It exits non-zero on any failure.

### Drafting process

1. The owner picks 20–30 papers and puts the PDFs in the folder `PAPYR_LIBRARY_DIR` names.
2. Claude reads them in Claude Code sessions and drafts questions in batches of about 10, each with an answer, evidence and quotes, written straight into the three files with `status: draft`. Unanswerable questions are ones a researcher in the field would plausibly ask, whose answer Claude checked is in none of the papers.
3. `make gold-check` passes for each batch before the owner sees it.
4. The owner checks every question, edits it or drops it, and sets `status: checked`. The gold set is done when all 50 are checked and the mix and splits match the decision table.
5. Splits are assigned once all 50 are checked, stratified by type and spread so that no paper's questions all land in one split.

### Run format

M3 and M4 save each run in a local directory, never committed (`.gitignore: runs/`), because passages are paper text:

```
runs/<run-id>/manifest.json
runs/<run-id>/answers.jsonl
runs/<run-id>/grades.jsonl     # added by grading
```

`manifest.json` holds the run ID, the split, the time, the git commit, the configuration (models, prompt versions, retrieval settings) and a fingerprint of that configuration.

One line of `answers.jsonl` per question:

```json
{"id": "q001",
 "retrieved": [{"rank": 1, "paper": "<sha256>", "page_start": 4, "page_end": 4, "text": "..."}],
 "answer": "..." , "abstained": false,
 "citations": [{"index": 0, "paper": "<sha256>", "page": 4, "passage": "...", "claim": "..."}],
 "cost_usd": 0.0012, "latency_s": 3.4}
```

A retrieval-only run (M3) leaves `answer` null and `citations` empty. One line of `grades.jsonl` per answered question:

```json
{"id": "q001", "grader": "owner", "correctness": "correct",
 "citations": [{"index": 0, "supports": true}]}
```

`correctness` is `correct`, `partial` or `incorrect`; `grader` is `owner` or a model ID.

### Metrics

Computed per split, and per type within it. `multihop` is reported but excluded from the overall rows until the multi-hop spec gives it bars.

- **Retrieval recall@k** (answerable questions): the share of evidence items covered by the top-k retrieved passages. An item is covered when one passage from the same paper contains a run of words matching at least 80% of the quote's words (longest common run of words, after normalisation). Reported for k = 5, 10 and 20.
- **Citation precision** (answered questions with citations): the share of graded citations with `supports: true`.
- **Answer correctness** (answerable questions): correct 1, partial 0.5, incorrect 0, abstained 0, averaged.
- **Abstention:** on unanswerable questions, the share abstained (higher is better); on answerable ones, the share abstained (false abstention, lower is better).
- **Cost per answer:** the mean of `cost_usd`, and the run's total.
- **Latency:** the 95th percentile of `latency_s`, by the nearest-rank method.

Every metric is reported with its count (for example "17/20"), because 20 held-out questions move a share by 5 points each.

### Harness: `make eval-report RUN=<dir>`

It reads the run's files and the committed gold set, computes the metrics, prints a table and writes `runs/<run-id>/report.json`. It needs no PDFs and no quotes, except for retrieval recall, which needs `evidence.local.jsonl`; without it, recall is reported as "not computed". It refuses a run whose question IDs aren't all in the gold set, or a held-out run whose configuration fingerprint is already in `evals/gold/heldout_log.jsonl`. After a held-out report it appends the fingerprint there, so each measured change sees the held-out split once (CLAUDE.md, "measure the held-out split once").

### Judge

Claude Sonnet 5.5, through the Batch API, decided here and built in M4. It grades each answered question's correctness against the gold answer, and each citation's support for its claim, and writes `grades.jsonl` with its model ID as `grader`.

It is accepted only after calibration: the owner grades about 20 `dev` answers by hand, the judge grades the same ones, and the judge is used only if it agrees with the owner on at least 85% of correctness grades and 85% of citation grades. Calibration repeats when the judge's prompt or model changes. The judge prompt follows CLAUDE.md's Prompts procedure in M4.

Estimated cost, from PROJECT.MD's figures: grading a 50-question run with Sonnet 5.5 on the Batch API costs about $0.70.

### Measured-prompt check

Each measured prompt gets `evals/<name>/measured_prompt.json`:

```json
{"prompt_files": {"src/papyr/answering/prompts/answer_v1.md": "<sha256>"}, "run": "<run-id>"}
```

A test hashes every file listed and fails, naming the file, if one no longer matches. CLAUDE.md also names anchors and starter tags; Papyr has none, so the check covers prompt files, and any later measured input file can be listed the same way. Re-measuring updates the hash and the run ID. M1 has no prompts yet, so the test runs over whatever `evals/*/measured_prompt.json` exist (none at first), and its behaviour is tested on fixtures.

### Code

`src/papyr/evaluation/`: the gold-set model and validator, the run and grade readers, the metrics and the report. PyMuPDF is added as a dependency for the page-text check (PROJECT.MD already names it as the fallback parser).

## Acceptance criteria

**AC1 — The committed gold set validates.** With no local quotes or PDFs present, `make gold-check` exits 0 on a gold set that follows the format, and exits non-zero naming the line for each of: a duplicate question ID; a line missing `split`; an evidence `paper` not in `papers.jsonl`; a `single` question with evidence from two papers; a `multi` question whose two evidence items come from the same paper; an `unanswerable` question with evidence; a `quote` field in `questions.jsonl`.

**AC2 — Quotes are checked against the PDFs.** With a test PDF generated at test time (never committed), whose page 2 reads "Electroluminescence imaging reveals micro-cracks in monocrystalline cells.":
- a quote of "electroluminescence imaging reveals micro-cracks" on page 2 passes;
- the same quote on page 1 fails, naming the evidence ID and page;
- a quote split by a line-end hyphen in the PDF ("micro-" / "cracks") still passes;
- an evidence ID with no quote, and a quote with no evidence ID, each fail;
- an answer containing 12 consecutive words of a quote fails; one sharing 11 passes.

**AC3 — Retrieval recall.** For a question with two evidence items, where the top 5 passages contain the first quote in full, and the second quote's best passage matches 7 of its 10 words only at rank 12: recall@5 = 0.5, recall@10 = 0.5, recall@20 = 0.5 (7/10 < 80%). Matching 8 of 10 at rank 12 makes recall@20 = 1.0 and recall@10 = 0.5; the same match at rank 10 makes recall@10 = 1.0. A passage from a different paper with the quote in full doesn't count, and neither do two passages holding half the quote each.

**AC4 — Answer metrics.** A run over 4 answerable questions graded correct, partial, incorrect, and one abstained, plus 2 unanswerable questions of which 1 abstained: correctness = 1.5/4 = 0.375, false abstention = 1/4, abstention on unanswerable = 1/2. Citations graded true, true, false: citation precision = 2/3. Latencies 1 to 20 seconds: p95 = 19 s. Costs 0.01, 0.02, 0.03: mean $0.02, total $0.06. `multihop` questions appear in their own row and not in the overall row.

**AC5 — The harness guards its inputs.** It refuses a run with a question ID not in the gold set. It refuses a second held-out report with the same configuration fingerprint, and accepts a held-out report with a new one, appending it to the log. Without `evidence.local.jsonl`, it reports recall as "not computed" and still reports every other metric.

**AC6 — Measured prompts.** With a fixture `measured_prompt.json` whose hash matches its prompt file, the check passes; after one character of the prompt changes, it fails and names the file.

**AC7 — The gold set is written and checked.** `make gold-check`, run on the owner's machine with the PDFs and the local quotes, exits 0 and prints 50 questions, all `checked`: 20 single, 15 multi, 7 multihop and 8 unanswerable, with 30 `dev` and 20 `heldout`, and every type present in both splits.

### What isn't tested, and why

- AC7 is checked on the owner's machine: CI has neither the PDFs nor the quotes.
- The drafting itself: its output is checked by the validator and by the owner.

## Open questions

The design and the acceptance criteria follow each recommendation below. A different answer changes them before any code is written.

1. **The bars.** Proposed, to be revised once in M3/M4 if the first measurements show them clearly wrong, and only with the owner's approval:
   - retrieval recall@10 ≥ 0.85 for single-paper, ≥ 0.75 for multi-paper (M3's bar);
   - citation precision ≥ 0.90;
   - answer correctness ≥ 0.75 single-paper, ≥ 0.60 multi-paper;
   - abstention on unanswerable ≥ 0.75 (6 of 8), false abstention ≤ 0.10;
   - cost per answer ≤ $0.03; p95 latency ≤ 20 s.
2. **The evidence-match rule:** a passage covers a quote when it contains a run matching ≥ 80% of the quote's words. Recommended: as written. Alternatives: an exact substring (stricter, penalises chunk boundaries) or a lower threshold.
3. **Recall's k:** reported at 5, 10 and 20, with the bar at 10. Recommended: as written.
4. **The held-out log.** Recommended: committed `evals/gold/heldout_log.jsonl`, enforced by the harness, as designed. The alternative is a convention without enforcement.
5. **PyMuPDF's licence.** PyMuPDF is AGPL-3.0 (or commercial). PROJECT.MD already plans it as the fallback parser. For a public repository with no licence yet, using it is fine for personal use, but it constrains how Papyr could be licensed or distributed later. Recommended: use it, and record the constraint in PROJECT.MD. The alternative for M1 alone is `pypdf` (BSD), with weaker text extraction.
6. **Where the PDFs live for M1:** recommended `PAPYR_LIBRARY_DIR` in `.env`, pointing at a folder outside the repository. M2 may change how the library is configured.
7. **Correctness scale:** recommended three levels (correct 1, partial 0.5, incorrect 0). The alternative is binary, which is easier for the judge to match but loses partial credit.
8. **Smaller design choices I made, for your review:** papers identified by the PDF's SHA-256 (alongside DOI and title); pages counted as the PDF's physical pages; the text normalisation rules; answers must not share 12 or more consecutive words with a quote; latency p95 by the nearest-rank method; `multihop` reported but left out of overall rows; calibration on about 20 `dev` answers. Recommended: as written.
