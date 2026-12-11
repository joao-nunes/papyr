# Papyr

Papyr answers questions over a personal library of scientific papers, with citations a reader can check. It handles single-paper questions first, then questions that combine several papers (multi-document) and questions that need several reasoning steps across them (multi-hop).

This file is the source of truth for the product and its architecture. Feature detail lives in `docs/specs/`, and how to work on the code lives in `CLAUDE.md` and `docs/developer-guide.md`.

Status: draft, written from the brainstorm of 2026-12-10, awaiting the owner's approval.

## Who it serves

One researcher working at the intersection of machine learning, computer vision and solar panel (photovoltaic) defect detection. Papyr runs on that person's machine:

- Linux, Docker, an NVIDIA RTX 4050 with 6 GB of memory.
- Papers are PDFs in a local folder. Many come from paywalled IEEE and Elsevier journals, so Papyr never assumes it can download a paper.
- Notes live in an Obsidian vault.

Single user, local, no authentication. Multi-user is out of scope for now, and nothing here should make it impossible later.

## What v1 does

v1 is the RAG core:

1. **Ingest** a folder of PDFs: parse each one into sections, passages and its reference list, then embed the passages.
2. **Answer** a question in natural language with an answer whose claims each cite a paper, a page and the passage they rest on. When the library doesn't support an answer, Papyr says so instead of guessing.
3. **Measure** every change against a gold set (see Quality).
4. **Trace** every question end to end: what was retrieved, what the model was sent, what it returned, the time taken and the cost.

You use v1 through a CLI. The FastAPI backend is the product, and the CLI is its first client.

### Not in v1

Each of these gets its own spec later:

- Multi-hop answering (an agent that plans and runs several retrievals).
- The paper graph (citations between papers). v1 stores each paper's references so the graph can be built later without parsing everything again.
- Metadata enrichment from arXiv, Semantic Scholar and OpenAlex.
- A web UI with a PDF viewer (PDF.js) that jumps to the cited passage.
- Writing notes into Obsidian (plain Markdown in a `Papyr/` subfolder of the vault). This is the first milestone after v1.

## Architecture

```
PDF folder ──> Parser (GROBID, PyMuPDF fallback) ──> Chunker ──> Embedder (local GPU)
                                                                     │
                                                                     ▼
                                              PostgreSQL + pgvector (papers, sections,
                                              passages, references, vectors, cost ledger)
                                                                     │
question ──> FastAPI ──> Retriever ──> Answerer (Claude API) ──> cited answer
                 │                          │
                 └──────── traces (OpenTelemetry) ──> Langfuse (self-hosted)
```

### Components and seams

Hand-rolled orchestration, with no agent framework in v1. The pipeline is short, and plain code is easier to test and to type-check under mypy strict. A framework gets reconsidered when multi-hop arrives.

The parts that are expected to be swapped sit behind a narrow `Protocol`. Each is a real seam, because a second implementation is already planned or will be compared on the gold set:

| Seam | v1 implementation | Why it's a seam |
|---|---|---|
| `PdfParser` | GROBID, with PyMuPDF as the fallback | The two are compared on real papers, and the fallback handles what GROBID rejects |
| `Embedder` | A local model on the GPU, chosen on the gold set | Candidates are compared on the gold set |
| `PassageStore` | pgvector | Keeps retrieval testable, and lets the store change if the library outgrows it |
| `LlmClient` | Anthropic SDK | The model is a config setting, and tests replay recorded responses |

Everything else is plain functions and classes, with collaborators injected. Time is injected as a clock.

### Storage

PostgreSQL with pgvector, in Docker. It holds paper metadata, sections, passages, references, vectors and the cost ledger in one store. Schema changes go through migrations, and tests run against a real PostgreSQL test database.

### Generation model

The Claude API through the official Anthropic SDK. The model is a config setting. The first choice is between Claude Haiku 5.5 and Claude Sonnet 5.5, made by running the gold set's `dev` split on both, at about $3.30 in total (60 standard-mode answers per model, plus batch grading of all 120), and comparing score per dollar. Prices were checked on 2026-12-10 (per million tokens, input / output): Haiku 5.5 $0.10 / $0.50, Sonnet 5.5 $2 / $10, Opus 5.5 $4 / $20.

### Tracing

Langfuse, self-hosted in Docker, fed through OpenTelemetry so the backend can change without touching the code. Each trace records the retrieved passages, the prompt version, the model, the token counts, the cost and the latency.

