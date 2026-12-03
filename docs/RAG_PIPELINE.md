# Retrieval and evidence

Upload supported files to an authorized chart. Extraction creates page text, table metadata where available, OCR confidence and OCR word boxes. Sections are recognized from headings. Chunks are built with configurable word limits and overlap. The text and offsets are measured against the stored extracted page, with page and document identity in each citation.

Dense retrieval ranks by cosine distance. PostgreSQL sparse retrieval uses its full-text index. SQLite uses an overlapping-term score. Reciprocal Rank Fusion uses `1 / (60 + rank)` for each candidate list. The final stage reranks the bounded candidate list using token overlap by default, or a configured local CrossEncoder. Results are deduplicated by text. Query tokens must overlap the selected source line before it can appear as evidence.

The answer contract has three outcomes. An answered question returns only source quotes. With no qualifying evidence the API abstains. The advice and instruction boundary rejects certain unsupported prompts. Optional local Ollama can select from already eligible quotes and must pass exact quote and citation matching. The final response falls back to deterministic quotes if output fails validation.

## Models

- Default 384-dimensional hash vectors use normalized token and bigram features.
- Set `EHR_EMBEDDING_MODEL` to a 384-dimensional Sentence Transformers model, such as `sentence-transformers/all-MiniLM-L6-v2`, and set `EHR_EMBEDDING_REVISION` to an immutable model revision. Install `requirements-legacy-runtime.txt` for this optional provider. Set `EHR_RERANKER_MODEL` and `EHR_RERANKER_REVISION` for a compatible CrossEncoder.
- In synthetic mode, set `EHR_EMBEDDING_MODEL=ollama/all-minilm:22m` and set `EHR_EMBEDDING_REVISION` to the exact digest returned by the local service's `/api/tags`. Set `EHR_OLLAMA_MODEL` for optional local quote selection. Start the service bound to loopback, with cloud capability disabled, and set `EHR_OLLAMA_PORT` if needed.
- Legacy retrieval in restricted mode uses the existing `NeuML/bioclinical-modernbert-base-embeddings` integration and preserves the separate 768-dimensional index. Prepare the model in an authorized local cache before enabling `EHR_LEGACY_ENABLED`. An authorized operator links explicitly granted charts by running `python -m scripts.seed_platform --admin <name> --register-patient <subject-id> --link-legacy` in restricted mode. A chart created through the API has no legacy linkage. This path has no external generation.

The new index filters by model and revision identity. Documents indexed under a different model are invisible to the active model. Use separate synthetic databases for comparing models. Optional Redis stores synthetic query vectors only, keyed by actor, chart, query and model identity. Cached values have a short TTL.


## Release controls

The OpenAI provider uses the official Python SDK and Responses API with strict
JSON Schema output derived from Pydantic. The provider orders existing quote
positions. The server verifies that each position appears once and renders its
original citations, including conflicting evidence. OpenAI is available on
server-owned demo fixtures and in the dedicated synthetic evaluation runner.
Ollama remains available through the loopback daemon. In restricted mode, set
`EHR_OLLAMA_RESTRICTED_LOCAL=true` only for a dedicated, cloud-disabled
`OLLAMA_NO_CLOUD=1` daemon and an installed local model. Restricted mode rejects the
OpenAI switch. Configure the optional cross-encoder batch size using
`EHR_RERANKER_BATCH_SIZE`. Set `EHR_RERANK_ENABLED=false` to use fusion order, or
`EHR_RERANK_CANDIDATES` to cap the reranked prefix while retaining the fused tail.

The app caps output tokens and disables SDK retries. Application retries share
the budget and request counter. Each attempt reserves a worst-case standard-rate
charge before sending. Attempts with unknown usage retain their reserve. Missing
usage or an unexpected model identity stops further paid requests for that instance.
Rates and context bounds come from the
[official model documentation](https://developers.openai.com/api/docs/models/gpt-6-luna).
The ledger is scoped to the runner invocation or backend process. It resets on
restart and covers only the requests made by that process.
