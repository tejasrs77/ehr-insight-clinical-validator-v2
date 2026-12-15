# EHR Insight & Clinical Validator

A clinical-record retrieval and validation application built with React, TypeScript, FastAPI, PostgreSQL (`pgvector`), LangGraph, and Groq (`openai/gpt-oss-120b`). Sign in (or open an isolated interactive synthetic demo workspace), explore 10 synthetic patient charts, upload or ingest synthetic clinical documents across five formats (including OCR), ask free-form clinical questions backed by hybrid RAG and inline citations, and run LangGraph validation with interactive human review.

![Clinical assistant citing synthetic laboratory results with Groq inference](docs/images/clinical-assistant.png)

![Workspace overview](docs/images/workspace-overview.png)

[Synthetic patient charts](docs/images/patients-list.png) · [Interactive validation and human review](docs/images/validation-review.png) · [Tesseract OCR document extraction](docs/images/ocr-ingestion.png) · [Dark mode settings](docs/images/settings-dark.png)

## Live Demo & Access Instructions

- **Public HTTPS Demo:** [https://ehr-insight-clinical-validator-v2.onrender.com/](https://ehr-insight-clinical-validator-v2.onrender.com/) *(Render free-tier instances may take ~60s to wake after 15 minutes of idle time; Neon PostgreSQL scales to zero after 5 minutes and wakes in ~300–500 ms.)*
- **Disclaimer:** This is an **educational synthetic-data demonstration only**, not a production clinical decision support system. All seeded charts and bundled sample documents contain purely synthetic records.

### Recruiter Walkthrough
1. Click **Open interactive demo** on the sign-in screen to provision a **private, session-isolated workspace** (`demo-ws-*`) backed by **Neon PostgreSQL + `pgvector`**. Your edits, uploads, and review decisions never affect other visitors.
2. Open **Patients** to browse **10 synthetic patient charts** (`demo-001` through `demo-010`) covering renal/electrolyte conflicts, medication unit inconsistencies, cardiopulmonary review history, endocrine records, duplicate section checks, hematology panels, FHIR R4 bundles, infectious disease workups, longitudinal timelines, and narrative consult notes — or create a new synthetic chart.
3. Open **Clinical assistant** (or **Ask about chart** on any patient) and ask **free-form clinical questions** (for example, `"What potassium values were recorded and do they conflict?"` on Chart 01, or `"What was the troponin result?"` to observe missing-evidence abstention).
4. Expand inline **Source** citations (`[1]`, `[2]`) to inspect exact character-offset quotes and jump straight to the source document.
5. Open any chart's **Upload** tab to ingest **bundled synthetic sample documents** across 5 formats (`.txt`, `.pdf`, `.docx`, `.png` via Tesseract OCR, and FHIR R4 `.json`) — arbitrary external file uploads are blocked in public demo mode to prevent uploading real clinical data.
6. Click **Run validation** on any document to execute the **LangGraph** validation workflow, inspect extracted structured entries and conflicting/duplicate/missing findings, and submit an **interactive human review** (`Approve`, `Reject`, or `Record correction`) under **Review queue** / **Validation findings**.
7. Inspect **Audit log**, **Evaluation**, **Model performance**, **Settings**, and toggle **Light / Dark mode**.

## Architecture

```mermaid
flowchart LR
    UI[React 19 + TypeScript SPA] --> API[FastAPI + JWT / RBAC / Demo Isolation]
    API --> ING[Document Parser: PyMuPDF, python-docx, Pillow, Tesseract OCR, FHIR R4]
    ING --> PG[(Neon PostgreSQL 18 + pgvector 0.8.7)]
    API --> RET[Hybrid Retrieval: pgvector Cosine + PostgreSQL GIN FTS + RRF + Reranking]
    PG --> RET
    RET --> LLM[Groq API: openai/gpt-oss-120b Structured Output + Citation/Numeric Verification]
    LLM -. fallback on outage/cap .-> EXT[Deterministic Extractive Fallback]
    API --> LG[LangGraph Validation: Intake -> Extract -> Retrieve -> Validate -> Verify -> Correct -> Review]
    LG --> REV[Interactive Human Review Queue & Scoped Audit Log]
```

## Technology Stack

- **Frontend:** React 19, TypeScript 5.8, React Router 7, TanStack Query 5, Vite 6 (same-origin SPA bundle).
- **Backend API:** Python 3.12, FastAPI, Pydantic Settings, SQLAlchemy 2, Alembic, Argon2id, PyJWT (HS256 access tokens + rotating HTTP-only `SameSite=Strict` refresh cookies).
- **Database & Vector Search:** Managed **Neon PostgreSQL** (`PostgreSQL 18.7`, `pgvector 0.8.7`) storing `VECTOR(384)` embeddings and a `GIN (to_tsvector('simple', content))` full-text index.
- **Hosted LLM Inference:** **Groq API** (`groq` Python SDK) running **`openai/gpt-oss-120b`** with strict `json_schema` constrained decoding (`extractive` emergency fallback if rate-limited or verification fails). Local **Ollama** (`smollm2:135m` tested) remains supported for local deployments.
- **Document Intelligence:** PyMuPDF (native PDF + table extraction), `python-docx`, Pillow + Tesseract OCR (`tesseract-ocr-eng`), `fhir.resources` (FHIR R4B validation & Bundle export).
- **Validation Orchestration:** LangGraph stateful workflow with bounded self-correction loop and human-in-the-loop review queue.
- **Deployment:** Single same-origin Docker container (`Dockerfile.public-demo`) on Render (512 MiB memory cap; ~165 MiB observed runtime footprint).

## Hybrid RAG & Grounded Inference

1. **Chunking & Indexing:** Documents are segmented by clinical section headings and word windows with overlap (`chunk_words=160`, `chunk_overlap=30`), storing character offsets, page numbers, OCR confidence, and `384`-dimensional normalized embeddings (`hash-ngrams-v1:384` in the hosted 512 MiB tier; configurable `sentence-transformers` or Ollama embeddings locally).
2. **Hybrid Retrieval & RRF:** Dense `pgvector` cosine distance (`<=>`) and sparse PostgreSQL `to_tsvector` / `to_tsquery` (`ts_rank_cd`) candidate lists are combined via Reciprocal Rank Fusion (`1 / (60 + rank)`), followed by lexical overlap reranking (or optional CrossEncoder locally).
3. **Abstention & Boundary Enforcement:** Advice/prescribing prompts are rejected (`unsupported`), and queries without sufficient lexical overlap against retrieved snippets immediately abstain (`insufficient_evidence`) without calling the external LLM.
4. **Groq Grounding & Verification Gate:** Only retrieved synthetic quote snippets and the question are sent to `openai/gpt-oss-120b` with strict `json_schema` output (`order`, `cited_positions`, `answer`). The backend verifies all citation indices, preserves conflicting quotes, checks that every numeric value in the generated text appears in the cited evidence, and falls back to deterministic extractive quotes if verification fails or rate caps are hit.

## LangGraph Clinical Validation Workflow

`intake -> extraction -> retrieval -> validate -> verify -> (correct if unverified, bounded) -> review / report`

- Extracts dated structured clinical entities (`diagnosis`, `symptom`, `medication`, `allergy`, `laboratory`, `procedure`, `encounter`, `demographic`) and FHIR resources.
- Cross-references other documents in the same chart to detect `conflicting_laboratory` / `conflicting_medication`, `unit_inconsistency`, `duplicate_content` (excluding standalone headings), `low_ocr_confidence`, and `missing_information`.
- Routes flagged runs to `pending_review` where clinicians record `approved`, `rejected`, or `corrected` decisions with notes and request-ID-linked audit events.

## Run Locally

Use Python 3.11 or 3.12 and Node 22 or later. From the repository root in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m scripts.seed_platform
.\.venv\Scripts\python.exe -m scripts.run_evaluation
.\.venv\Scripts\python.exe -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

In a second shell:

```powershell
cd frontend
npm.cmd ci
npm.cmd run dev
```

Open `http://127.0.0.1:5173` and sign in as `demo-admin` with the password you configured during seeding. To enable local generation with Ollama, set `EHR_OLLAMA_MODEL=smollm2:135m`; to enable Groq, set `EHR_GROQ_ENABLED=true`, `EHR_GROQ_MODEL=openai/gpt-oss-120b`, and `GROQ_API_KEY` in a local git-ignored `.env`.

For containerized local PostgreSQL + `pgvector` deployment, run `docker compose up --build -d` (see [Deployment guide](docs/DEPLOYMENT.md)).

## Verification & Evaluation Results

### Restored Release Verification (Current Build)
- **Backend Regression Suite:** 44 passed, 1 skipped (live Postgres run separately) with 86% statement coverage (`pytest --cov=src.platform_v2`), including Groq provider unit/mock/verification/rate-cap tests and isolated public demo workspace tests.
- **PostgreSQL + `pgvector` Integration:** `tests/test_postgres.py` passed (`2/2`) against `pgvector/pgvector:pg17` and verified against live **Neon PostgreSQL 18.7** (`pgvector 0.8.7`, Alembic `0001_platform`, `vector(384)`, GIN FTS index).
- **Frontend & E2E:** ESLint, `tsc --noEmit`, Vite build, 3/3 frontend unit tests, `npm audit --audit-level=high` (0 vulnerabilities), and 2/2 Playwright E2E journeys (desktop workflow + 390px mobile responsive check) passed.
- **512 MiB Staging Container:** `Dockerfile.public-demo` passed `/ready`, seeded 10 charts on Neon, verified live `groq_verified` answers from `openai/gpt-oss-120b` (`1546.93 ms` latency, `411` prompt / `241` completion tokens), verified abstention (`insufficient_evidence`), verified live Tesseract OCR PNG ingestion, and consumed `165.1 MiB / 512 MiB` (`32.25%`).
- **Live Public HTTPS Verification (`https://ehr-insight-clinical-validator-v2.onrender.com/`):** Verified via Chrome across all restored workflows: `Open interactive demo`, 10 synthetic charts (`demo-001`–`demo-010`), chart creation, free-form Groq `openai/gpt-oss-120b` answering (`Inference: Groq verified`) with expanded `Source 1` and `Source 2` citations, missing-evidence abstention, all 5 bundled upload formats (including live Tesseract OCR at 83% confidence and FHIR R4 export), LangGraph validation + interactive `Reject` review persistence across page reload, workspace-scoped audit logs, dark mode, 390px mobile layout, cross-visitor isolation (`404`), and arbitrary upload rejection (`422`).
- **Security Scans:** Gitleaks reported 0 leaks across both the audited git history and working tree; `pip check` reported no broken requirements.

### Synthetic Evaluation Benchmark (`scripts/run_evaluation.py --charts 15`, 60 cases)
- **Retrieval (`hash-ngrams-v1:384` + RRF + lexical rerank):** `1.0` Recall@5, `1.0` MRR, `1.0` NDCG@5, `1.0` Hit Rate@5.
- **Answers & Workflows:** `1.0` status accuracy, `1.0` answer value accuracy, `1.0` abstention accuracy, `1.0` citation correctness, `0.0` unsupported claim rate, `1.0` workflow completion/routing/exact findings.
- *(Historical December 3, 2026 local Ollama 30-case evaluation measured 96.55% citation correctness and 100% exact-source attribution on synthetic fixtures. [Evaluation methodology](docs/EVALUATION.md))*

## Security & Privacy Considerations

- **Clean Publication History:** The public V2 repository excludes the original repository's historical `.env` and `MIMIC_IV` dataset. Only independently generated synthetic records and bundled sample files are used.
- **Workspace Isolation & Upload Controls:** Public demo visitors receive isolated `demo-ws-*` workspaces (`role=clinician`, 24-hour TTL cleanup) and cannot read/modify other visitors' charts or access admin endpoints (`/users`, `/grants`). Arbitrary external file uploads are rejected in public demo mode; only bundled synthetic samples are accepted for ingestion.
- **API & Token Protection:** Secrets stay strictly server-side; Groq receives only retrieved synthetic text snippets (never full chart dumps or restricted data) and enforces per-session (20 requests), per-IP hourly (30 requests/hour), per-minute (10 RPM), and global daily (90 RPD) caps inside Groq's free-tier quota (`100` RPD / `8,000` TPM), using trusted edge/proxy IP headers (`CF-Connecting-IP`, `True-Client-IP`, and proxy-appended `X-Forwarded-For`) so session rotation or spoofed headers cannot bypass limits.

## Honest Limitations

- **Free-Tier Cold Starts & Quotas:** Render free tier sleeps after 15 minutes of idle time (~60s cold start), Neon free tier scales to zero after 5 minutes (~300–500 ms wake), and Groq's free tier for `openai/gpt-oss-120b` is capped at `100` requests/day and `8,000` tokens/minute (falling back to clearly labelled deterministic extractive answers when caps are reached).
- **Embeddings in 512 MiB Tier:** To stay comfortably within Render's 512 MiB RAM limit without `torch`/`sentence-transformers`, the hosted container uses `384`-dimensional normalized n-gram hash vectors combined with native PostgreSQL full-text search and RRF (`sentence-transformers` / Ollama embeddings remain configurable in local/Compose deployments).
- **Educational Scope:** Synthetic fixtures and rule-based/LLM verification demonstrate architecture and source-grounding only; they do not establish clinical safety or diagnostic accuracy.

## Engineering Notes

- [Architecture](docs/ARCHITECTURE.md) and [baseline audit](docs/BASELINE_AUDIT.md)
- [Clinical validation workflow](docs/AGENT_WORKFLOW.md) and [FHIR subset](docs/FHIR_INTEGRATION.md)
- [API reference](docs/API_REFERENCE.md) and [security model](docs/SECURITY.md)
- [Testing](docs/TESTING.md), [evaluation methodology and results](docs/EVALUATION.md), and [implementation status](IMPLEMENTATION_STATUS.md)
- [Docker and AWS architecture](docs/DEPLOYMENT.md) and [interview guide](docs/INTERVIEW_GUIDE.md)