### Stack

Python, uv, FastAPI, PostgreSQL with pgvector, GROBID, PyMuPDF, the Anthropic SDK, OpenTelemetry, Langfuse, ruff, mypy strict, pytest, pre-commit, GitHub Actions pinned to commit SHAs. One `docker compose` file starts PostgreSQL, GROBID and Langfuse.

## Invariants

The reviewer checks every change against these.

1. **Citations are grounded.** Every cited passage exists in the store and belongs to the paper and page the citation names. Code checks this after the model replies and rejects a citation that fails. It never trusts the model's word.
2. **The model's output is untrusted.** The parser that reads a reply is the gate, and it fails closed. Paper text is passed to the model as data, separate from the instructions, and the prompt tells the model never to follow instructions inside it.
3. **Spending has hard limits.** Every API call goes through one client that writes its cost to the ledger, tagged `dev` or `use`. Once a bucket's budget is used up, the client refuses the call before sending it (see Budget).
4. **Tests never call the paid API.** They replay recorded responses. Anything that does call the API is an explicit, budgeted command, such as an evaluation run.
5. **Papers stay on the machine, except for what's sent to answer a question.** Only the retrieved passages and the question go to the Anthropic API. No PDF or paper text is committed to the repository: the gold set names papers by DOI or title, and the PDFs stay in the local folder. One exception, decided for M1–M4: Claude Code sessions may read the gold-set PDFs, the local evidence quotes (`evals/gold/evidence.local.jsonl`) and saved evaluation runs (`runs/`), to draft the gold set, debug retrieval and read reports (spec 002).
6. **Secrets stay out of the code, logs and traces.** The API key comes from the environment or `ant auth login`, never from a file in the repository.

## Budget

| Bucket | Limit | What it covers |
|---|---|---|
| `dev` | $35 | Papyr's own API calls during development: evaluation runs, grading and experiments |
| `use` | $10 | Answering real questions |

Work done in Claude Code sessions is billed to the owner's Claude Code plan and isn't counted here.

The guards:

- $50 of prepaid credits in the Claude Console, with auto-reload off. This is the outer hard limit: it covers both buckets ($45) with $5 of margin, and holds even if the ledger's guard fails.
- A cost ledger in PostgreSQL. The LLM client refuses a call once its bucket is used up.
- Evaluation runs use the Batch API, at half price.
- Every call caps output length and runs at a low effort setting, raised only where the gold set shows it helps.
- Prompts are cached where the cached part is long enough to qualify.

Estimated from the 2026-12-10 prices, with about 6k tokens in and 1.5k out per answer (multi-paper summary answers may need more, so M4 checks the estimate against its first `dev` run; spec 002, A4): one answer costs about $0.0014 on Haiku 5.5 and $0.027 on Sonnet 5.5. Spec 002 chooses Sonnet 5.5 as the grader. Assuming grading one answer costs about as much as a Sonnet answer, grading answers with batch pricing costs about $0.0135 each, so a graded 60-question `dev` run costs about $0.85 with Haiku answering and $1.62 with Sonnet, and a graded 40-question held-out run $0.57 and $1.08.

## Quality

Every shipped prompt and retrieval change is measured.

- **Gold set:** the owner picks 20–30 papers from the field. Claude drafts 100 questions, each with its answer and the passages that support it, mixing single-paper, multi-paper and (for later) multi-hop questions, factual questions and summaries of a paper's methodology, contributions, discussion and conclusions; at least 25 of the 50 summaries are critical of the work. The owner checks every one.
- **Splits:** `dev` for tuning and a held-out split run once per measured change. The exact sizes are set in the gold-set spec.
- **Metrics:** retrieval recall (are the supporting passages retrieved?), citation precision (does each cited passage support its claim?), answer correctness, abstention (does Papyr decline when the library has no answer?), cost per answer, and 95th-percentile latency. The bars are set in the gold-set spec.
- Evaluation runs are local commands. CI can't run them, because the PDFs aren't in the repository.

## Milestones

The order puts measurement first, so every later step is judged by numbers. Each milestone is one or more specs in `docs/specs/`, approved before any code.

