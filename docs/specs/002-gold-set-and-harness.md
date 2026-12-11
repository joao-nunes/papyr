# 002 — Gold set and evaluation harness (M1)

Status: approved by the owner on 2026-12-11, with every open question answered as recommended. Amended on 2026-12-11 to add 50 summary questions (100 in all) with `focus` and `critical` fields. The amendment's owner decisions are the rows marked "amendment" in the decision table; everything else it adds is in its open questions A1–A4, which the owner approved on 2026-12-11, all as recommended. The amendment reopens M1's validator and harness, which are changed test-first, with mutants M20–M22.

Milestone: M1 in [PROJECT.MD](../../PROJECT.MD#milestones): "The gold set is written and checked. The harness computes every metric above from a run's saved output."

## Goal

Make every later change measurable before any of it is built. After M1, M3 (retrieval) and M4 (answers) can each save a run's output in one format, and one command turns that output, plus the grades for it, into every metric in PROJECT.MD's Quality section, per split and per question type.

M1 builds no retrieval, no answering and no API client. It doesn't call the Anthropic API.

## Scope

1. **The gold set:** 100 questions over 20–30 papers the owner picks: 50 factual, and 50 that summarise a paper's methodology, contributions, discussion or conclusions, at least 25 of them critically, each with an answer and the evidence that supports it, drafted by Claude and checked by the owner.
2. **Its storage:** the committed part in `evals/gold/` (questions, answers, paper identities, pages), and the verbatim evidence quotes in a local file git ignores.
3. **A validator** (`make gold-check`) for the gold set's format, and, where the PDFs and the local quotes are present, for every quote being on the page it names.
4. **The run format:** what M3 and M4 save for each question, and the format of grade files.
5. **The harness** (`make eval-report RUN=<dir>`): every metric from a run's saved output and its grades.
6. **The judge decision:** which model grades answers, and how it is checked against the owner's grades. It is built in M4, with the LLM client and the cost ledger.
7. **The measured-prompt check** that CLAUDE.md asks for ("Changing a measured prompt ... fails a test until it's measured again"), deferred from M0 to M1 by spec 001 ("It needs the evaluation folders from M1").
8. **The developer guide** updated to match: runs live in `runs/` (git-ignored), `evals/<name>/` holds only `measured_prompt.json`, and the "Change a prompt" recipe points at `make eval-report`.

### Not in scope

- Producing runs: retrieval is M3, answers are M4. M1's tests use small hand-written runs.
- Building the judge or making any API call (M4: Invariant 3 puts every call behind the LLM client and its ledger).
- Ingestion and the library folder's final location (M2).
- Scoring multi-hop questions against a bar. They are tagged and reported, and get bars with the multi-hop spec after v1.

## Decisions already made

| Decision | Source |
|---|---|
| 100 questions over 20–30 papers (about 50 before the 2026-12-11 amendment); Claude drafts, the owner checks every one | PROJECT.MD, Quality |
| `dev` for tuning, a held-out split run once per measured change | PROJECT.MD, Quality; CLAUDE.md, Prompts |
| Metrics: retrieval recall, citation precision, answer correctness, abstention, cost per answer, 95th-percentile latency | PROJECT.MD, Quality |
| Evaluation runs are local commands; CI can't run them; they use the Batch API | PROJECT.MD, Quality and Budget |
| No paper text committed; papers named by DOI or title | PROJECT.MD, Invariant 5 |
| ~~Mix: 20 single-paper, 15 multi-paper, 7 multi-hop (tagged, not scored against a bar in v1), 8 unanswerable. Split: 30 `dev`, 20 held-out, stratified by type and spread across papers~~ Replaced by the next two rows | Owner, 2026-12-11 |
| 100 questions. Focus `fact`: 20 single-paper, 15 multi-paper, 7 multi-hop (tagged, not scored against a bar in v1), 8 unanswerable. Focus `summary`: 50 questions that summarise a paper's methodology, contributions, discussion or conclusions: 32 single-paper, 12 multi-paper, 6 multi-hop. At least 25 of the 50 are critical about the work, and tagged so | Owner, 2026-12-11, amendment |
| Split: 60 `dev`, 40 held-out (the 60/40 ratio the owner chose), stratified by type and spread across papers (stratification also by focus and critical tag: A4). Reports show summary questions in their own rows, apart from the factual rows | Owner, 2026-12-11, amendment |
| Committed: questions, answers, paper identities and pages. Local only, git-ignored: the verbatim evidence quotes | Owner, 2026-12-11 |
| Claude Code sessions may read the gold-set PDFs, `evals/gold/evidence.local.jsonl` and `runs/` during M1–M4: to draft the gold set, and to debug retrieval and read reports. This sends their text to Anthropic outside Papyr's own pipeline; it is an explicit exception to Invariant 5, recorded there | Owner, 2026-12-11 |
| The judge is decided in this spec and built in M4: Claude Sonnet 5.5 on the Batch API, accepted only if it agrees with the owner's grades often enough (see Judge) | Owner, 2026-12-11 |

## Design

### Identifying papers and evidence

Passages don't exist until M2, and their size isn't chosen until M3, so the gold set can't point at passages. It points at **evidence**: a paper, a page and a verbatim quote.

- **A paper** is identified by the SHA-256 of its PDF file. That is stable across parsers and ingestion runs, says nothing about the content, and lets the harness match a run's passages to the gold set without a shared database ID. `papers.jsonl` also records the DOI (when there is one) and the title, so a person can tell which paper it is.
- **A page** is the PDF's physical page, counted from 1, not the number printed on it.
- **A quote** is a verbatim span from that page, normally one to three sentences. It lives only in the local file.

Text is compared after **normalisation**, applied the same way to quotes, PDF page text and run passages: first, a hyphen, dash or soft hyphen followed by a line break is deleted together with the break (and any whitespace around it), joining the two halves; then Unicode NFKC; lower case; every punctuation character (Unicode category P, which includes hyphens and dashes) and soft hyphen removed; every run of whitespace collapsed to one space. Words are the normalised text split on spaces.

The first step is what makes line-end hyphens harmless: PyMuPDF extracts "Electro-⏎luminescence" and "micro-⏎cracks", which the join turns into "electroluminescence" and "microcracks". Removing punctuation afterwards makes a quote written "micro-cracks" or "microcracks" normalise to the same text. Without the join, the break would become a space and split each word in two.

### Files

```
evals/gold/papers.jsonl          # committed: one line per paper
evals/gold/questions.jsonl       # committed: one line per question
evals/gold/evidence.local.jsonl  # local only (.gitignore: *.local.*): the quotes
evals/gold/heldout_log.jsonl     # committed: one line per held-out report
```

`papers.jsonl`:

```json
{"paper": "p01", "sha256": "<64 hex>", "doi": "10.1109/...", "title": "...", "year": 2023}
```

`questions.jsonl`:

```json
{"id": "q001", "split": "dev", "type": "single", "focus": "fact", "status": "checked",
 "question": "...", "answer": "...",
 "evidence": [{"id": "q001-e1", "paper": "p01", "page": 4}]}
```

- `split` is `dev`, `heldout`, or `unassigned` while drafting (splits are assigned once all 100 are checked; see Drafting process); `type` is `single`, `multi`, `multihop` or `unanswerable`; `focus` is `fact` or `summary`; `status` is `draft` or `checked`. A `summary` question also has `critical`, `true` or `false`; a `fact` question has no `critical` field.
- `summary` asks for a summary of a paper's methodology, contributions, discussion or conclusions, or compares them across papers. A `multihop` summary first identifies the paper from a clue ("the detector deployed on a Google Coral Edge TPU"), then summarises it. A **critical** one (`critical: true`) asks what a paper's limitations are, whether its evidence supports its claims, whether its comparisons are fair, or what threatens the validity of its results. A critical answer rests only on evidence in the library: what the paper states, what its own tables or figures show (for example a baseline that beats the proposed model), or what another paper in the library reports. It never relies on knowledge from outside the library. A `summary` question of type `unanswerable` is refused.
- `single` has evidence from exactly one paper; `multi` from at least two papers; `multihop` at least two evidence items, from one paper or several (a chain can stay inside one paper); `unanswerable` none.
- `answer` is a paraphrase, never a quote: for an unanswerable question it says what the library lacks.

`evidence.local.jsonl`:

```json
{"id": "q001-e1", "quote": "..."}
```

### Validator: `make gold-check`

It always checks the committed files, and CI runs that part through a test:

- every line parses, with exactly the fields above and only the allowed values, and IDs are unique;
- every evidence `paper` is in `papers.jsonl`; evidence matches each type's rule above;
- no committed file has a `quote` field.

When `evidence.local.jsonl` is present, it also checks the quotes against the PDFs (located through `PAPYR_LIBRARY_DIR`, matched by SHA-256). It fails, naming each paper, if `PAPYR_LIBRARY_DIR` is unset or any paper in `papers.jsonl` has no PDF with its SHA-256, so the quote checks can never be skipped silently. It checks:

- every evidence ID has exactly one quote, and every quote one evidence ID;
- every quote is found, after normalisation, in the text PyMuPDF extracts from the page it names;
- no committed `question` or `answer` shares a run of 12 or more words with any quote, so they stay paraphrases.

It prints the mix by split, type and focus, the number of critical summary questions per split, the number of questions still `draft`, and "quotes checked: N/M" (or "quotes checked: not run" without the local file). It exits non-zero on any failure.

### Drafting process

1. The owner picks 20–30 papers and puts the PDFs in the folder `PAPYR_LIBRARY_DIR` names.
2. Claude reads them in Claude Code sessions and drafts questions in batches of about 10, each with an answer, evidence and quotes, written straight into the three files with `status: draft` and `split: unassigned`. Unanswerable questions are ones a researcher in the field would plausibly ask, whose answer Claude checked is in none of the papers.
3. `make gold-check` passes for each batch before the owner sees it.
4. The owner checks every question, edits it or drops it, and sets `status: checked`.
5. Splits are assigned once all 100 are checked, stratified by type, focus and critical tag, and spread so that every paper with two or more questions has at least one in each split. The gold set is done when all 100 are checked and assigned, and the mix and splits match the decision table.

### Run format

M3 and M4 save each run in a local directory, never committed (`.gitignore: runs/`), because passages are paper text:

```
runs/<run-id>/manifest.json
runs/<run-id>/answers.jsonl
runs/<run-id>/grades/<grader>.jsonl   # one file per grader, added by grading
```

`manifest.json` holds the run ID, the split, the time, the git commit, the API mode (`batch` or `standard`), the configuration (models, prompt versions, retrieval settings) and a fingerprint of that configuration. The API mode is not part of the fingerprint.

One line of `answers.jsonl` per question:

```json
{"id": "q001",
 "retrieved": [{"rank": 1, "paper": "<sha256>", "page_start": 4, "page_end": 4, "text": "..."}],
 "answer": "..." , "abstained": false,
 "citations": [{"index": 0, "paper": "<sha256>", "page": 4, "passage": "...", "claim": "..."}],
 "cost_usd": 0.0027, "billed_usd": 0.00135, "latency_s": 3.4}
```

- `cost_usd` is what the call would cost at **standard** prices: what answering the question costs in real use. `billed_usd` is what was actually billed (half of it on the Batch API).
- `latency_s` is the time from sending the request to the full reply. In a batch run it measures batch turnaround, not answering, so the harness ignores it there.

A retrieval-only run (M3) leaves `answer` null, `citations` empty and the costs 0.

One line of `grades/<grader>.jsonl` per answered question, where `<grader>` is `owner` or a model ID:

```json
{"id": "q001", "correctness": "correct", "citations": [{"index": 0, "supports": true}]}
```

`correctness` is `correct`, `partial` or `incorrect`. Keeping one file per grader lets calibration compare the owner's grades with the judge's on the same answers.

### Metrics

Computed per split, and per type within it. `multihop` is reported in its own row but excluded from the overall rows until the multi-hop spec gives it bars.

The type rows and the overall row count `fact` questions only, so the correctness, recall and abstention bars keep their meaning. Summary questions get rows of their own: `summary single`, `summary multi`, `summary multihop`, `summary` (single and multi together; multi-hop stays out, as in the factual rows) and `summary critical` (the critical single and multi questions). They have no bars in v1 (open question A1). Citation precision, cost per answer and p95 latency are computed over every answer in the run, summaries included, so their bars cover summary answers too: citation precision gets its own `all answers` row, and the type rows still show it per row.

- **Retrieval recall@k** (answerable questions): the share of evidence items, pooled across questions, covered by the top-k retrieved passages. An item is covered when one passage from the same paper contains a run of consecutive words matching at least 80% of the quote's words, rounded up (longest common run of words, after normalisation; a 3-word quote needs all 3). Reported for k = 5, 10 and 20.
- **Citation precision** (answered questions with citations): the share of graded citations with `supports: true`.
- **Answer correctness** (answerable questions): correct 1, partial 0.5, incorrect 0, abstained 0, averaged.
- **Abstention:** on unanswerable questions, the share abstained (higher is better); on answerable ones, the share abstained (false abstention, lower is better).
- **Cost per answer:** the mean of `cost_usd` (standard prices), plus the run's total `billed_usd`.
- **Latency:** the 95th percentile of `latency_s`, by the nearest-rank method, from **standard-mode runs only**. A batch run reports it as "not measured". M4 measures latency with one standard-mode run of `dev` per generation model it considers (about $1.62 for Sonnet 5.5 over 60 `dev` questions, from PROJECT.MD's $0.027 per answer).

Every metric is reported with its count (for example "17/20"), because a row of 20 questions moves a share by 5 points per question.

### Harness: `make eval-report RUN=<dir> [GRADER=<grader>]`

It reads the run's files and the committed gold set, computes the metrics, prints a table and writes `runs/<run-id>/report.json`. It needs no PDFs and no quotes, except for retrieval recall, which needs `evidence.local.jsonl`; without it, recall is reported as "not computed".

It uses the grades of `GRADER`; with one grades file, that one; with several and no `GRADER`, it refuses and lists them.

It refuses:

- a run whose question IDs aren't exactly the questions of its manifest's split: none missing, none extra, none from the other split, so held-out questions can't be tuned on under a `dev` label and a held-out report can't come from a subset;
- a held-out run whose configuration fingerprint is already in `evals/gold/heldout_log.jsonl`;
- a grades file whose IDs aren't exactly the run's answered, non-abstained questions, or whose citation indexes don't match that answer's citations: a judge batch with failed or expired items must be completed, not reported.

After a held-out report it appends the fingerprint, the run ID and the date there, so each measured change sees the held-out split once (CLAUDE.md, "measure the held-out split once"). The guard sits in the harness because the harness is the one place every run passes through; M4's run command checks the same log before sending a held-out batch, so a refused run is never paid for.

### Judge

Claude Sonnet 5.5, through the Batch API, decided here and built in M4. It grades each answered question's correctness against the gold answer, and each citation's support for its claim, and writes `grades/<model-id>.jsonl`.

It is accepted only after calibration: the owner grades about 20 `dev` answers by hand, the judge grades the same ones, and the judge is used only if it agrees with the owner on at least 85% of correctness grades and 85% of citation grades (proposed; open question 8). Calibration repeats when the judge's prompt or model changes. The judge prompt follows CLAUDE.md's Prompts procedure in M4.

Estimated cost, from PROJECT.MD's figures: grading a 60-question `dev` run with Sonnet 5.5 on the Batch API costs about $0.81, and a 40-question held-out run about $0.54 ($0.027 per grade at standard price, halved).

Summary answers, critical ones included, are graded against the gold answer's main points: `correct` covers them all with no wrong claim, `partial` covers some or adds a minor error, `incorrect` misses most or contradicts the paper (open question A3).

### Measured-prompt check

Each measured prompt gets `evals/<name>/measured_prompt.json`:

```json
{"prompt_files": {"src/papyr/answering/prompts/answer_v1.md": "<sha256>"}, "run": "<run-id>"}
```

A test finds every `evals/*/measured_prompt.json` under the repository root, hashes every file each lists, and fails, naming the file, if one no longer matches or no longer exists. Re-measuring updates the hash and the run ID. The discovery takes the root as an argument, so its tests run it on a fixture tree; M1 has no prompts yet, so on the real repository it finds none.

CLAUDE.md names "a measured prompt, anchor or starter tag". Papyr has no anchors or starter tags, so the check covers prompt files, and any later measured input file can be listed the same way (open question 9).

### Mutants

M12–M19 guard Invariant 5 or CLAUDE.md's held-out rule; M20 guards the separation of summary questions from the factual rows the bars apply to, M21 the types a summary question may have, and M22 the `summary critical` row's filter. Each gets a mutant in `scripts/mutate.py`, numbered after spec 001's M1–M11:

| Mutant | Fault | Killed by |
|---|---|---|
| M12 | The "no `quote` field in committed files" check is skipped | AC1 |
| M13 | The overlap limit becomes 13 words instead of 12 | AC2 |
| M14 | The held-out log is never read | AC5 |
| M15 | The exact-split check accepts a subset of the split | AC5 |
| M16 | The prompt-hash comparison always passes | AC6 |
| M17 | A listed prompt file that is missing is skipped | AC6 |
| M18 | The line-end hyphen join is removed from normalisation | AC2 |
| M19 | Only evidence items are searched for a `quote` field, not the line itself (added during implementation) | `test_a_quote_anywhere_in_a_committed_file_fails` |
| M20 | The type and overall rows count summary questions too | AC4 (focus) |
| M21 | A `summary` question of type `unanswerable` is accepted | AC1 |
| M22 | The `summary critical` row counts every summary question, critical or not | AC4 (focus) |

### Code

`src/papyr/evaluation/`: the gold-set model and validator, the run and grade readers, the metrics and the report. PyMuPDF is added as a dependency for the page-text check (PROJECT.MD already names it as the fallback parser).

## Acceptance criteria

**AC1 — The committed gold set validates.** With no local quotes or PDFs present, `make gold-check` exits 0 on a gold set that follows the format, and exits non-zero naming the line for each of: a duplicate question ID; a line missing `split`; an unknown `type`; an extra field; an evidence `paper` not in `papers.jsonl`; a `single` question with evidence from two papers; a `multi` question whose two evidence items come from the same paper; a `multihop` question with one evidence item; an `unanswerable` question with evidence; a `quote` field in `questions.jsonl`; a line missing `focus`; an unknown `focus`; a `summary` question of type `unanswerable`; a `summary` question without `critical`; a `summary` question with `critical: "yes"`; a `fact` question with `critical`. A `multihop` question with two evidence items from the same paper passes, and so do a `single`, a `multi` and a `multihop` question with focus `summary`, critical or not.

**AC2 — Quotes are checked against the PDFs.** With a test PDF generated at test time (never committed), whose page 2 holds the sentence "Electroluminescence imaging reveals micro-cracks in monocrystalline cells, which reduce the power output of affected photovoltaic modules over time." (18 words), set with line breaks after "Electro-" and after "micro-":
- a quote of "Electroluminescence imaging reveals micro-cracks" on page 2 passes, though the PDF splits both words across lines;
- the same quote written "electroluminescence imaging reveals microcracks" passes;
- the same quote on page 1 fails, naming the evidence ID and page;
- an evidence ID with no quote, and a quote with no evidence ID, each fail;
- with the quotes present and `PAPYR_LIBRARY_DIR` pointing at a folder without the PDF, it fails naming the paper, and doesn't print "quotes checked" as complete;
- with the whole sentence as a quote, an answer containing its first 12 words fails; an answer sharing only its first 11 passes; a question containing its first 12 words fails.

**AC3 — Retrieval recall.** For a question with two evidence items, where the top 5 passages contain the first quote in full, and the second quote's best passage matches 7 of its 10 words only at rank 12: recall@5 = 0.5, recall@10 = 0.5, recall@20 = 0.5 (7 < 8, the rounded-up 80%). Matching 8 of 10 at rank 12 makes recall@20 = 1.0 and recall@10 = 0.5; the same match at rank 10 makes recall@10 = 1.0. A passage from a different paper with the quote in full doesn't count, and neither do two passages holding half the quote each. Pooled over two questions with 2 and 1 evidence items, where only the single item is covered: recall = 1/3, not the per-question mean 0.5.

**AC4 — Answer metrics.** Three separate fixture runs:
- *Grades:* 4 answerable non-multihop questions graded correct, partial, incorrect, and one abstained; 2 unanswerable questions of which 1 abstained; 1 multihop question graded correct; citations graded true, true, false. Overall correctness = 1.5/4 = 0.375 (the multihop question is not in it), the multihop row shows 1/1, false abstention = 1/4, abstention on unanswerable = 1/2, citation precision = 2/3.
- *Latency:* a standard-mode run with latencies 1 to 20 seconds: p95 = 19 s. The same latencies in a batch-mode run: latency "not measured".
- *Cost:* a batch-mode run with `cost_usd` 0.01, 0.02, 0.03 and `billed_usd` 0.005, 0.01, 0.015: cost per answer $0.02, total billed $0.03.
- *Focus:* 2 `fact` single questions graded correct and incorrect; 2 `summary` single questions graded correct, one critical and one not; 1 critical `summary` multi question graded partial; 1 critical `summary` multihop question graded incorrect. `cost_usd` is 0.01 on each fact answer and 0.03 on each summary answer, so cost per answer is 0.14/6 ≈ $0.023 (fact answers only would give $0.01). Citations: the fact questions have one each, graded true and false; the summary single questions one each, both true. The `single` row and the overall row show correctness 1/2 = 0.5, the `multi` and `multihop` rows show "none", and the overall row's citation precision is 1/2 while the `all answers` row shows 3/4. `summary single` shows 2/2 = 1.0, `summary multi` 0.5/1, `summary multihop` 0/1, `summary` 2.5/3 and `summary critical` 1.5/2 = 0.75. A second run holds 1 fact single question whose evidence item is covered at rank 1 and which is answered, and 1 summary single question whose evidence item no passage covers and which abstains: recall@10 in the `single` row is 1/1 and false abstention in the overall row 0/1, while `summary single` shows recall@10 0/1 and false abstention 1/1 (a summary leaking into the factual rows would give 1/2 for each). (Summaries leaking into the overall row would give 3.5/5, or 3.5/6 with the multihop one; the multihop question leaking into `summary` would give 2.5/4; a `summary critical` row counting every summary would give 2.5/3, and one counting the critical multihop question 1.5/3; citation precision over fact answers only, in the `all answers` row, would give 1/2.)

**AC5 — The harness guards its inputs.** It refuses each of: a run with a question ID not in the gold set; a `dev` run containing a held-out question; a held-out run missing one held-out question; a second held-out report with the same configuration fingerprint (also in batch mode, if the first was standard). It accepts a held-out report with a new fingerprint and appends it to the log. With grades from `owner` and from a model ID, it refuses without `GRADER` and uses the named one with it. It refuses a grades file missing one answered question, and one whose citation indexes don't match the answer's. Without `evidence.local.jsonl`, it reports recall as "not computed" and still reports every other metric.

**AC6 — Measured prompts.** On a fixture tree with one `measured_prompt.json` whose hash matches its prompt file, the check passes. After one character of the prompt changes, it fails and names the file. After the prompt file is deleted, it fails and names the file.

**AC7 — The gold set is written and checked.** `make gold-check`, run on the owner's machine with the PDFs and the local quotes, exits 0 and prints "quotes checked: N/N" for all N evidence items, and 100 questions, all `checked`: focus `fact` 20 single, 15 multi, 7 multihop and 8 unanswerable; focus `summary` 32 single, 12 multi and 6 multihop, at least 25 of them critical; 60 `dev` and 40 `heldout`, of which `fact` 30 `dev` / 20 `heldout` and `summary` 30 / 20. Within each focus, every type in that focus's mix is present in both splits, and critical summary questions are present in both; gold-check prints their count per split, which AC7 doesn't constrain beyond the total of at least 25.

### What isn't tested, and why

- AC7 is checked on the owner's machine: CI has neither the PDFs nor the quotes.
- The drafting itself: its output is checked by the validator and by the owner.

## Open questions

**Resolved:** the owner answered all nine as recommended on 2026-12-11, so the design and the acceptance criteria stand as written, except where the 2026-12-11 amendment changes them; the amendment's own open questions are A1–A4 below. The questions are kept below as the record of what was decided and why.

1. **The bars,** per split, with the counts they mean (dev has 12 single, 9 multi, 5 unanswerable `fact` questions; held-out 8, 6 and 3; the amendment leaves these counts unchanged, because the per-type bars apply to `fact` rows only; citation precision, cost and latency cover every answer). Proposed, to be revised once in M3/M4 if the first measurements show them clearly wrong, and only with the owner's approval:

   | Metric | Bar | dev means | held-out means |
   |---|---|---|---|
   | Retrieval recall@10, single (M3's bar) | ≥ 0.85 | ≥ 11/12 items* | ≥ 7/8 items* |
   | Retrieval recall@10, multi (M3's bar) | ≥ 0.75 | ≥ 14/18 items* | ≥ 9/12 items* |
   | Citation precision | ≥ 0.90 | over all graded citations | over all graded citations |
   | Answer correctness, single | ≥ 0.75 | ≥ 9/12 points | ≥ 6/8 points |
   | Answer correctness, multi | ≥ 0.60 | ≥ 5.5/9 points | ≥ 4/6 points |
   | Abstention on unanswerable | ≥ 0.60 | ≥ 3/5 | ≥ 2/3 |
   | False abstention (single and multi) | ≤ 0.10 | ≤ 2/21 | ≤ 1/14 |
   | Cost per answer, standard prices | ≤ $0.03 | | |
   | p95 latency, standard-mode run | ≤ 20 s | | |

   \* Assuming one evidence item per single question and two per multi question; the bar is the share, and the counts follow the real number of items.

   The abstention bar is 0.60, not the 0.75 first drafted: with 3 unanswerable questions held out, 0.75 would demand 3/3.
2. **The evidence-match rule:** a passage covers a quote when it contains a run matching ≥ 80% of the quote's words, rounded up. Recommended: as written. Alternatives: an exact substring (stricter, penalises chunk boundaries) or a lower threshold.
3. **Recall's k and pooling:** reported at 5, 10 and 20, with the bar at 10, pooled over evidence items (so a multi-paper question with 3 items weighs 3 times a single-paper one). Recommended: as written. The alternative is the mean of per-question recall.
4. **The held-out log.** Recommended: committed `evals/gold/heldout_log.jsonl`, enforced by the harness, as designed. Consequence: a held-out run can't be reported again after a harness or judge bug fix; the fix gets a new fingerprint only if it changes the configuration. Alternative: allow a re-report of the same run ID (same answers, new grades), never a new run with the same fingerprint.
5. **PyMuPDF's licence.** PyMuPDF is AGPL-3.0 (or commercial). PROJECT.MD already plans it as the fallback parser. For a public repository with no licence yet, using it is fine for personal use, but it constrains how Papyr could be licensed or distributed later. Recommended: use it, and record the constraint in PROJECT.MD. The alternative for M1 alone is `pypdf` (BSD), with weaker text extraction.
6. **Where the PDFs live for M1:** recommended `PAPYR_LIBRARY_DIR` in `.env`, pointing at a folder outside the repository. M2 may change how the library is configured.
7. **Correctness scale:** recommended three levels (correct 1, partial 0.5, incorrect 0, and an abstention on an answerable question scores 0). The alternative is binary, which is easier for the judge to match but loses partial credit.
8. **Calibration:** recommended 85% agreement on correctness and on citations, over about 20 `dev` answers. If the judge falls short: one round of changes to the judge prompt on `dev` (within the `dev` budget), then, if it still falls short, the owner grades every held-out run by hand and `dev` runs on a 10-question sample.
9. **Smaller design choices I made, for your review:**
   - papers identified by the PDF's SHA-256 (alongside DOI and title); pages counted as the PDF's physical pages;
   - the normalisation rules, including removing all punctuation;
   - `question` and `answer` must not share 12 or more consecutive words with a quote;
   - `multihop` needs two evidence items, from one paper or several;
   - splits spread so that every paper with two or more questions has one in each split;
   - latency p95 by the nearest-rank method, from standard-mode runs only, and cost at standard prices;
   - `multihop` reported but left out of overall rows;
   - the `measured_prompt.json` format, and the check covering prompt files only, since Papyr has no anchors or starter tags.

   Recommended: as written.

## Open questions of the 2026-12-11 amendment

**Resolved:** the owner answered A1–A4 as recommended on 2026-12-11. They are kept below as the record.

A1. **Bars for summary questions.** Recommended: none in v1. If bars are set, the rule that keeps multi-hop summaries out of the `summary` row is restated with them. Their rows are reported from the first M4 run, and bars are proposed to the owner once `dev` results show what is achievable, before any held-out run. The alternative is to set them now, for example correctness ≥ 0.60.

A2. **How summary questions are drafted.** Recommended, as drafting guidance that the validator doesn't enforce: a `single` summary has 2–4 evidence items from different parts of its paper (contributions, method, discussion or conclusion); a `multi` summary has at least one item per paper; a `multihop` summary has at least one item for the clue that identifies the paper and at least one for the summary; answers run 2–5 sentences and name the points a correct answer must cover. A critical question's evidence includes the passage that shows the weakness (a limitation the authors state, a table row, another paper's result). The 12-word overlap rule applies to them unchanged.

A3. **Grading summaries.** Recommended: the three-level scale above, against the gold answer's main points, the same for the owner and the judge. Calibration (open question 8) then includes summary answers. The alternative is a points checklist per question, which grades more finely but costs more to write and to judge.

A4. **Design choices I made around the owner's decisions, for review.** Recommended: as written.
   - A `summary` question may be `single`, `multi` or `multihop`, never `unanswerable` (M21).
   - What makes a question critical, and that a critical answer rests only on evidence in the library.
   - `critical` is a boolean required on `summary` questions and refused on `fact` ones.
   - The type and overall rows count `fact` questions only (M20); the summary rows are named as in Metrics, with multi-hop kept out of the `summary` row and of `summary critical` (M22).
   - Cost per answer and p95 latency stay computed over all answers, so their bars cover summaries.
   - What a `multi` summary (a comparison across papers) and a `multihop` summary (a clue that identifies the paper, then a summary) are.
   - Summary multi-hop questions are reported without a bar, like factual ones, and stay out of the `summary` and `summary critical` rows (tied to A1).
   - Citation precision, like cost and latency, is computed over every answer, in an `all answers` row.
   - Splits are stratified by type, focus and critical tag.
   - `make gold-check` prints the number of critical summary questions per split.
   - M4 checks PROJECT.MD's per-answer token estimate against its first `dev` run, since summary answers may need more.
   - The 50 questions already drafted get `"focus": "fact"`, added by Claude on the gold-set branch in the same change as the amended validator.
   - The split's stratified counts: `summary` single 19 `dev` / 13 held-out, multi 7 / 5, multihop 4 / 2; `fact` stays 30 / 20.
   - The amended acceptance criteria AC1, AC4 and AC7.

## Added during implementation

Choices made while building M1, for the owner's review:

1. **The line-end join keeps whitespace before the dash.** The spec says the join deletes the dash, the break "and any whitespace around it", meaning around the break. So "output –⏎which" (a spaced dash used as punctuation) still normalises to "output which", which settles the marginal review finding about spaced dashes without changing the rule.
2. **The fingerprint** is the first 16 hex digits of the SHA-256 of the configuration as canonical JSON (sorted keys, no spaces), from `papyr.evaluation.runs.fingerprint`. The harness recomputes it and refuses a manifest whose fingerprint doesn't match its configuration, so the held-out log can't be bypassed by editing the fingerprint.
3. **Runs without grades:** correctness and citation precision show "not graded", and the other metrics are still reported. A retrieval-only run (no answer and no abstention anywhere) shows recall only. This was a "consider" from the review.
4. **More refusals:** a question twice in `answers.jsonl` (a review "consider"); a grade for a question with no answer, such as an abstained one; a gold set with problems (run `make gold-check` first).
5. **Recall shows "not computed"** also when any evidence item has no quote, not only when the local file is missing.
6. **`gold-check --committed`** checks only the committed files. The test that runs on the real gold set uses it, so CI and a machine with the PDFs run the same test. `make eval-report` takes `GRADER=`, passed on as `--grader`.
7. **The held-out log** records the fingerprint, the run ID and the report's date (UTC, from the injected clock).
8. **PyMuPDF stays in one adapter module** (`papyr.evaluation.pdf`). Some of its functions are untyped, so a mypy override allows untyped calls in that module and in the test helper that writes PDFs, and nowhere else.
9. **Rows hold only the metrics that apply** (no recall for unanswerable questions), and a metric with no questions behind it shows "none".
10. **The committed gold set starts empty:** `evals/gold/papers.jsonl` and `questions.jsonl` exist with no lines until drafting.
11. **Four tests beyond the acceptance criteria,** added because one-off fault injection found faults that no test caught: a 3-word quote needs all 3 words (recall rounding down); a quote cut mid-word fails (matching inside words); a `dev` run isn't written to the held-out log; a grade for an abstained question is refused.
12. **The manifest's field names,** which M3 and M4 must write exactly (any other key is refused):

    ```json
    {"run_id": "r1", "split": "dev", "created": "2026-12-11T09:00:00+00:00",
     "commit": "<40 hex>", "api_mode": "batch", "config": {"model": "claude-haiku-5-5"},
     "fingerprint": "<16 hex, from papyr.evaluation.runs.fingerprint(config)>"}
    ```
13. **A held-out report must be complete.** The harness refuses a held-out report whose recall is "not computed" (no local quotes) or whose answers are "not graded", and doesn't log it. Otherwise reporting before grading would use up the configuration's one held-out report, and the graded numbers could never be produced. Found by the review of 47e8e28; the alternative was to log only complete reports while still printing incomplete ones.
14. **Mutant M19:** the "no quote in committed files" check searches the line itself as well as its evidence items. A fault that searched only the evidence survived the AC1 tests, so a test and a kept mutant cover the top-level case on question and paper lines.
15. **Drafting choices for the gold set:** paper IDs `p01`–`p24` follow the alphabetical order of the PDF file names. `year` is the year the PDF itself prints, never the file name: the year of its journal or volume citation ("Solar Energy 318 (2026)"), else its copyright or publication year, else null (two papers). So a paper published online in one year and in a volume dated the next gets the volume's year. `doi` is null where the PDF doesn't print its own DOI; none was looked up elsewhere. Some `single` questions have two evidence items from the same page. Unanswerable questions were checked by searching every paper's text for their key terms (for example "bifacial", "perovskite", "CdTe").
16. **The mix lines show focus.** `make gold-check` prints two lines per split: `dev fact: single N, multi N, multihop N, unanswerable N` and `dev summary: single N, multi N, multihop N, critical N`, where `critical` counts that split's critical summary questions.
17. **Empty factual rows.** With no `fact` question of a type, its row holds only `citation_precision: none`, as item 9 gives for a metric with no questions behind it. The `all answers` row holds only citation precision, and only when the run has answers.
18. **How the `critical` rules read.** A `fact` question with `critical` is refused as "unknown field 'critical'", and a `summary` question without it as "missing field 'critical'", the validator's usual messages. A `summary` question of type `unanswerable` is refused as "a summary question can't be unanswerable".
