# Architecture

The React application uses TanStack Query and same-origin requests to FastAPI. The older Streamlit interface signs into the same API. FastAPI resolves the user and login session, checks the route role and selects a patient grant before reading chart objects. The application uses a pooled SQLAlchemy engine and explicit local migrations.

| Data | Tables |
| --- | --- |
| Identity, refresh rotation | `ehr_users`, `ehr_sessions`, `ehr_refresh_tokens` |
| Patient scope | `ehr_patients`, `ehr_patient_grants` |
| Derived documents and evidence | `ehr_documents`, `ehr_chunks` |
| Review and operational events | `ehr_workflows`, `ehr_audit` |
| Existing MIMIC-derived records | `patient_encounters`, separately managed |

One upload transaction persists page text, structured resources, chunks, vector embeddings and an audit event. Repeated uploads on the same chart are identified by content hash. The raw upload is used while parsing and is not retained by the application. Clinical data remains in the database. Workflows run synchronously on a worker thread and persist complete reports and the human review decision. The API uses correlation IDs and content-free operational logs.

PostgreSQL uses a GIN expression index for full-text search and an exact, patient-filtered pgvector scan. SQLite uses Python scoring and is convenient for the modest synthetic corpus. An HNSW index, distributed processing, external telemetry and a separate storage tier are deferred.