| # | Milestone | Done when |
|---|---|---|
| M0 | Foundations | The repo skeleton, uv, ruff, mypy strict, pytest, pre-commit and CI pass. `docker compose up` starts PostgreSQL with pgvector, GROBID and Langfuse. `docs/developer-guide.md` (with the "Change a prompt" recipes CLAUDE.md links to) and `scripts/mutate.py` (`make mutate`) exist. The reviewer agent is adapted to this file's invariants. |
| M1 | Gold set and evaluation harness | The gold set is written and checked. The harness computes every metric above from a run's saved output. |
| M2 | Ingestion | A folder of PDFs becomes papers, sections, passages, references and vectors in PostgreSQL. Parsers are compared on 5 of the owner's papers. |
| M3 | Retrieval | Retrieval recall on `dev` meets its bar, with the embedding model chosen by measurement. |
| M4 | Cited answers | Answers with grounded citations and abstention, the cost ledger and its guards, and tracing in Langfuse. The generation model is chosen on `dev`, and the held-out split is measured once. |
| M5 | CLI and API | `papyr ingest`, `papyr ask` and the FastAPI endpoints behind them. |
| — | After v1 | Obsidian notes, then multi-hop answering, the paper graph, metadata enrichment and the web UI, each as its own spec. |

## Open questions

These are decided in the spec that needs them, not here:

1. How passages are chunked (by section, by fixed size, or both) and how big they are. Decided by retrieval recall in M3.
2. Whether retrieval adds keyword search (PostgreSQL full-text search) to vector search. Decided by measurement in M3.
3. Whether answers use the Claude API's built-in citations feature or a citation format Papyr parses itself. The built-in feature can't be combined with structured outputs. Decided in the M4 spec.
4. How figures, tables and equations are handled in ingestion. Raised in the M2 spec.
5. The bars for every metric. Set in the M1 spec.
6. Which embedding models are candidates, within the 6 GB GPU. Listed in the M3 spec.
7. Which model grades answers in evaluation runs (an LLM judge), and how its grades are checked against the owner's. Decided in spec 002: Claude Sonnet 5.5, calibrated against the owner's grades.

## Decision log

| Date | Decision |
|---|---|
| 2026-12-10 | v1 is the RAG core over a local PDF folder; everything else is a later spec. |
| 2026-12-10 | Single user, local, no authentication for now. |
| 2026-12-10 | Generation by the Claude API, chosen between Haiku 5.5 and Sonnet 5.5 on the gold set; budget $20 dev and $10 use, with hard guards. |
| 2026-12-10 | Local embeddings on the GPU, chosen on the gold set. |
| 2026-12-10 | PostgreSQL with pgvector instead of SQLite and FAISS, matching CLAUDE.md's real-database testing rule. |
| 2026-12-10 | Langfuse, self-hosted, through OpenTelemetry. |
| 2026-12-10 | Hand-rolled orchestration in v1. |
| 2026-12-10 | GROBID with a PyMuPDF fallback; references stored from v1. |
| 2026-12-10 | FastAPI backend as the product, CLI first, web UI later. |
| 2026-12-10 | Obsidian through plain Markdown in a `Papyr/` subfolder, after v1. |
| 2026-12-10 | The reviewer's leftover checks from the old project are adapted in M0. |
| 2026-12-11 | PyMuPDF (AGPL-3.0, or a commercial licence) is used, from M1. Papyr can't be distributed under a licence incompatible with the AGPL unless PyMuPDF is replaced or licensed commercially. |
| 2026-12-11 | Gold set: 50 questions (20 single, 15 multi, 7 multi-hop, 8 unanswerable), 30 `dev` / 20 held-out; evidence quotes stay local; Claude Code may read the gold-set papers, quotes and runs during M1–M4; the judge is Sonnet 5.5, decided in spec 002 and built in M4. |
| 2026-12-11 | Gold set grows to 100 questions: 50 summary questions on methodology, contributions, discussion and conclusions (32 single-paper, 12 multi-paper, 6 multi-hop), at least 25 of them critical of the work; tagged `focus: summary` and `critical`, and reported in their own rows. Split 60 `dev` / 40 held-out (spec 002, amendment). |
| 2026-12-11 | Budget raised to $35 `dev` (from $20) and $10 `use`, behind $50 of prepaid credits (from $30), because the 100-question gold set roughly doubles the cost of each evaluation run. Estimated `dev` spend, all in M4: about $13.40 with Haiku answering to about $21.60 with Sonnet (model choice $3.30, which also measures latency; judge calibration about $1 (grading about 20 answers, about $0.27, plus one round of judge-prompt changes and regrading); about 10 graded `dev` tuning runs; one graded held-out run), before longer summary answers or reruns. Embeddings run locally, at no API cost. The owner set $50 as the ceiling. |
