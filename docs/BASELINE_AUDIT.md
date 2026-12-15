# Baseline audit

The original FastAPI application exposed chat, patient enumeration and a mock clinical query. Chat filtered by a caller-supplied patient ID, searched the 768-dimensional pgvector column and sent context through Presidio and NeMo. The legacy embedding job loaded BioClinical ModernBERT with Sentence Transformers, took the first 100 records per patient and encoded batches of 32. The native wrapper supplied the model's configured pooling. Baseline embeddings were stored without revision metadata. Streamlit rendered patient selection and conversational history.

The original schema held patient encounters and a separately applied vector column. Legacy ingestion converted missing CSV values to SQL NULL. The inherited 232,158-row CSV contains patient and admission identifiers alongside encounter, medication, microbiology, and other clinical fields. The original records and ingestion utilities are outside the synthetic publication snapshot.

Key gaps were missing identity and patient grants, global patient enumeration, unbounded history, user-selected roles, raw errors, pooled connection lifecycle, migration management, citations, abstention, validation, tests and privacy controls around outbound generation. Existing deployment instructions included a hardcoded example password and broad access rules.

Host checks used Git 2.55.0, Python 3.11.9, Node 24.16.0, npm 11.13.0, Docker CLI 29.9.2 and Compose 5.6.1. Before editing code, pytest and Uvicorn both stopped with missing-module errors. Docker engine access failed with a named-pipe permission error. PostgreSQL, psql and native Tesseract were unavailable on PATH. Legacy dependencies were not installed for baseline execution.

## Release provenance follow-up

The original checkout lacks a source release, extraction manifest, and
dataset-specific grant of redistribution rights. PhysioNet applies the
source agreement to derivatives of credentialed MIMIC data. Its separately
licensed demo cannot establish permission for the inherited CSV. The
publication uses independently authored synthetic fixtures.
[PhysioNet sharing guidance](https://physionet.org/about/publish/) · [MIMIC-IV data use agreement](https://physionet.org/content/mimiciv/view-dua/3.1/) · [Demo license](https://physionet.org/content/mimic-iv-demo/view-license/2.2/)

The existing BioClinical ModernBERT Hugging Face cache contains the model's
configuration, pooling metadata and weights at revision
`048ad4491de0fb4e2695bfe4705da67caf4804b8`. The encoder integration is
covered by a local-only model-load test double. An authorized database,
the Sentence Transformers runtime and a real model benchmark remain
outside the verified scope.
