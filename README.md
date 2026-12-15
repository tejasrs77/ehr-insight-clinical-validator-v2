# EHR Insight & Clinical Validator

A local-first application for clinical-record retrieval and validation demos. Sign in, open an assigned chart, upload a source document, and ask about a recorded entry. Answers quote the record and link back to their source. Validation flags inconsistencies for a human reviewer and leaves the source chart intact.

![Clinical assistant citing a synthetic laboratory result](docs/images/clinical-assistant.png)

[Synthetic validation and review screenshot](docs/images/validation-review.png)

## Recruiter demo

[Open the live synthetic demo](https://ehr-insight-clinical-validator-v2.onrender.com/). The free service may take about a minute to wake up after idle time.

The public-demo build opens a read-only workspace with preloaded synthetic charts. Select **Open synthetic demo**, open **Patients ? Synthetic chart demo-001**, then choose **Ask about chart**. Ask what potassium was recorded and expand the source citations. Ask about hemoglobin to see how the assistant handles missing evidence. Under **Validation findings**, open the potassium conflict and inspect the saved review example. The demo uses extractive answers and recreates its temporary SQLite database on restart. Uploads and edits are available in the authenticated local deployment.

## Features and stack

- Patient-scoped hybrid retrieval combines dense and sparse rankings with reciprocal rank fusion and reranking. Answers include source citations and abstain when evidence is insufficient.
- Document ingestion handles text, structured files, PDFs and OCR via Tesseract. LangGraph flags conflicting records and routes uncertain results to human review. JWT sessions, roles, patient grants and audit events control access and record decisions.
- React and TypeScript provide the user interface. FastAPI and SQLAlchemy serve the application. PostgreSQL and pgvector support deployment, with SQLite for quick local demos. Ollama and extractive answers run locally. Docker Compose and GitHub Actions support deployment and regression checks.

```mermaid
flowchart LR
    R[React or Streamlit] --> A[FastAPI and patient grants]
    A --> D[Document parsing and OCR]
    D --> P[(PostgreSQL and pgvector or demo SQLite)]
    A --> H[Dense and sparse retrieval]
    P --> H
    H --> C[RRF and reranking]
    C --> E[Verifiable quotes]
    A --> G[LangGraph rules and evidence check]
    G --> V[Review queue and timeline]
```

## Run locally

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

Open the frontend at `http://127.0.0.1:5173`. Sign in as `demo-admin` with the password you set during seeding. The API is at `http://127.0.0.1:8000` and Swagger is at `http://127.0.0.1:8000/docs`. Tesseract with the English language pack is needed for OCR. On Windows, add the directory containing `tesseract.exe` to PATH before starting the API.

Try **Patients → Chart demo-001 → Ask about chart** and ask “What potassium was recorded?” For human review, upload a TXT file containing two lines such as `2025-06-01 Lab: Potassium | 4.2 | mmol/L` and `2025-06-01 Lab: Potassium | 4.7 | mmol/L`, open the document, and choose **Run validation**. These are synthetic examples.

If another project occupies the default ports, set `EHR_ALLOWED_ORIGINS` to the new frontend origin, pass `--port` to Uvicorn and Vite, and set `EHR_PROXY_TARGET` in the frontend shell to the new backend origin.

## Models and data

SQLite, deterministic hashed embeddings, lexical reranking, and exact source quotes run without credentials. To enable local generation, run Ollama and set `EHR_OLLAMA_MODEL` in the local `.env` to an installed model such as `smollm2:135m`. The app falls back to extractive answers if Ollama is unavailable or its output fails evidence verification. It abstains when chart evidence is insufficient. Use a separate demo database when changing embeddings. [RAG pipeline](docs/RAG_PIPELINE.md)

The demo and evaluation use synthetic records generated in code. The publication snapshot excludes inherited MIMIC-derived data and local databases. Existing checkouts that contain the inherited data or historical credentials must stay out of the publication history. An authorized legacy PostgreSQL installation can retain its existing 768-dimension BioClinical ModernBERT embeddings. [Dataset provenance and licensing](docs/BASELINE_AUDIT.md)

## Docker Compose ports

The frontend defaults to `http://127.0.0.1:8081`. Use `EHR_FRONTEND_PORT` to change the host port. The API and Swagger remain on `http://127.0.0.1:8000` and `/docs`. The Compose database stays on its internal network. [Compose setup and verification](docs/DEPLOYMENT.md#local-containers)

## Host verification

From the repository root in PowerShell, with Docker Desktop accessible:

```powershell
.\scripts\verify-compose-host.ps1 -Rebuild
```

The script checks Compose health, reviews the single pending synthetic conflict
when present, verifies persisted row counts across a PostgreSQL restart, runs
the integration test on a separate temporary pgvector container, and runs
Playwright through the Docker frontend. It prompts for the synthetic
administrator password when `EHR_E2E_PASSWORD` is absent. Use `-FrontendPort`
for a non-default frontend host port. `-Rebuild` rebuilds the app with OpenAI
disabled so the browser checks cannot generate paid requests.
[Deployment and troubleshooting](docs/DEPLOYMENT.md)

The default index uses 384-dimensional hash embeddings with lexical matching
and reranking. MiniLM can be configured for local semantic embeddings. Retrieval
and source matching depend on the index, uploaded evidence, extraction quality,
and query wording. They do not establish clinical validity.
[Retrieval details](docs/RAG_PIPELINE.md) · [API reference](docs/API_REFERENCE.md)

## OpenAI integration

OpenAI is disabled by default in the application, `.env.example`, and Docker
Compose. The optional Responses integration, opt-in settings, synthetic-only
guardrails, $1 evaluation cap, and automated tests with mocked API responses
remain available. Successful live OpenAI generation is unverified. The
local-first release used zero paid API calls. [Evaluation and budget controls](docs/EVALUATION.md#release-verification)

## Release verification

Across the local regression and live PostgreSQL integration runs, 37 backend
tests passed with 86.91% platform coverage measured in the local suite. The
Docker host run passed both Playwright tests and verified human review and
database restart persistence. The 30-case synthetic evaluation measured 96.55%
citation correctness and 100% exact-source attribution. [Implementation status](IMPLEMENTATION_STATUS.md)

These measurements describe source matching on synthetic fixtures. They do not establish clinical safety or diagnostic performance. OCR quality and retrieval depend on the source document and question. [Evaluation methodology](docs/EVALUATION.md) · [Interview walkthrough](docs/INTERVIEW_GUIDE.md)

## Engineering notes

- [Architecture](docs/ARCHITECTURE.md) and [baseline audit](docs/BASELINE_AUDIT.md)
- [Clinical validation workflow](docs/AGENT_WORKFLOW.md) and [FHIR subset](docs/FHIR_INTEGRATION.md)
- [API reference](docs/API_REFERENCE.md) and [security model](docs/SECURITY.md)
- [Testing](docs/TESTING.md), [evaluation methodology and results](docs/EVALUATION.md), and [implementation status](IMPLEMENTATION_STATUS.md)
- [Docker and AWS architecture](docs/DEPLOYMENT.md) and [interview guide](docs/INTERVIEW_GUIDE.md)
