# EHR Insight & Clinical Validator

A clinical-record retrieval and validation application built with React, TypeScript, FastAPI, PostgreSQL (`pgvector`), LangGraph, and Groq (`openai/gpt-oss-120b`).

- **Live Application:** [Launch EHR Insight & Clinical Validator](https://ehr-insight-clinical-validator-v2.onrender.com/) *(Render free-tier instances may take ~60 seconds to wake after inactivity; Neon PostgreSQL scales to zero after 5 minutes and wakes in ~300–500 ms. All seeded charts and bundled sample documents contain purely synthetic data.)*

## Recruiter Quick Start — Interactive Live Demo

Explore the application's core AI engineering capabilities in approximately 3–5 minutes. No registration or installation is required.

### Step 1 — Enter the clinical workspace
1. Click **Open interactive demo** on the sign-in screen.
2. Explore **Overview** (**Workspace overview**), then navigate to **Patients**.
3. Open the first synthetic patient chart: **Synthetic Chart 01 · Renal & Electrolytes** (`ws-*-demo-001`).

Each visitor receives a private, session-isolated workspace (`demo-ws-*`) containing **10 synthetic patient charts** (`demo-001` through `demo-010`) backed by Neon PostgreSQL + `pgvector`.

![Workspace overview](docs/images/workspace-overview.png)

![Synthetic patient charts](docs/images/patients-list.png)

### Step 2 — Test the AI Clinical Assistant
1. Navigate to **Clinical assistant** (with **Synthetic Chart 01 · Renal & Electrolytes** selected under **Patient chart**).
2. Enter the question below into **Chart question** and click **Ask assistant**:
   ```text
   What potassium values were recorded and do they conflict?
   ```
3. **Expected result:**
   - **Answered** (`Inference: Groq verified`) identifying recorded potassium values of **4.2 mmol/L** (`[1]`) and **4.7 mmol/L** (`[2]`) and flagging the discrepancy as conflicting entries.
   - Expandable inline citations (**Source 1 · demo-labs.txt · Page 1** and **Source 2 · synthetic-conflict.txt · Page 1**) with **Open source document** links.
   - Verified inference powered by **Groq (`openai/gpt-oss-120b`)**, subject to free-tier API quota availability.

*Demonstrates: LLM API integration, hybrid RAG, reciprocal rank fusion, reranking, and evidence-grounded generation.*

![Clinical assistant citing synthetic laboratory results with Groq inference](docs/images/clinical-assistant.png)

### Step 3 — Test hallucination prevention
1. On **Synthetic Chart 01 · Renal & Electrolytes**, enter (or click the quick sample button for):
   ```text
   What was the troponin result?
   ```
2. Click **Ask assistant**.
3. **Expected result:** Status shows **Insufficient evidence** and the assistant abstains because the patient chart contains no troponin record.

*Demonstrates: Evidence verification, responsible AI, and hallucination mitigation.*

### Step 4 — Explore document ingestion and OCR
1. Open the patient chart's **Upload** tab (`Overview | Timeline | Upload`).
2. Under **Bundled synthetic samples**, select **Synthetic Scanned Lab Report (PNG OCR)** from **Synthetic sample** and click **Ingest bundled sample**.
3. Click **Open bundled-scanned-lab.png** to inspect **Source 1**, the OCR method and confidence score (`Ocr · OCR confidence 83%`), and the extracted lab entries (`Glucose 118 mg/dL`, `Calcium 9.4 mg/dL`).
4. You can also ingest bundled **TXT** (`Synthetic Potassium Conflict (TXT)`), **PDF**, **DOCX**, and **FHIR R4 JSON** documents from the same selector.

*Demonstrates: Document intelligence, Tesseract OCR, clinical data processing, and retrieval indexing.*

![Tesseract OCR document extraction](docs/images/ocr-ingestion.png)

### Step 5 — Execute the LangGraph validation workflow
1. Open a document containing conflicting clinical information (for example, `synthetic-conflict.txt` in Chart 01 or an ingested `bundled-potassium-conflict.txt` document) and click **Run validation**.
2. Navigate to **Validation findings** (or review the opened **Validation report**) to inspect detected findings (such as **Conflicting laboratory**), **Extracted entries**, and supporting **Source** evidence.

*Demonstrates: Agentic AI, LangGraph workflow orchestration, and evidence-backed clinical validation.*

### Step 6 — Perform human-in-the-loop review
1. Open a flagged report in **Pending review** status (under **Review queue** or from Step 5).
2. Under **Record a review**, choose **Approve**, **Reject**, or **Record correction** in **Decision**, enter required **Reviewer notes**, click **Review decision**, and click **Confirm** in the confirmation dialog.
3. Reload the page to verify that the updated status and **Review history** persist in PostgreSQL.

*Demonstrates: Human-in-the-loop AI, workflow state management, and PostgreSQL persistence.*

![Interactive validation and human review](docs/images/validation-review.png)

### Step 7 — Explore auditability and system configuration
1. Open **Audit log** to inspect recorded workspace actions and request IDs.
2. Visit **Evaluation** and **Model performance** to review synthetic retrieval and validation benchmark measurements.
3. Open **Settings** to inspect the active **Mode**, **Database**, **Embedding model**, **Reranking**, and **Answering** provider, and toggle **Dark mode** / **Light mode** in the top bar ([Settings dark mode screenshot](docs/images/settings-dark.png)).

*Demonstrates: Auditability, AI evaluation, system transparency, and full-stack engineering.*

### Demo capabilities at a glance

| Capability | Implementation |
| --- | --- |
| Hosted LLM | Groq API — `openai/gpt-oss-120b` (with extractive fallback) , additional OpenAI API |
| Retrieval | Hybrid `pgvector` cosine + PostgreSQL GIN full-text search |
| Retrieval fusion & reranking | Reciprocal Rank Fusion + lexical overlap reranking |
| Agentic workflow | LangGraph stateful validation & bounded verification loop |
| Document intelligence | PyMuPDF, `python-docx`, Tesseract OCR, and FHIR R4 |
| Database | Managed Neon PostgreSQL 18 + `pgvector 0.8.7` |
| Authentication & isolation | JWT, HTTP-only refresh cookie, RBAC, and `demo-ws-*` isolation |
| Frontend & backend | React 19 + TypeScript SPA · Python 3.12 + FastAPI |
| Deployment & CI/CD | Docker (`Dockerfile.public-demo`) on Render · GitHub Actions |
| Testing | `pytest`, Vitest, and Playwright E2E |

### Demo safety and limitations
- All clinical records and bundled sample documents are independently generated **synthetic data**.
- Each visitor receives an isolated workspace (`demo-ws-*`); arbitrary external file uploads are blocked (`HTTP 422`) to prevent real patient data exposure.
- Free-tier Groq quotas (`10` RPM, `20`/session, `30`/hr IP, `90` RPD global within `100` RPD / `8,000` TPM) are enforced server-side, failing over cleanly to deterministic extractive quotes when exhausted.
- This application is an **educational AI engineering demonstration**, not a production medical decision system.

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
