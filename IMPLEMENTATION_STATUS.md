# Implementation status

## December 3, 2026 local-first release

- **Inference.** Ollama provides local generation with evidence verification.
  Extractive answers remain available when Ollama is unavailable or its output
  fails verification. The app abstains when chart evidence is insufficient.
  OpenAI is disabled by default. The optional synthetic-only Responses
  integration, configuration, budget controls, and mock-based tests are
  retained. Live OpenAI generation was not verified. No paid calls or cloud
  benchmark ran for this release. A direct smoke test passed with the cached
  Ollama model on an isolated loopback port.
- **Docker host verification.** The host run reported a passing live PostgreSQL
  integration test and both Docker Playwright tests. It verified human review
  on the existing synthetic conflict and preserved users, documents, embeddings,
  workflows, and review history across a controlled database restart. All four
  Docker log error markers were explained. The inspected logs showed no
  unexpected backend errors.
- **Regression.** 37 backend tests passed across runs, including the live
  PostgreSQL test run separately from the 36-test local suite. The local suite
  measured 86.91% platform statement coverage. Three frontend unit tests passed,
  along with lint, TypeScript, build, and dependency checks. The local Chrome
  run separately confirmed extractive fallback.
- **Synthetic evaluation.** 96.55% citation correctness and 100% exact-source
  attribution across the 30-case evaluation. Real local Ollama generation
  handled 19 answerable cases. The other 11 correctly abstained. These are
  engineering results on synthetic fixtures.
- **Data.** The inherited 232,158-row MIMIC-derived CSV and legacy BioClinical
  ModernBERT integration remain intact. Redistribution remains on hold pending
  verified permissions.

## Release fixes

- Validation ignores repeated standalone section headings for exact duplicates
  and retains citations to conflicting entries. Review regression tests check
  the decision, reviewer, notes, audit linkage, queue state, and patient scope.
- Native PDF, DOCX, JSON, JPEG OCR, and scanned PDF OCR tests preserve source
  locations. Nonfinite JSON, malformed Word packages, and truncated images
  return HTTP 422.
- The host verification script exercises the existing synthetic review, checks
  persistence across a PostgreSQL restart, runs an isolated pgvector test,
  verifies the Docker frontend, and summarizes recent log markers.

## Initial v2 verification

The 232,158-row inherited dataset remains byte-for-byte unchanged in the original checkout. The synthetic publication snapshot excludes it.

| Phase | Status | Verification and limits |
| --- | --- | --- |
| 1. Foundation | Complete for revised scope | Baseline commands stopped at missing dependencies. SQLite migration, seed idempotency, API startup and readiness passed. |
| 2. Hybrid RAG | Implemented | Dense and sparse ranking, RRF, reranking, traceable evidence and abstention verified on synthetic SQLite. PostgreSQL SQL compilation passed. The preserved BioClinical ModernBERT path requires an authorized legacy database and cached model. |
| 3. LangGraph validation | Complete for revised scope | Evidence correction, bounded routing, idempotency, conflicting chart entries, dual-source duplicate findings and reviewer decisions verified. |
| 4. Document intelligence | Implemented with a limited FHIR subset | Native PDF, DOCX, TXT, OCR image, OCR scanned PDF and FHIR Observation round trip verified. ICD-10 assignment and broader FHIR profile coverage are deferred. |
| 5. Evaluation | Complete for revised scope | Separate 200-case runs measured hash and real local MiniLM embeddings. A separate Ollama generation run used six real calls. Semantic judging and an authorized legacy comparison remain outstanding. |
| 6. React and security | Complete for revised scope | React, API role and patient checks, refresh rotation, logout, and protected flows verified. Streamlit was retained and updated to authenticate. Its optional runtime was not exercised. |
| 7. Deployment and tests | Partial | 19 backend passed, one live PostgreSQL test skipped, 85.69% backend statement coverage, three frontend tests passed, and two Chrome Playwright checks passed, including the 390px mobile regression. Compose configuration passed. Docker engine access was denied and native PostgreSQL lacks pgvector. CI was added and has no run result here. |

Ruff, ESLint, TypeScript, the frontend production build, pip dependency consistency, and npm audit passed. The installed Python package registry check returned zero listed active advisories after dependency upgrades.

Run `python -m alembic upgrade head`, `python -m scripts.seed_platform`, and `python -m scripts.run_evaluation` from the checkout before starting the default demo. To reproduce the live database test, set `EHR_TEST_POSTGRES_URL` to an authorized disposable pgvector instance and run `python -m pytest tests/test_postgres.py`.

Redis, optional CrossEncoder, a formally validated FHIR R4 profile implementation, external observability, distributed parsing, and AWS deployment are outside the locally verified scope. No synthetic data was represented as clinician-validated.
