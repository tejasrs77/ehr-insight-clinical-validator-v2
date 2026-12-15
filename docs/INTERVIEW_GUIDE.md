# Interview guide

**How is patient scope enforced?** Every clinical API route resolves the active user and patient grant before executing database queries. Document and workflow records have composite patient constraints. A query is never scoped by UI state alone.

**Why fuse dense and sparse retrieval?** Embeddings can capture related phrasing, while text retrieval is valuable for exact identifiers, lab names and abbreviations. Reciprocal Rank Fusion only uses rank positions so the source scores can be on different scales. A bounded reranker makes the cost of a neural cross-encoder predictable.

**How does citation verification work?** The assistant emits verbatim excerpts with character offsets into stored extracted pages. A local model can choose from retrieved candidate quotes, and a deterministic allowlist verifies every returned quote. This makes attribution testable and leaves interpretation to the reader.

**Why use a graph for rule validation?** Typed state makes intake, extraction, search, rule outcomes and review routing visible. The correction loop runs once and drops unsupported claims. A unique key makes a repeated request idempotent and a conditional update keeps reviewers from overwriting each other.

**What is the evidence quality story?** The evaluation separates retrieval, abstention, the correctness of a source reference, and strict quote matching. Automatically generated labels and an extractive faithfulness check are useful engineering checks. They do not measure clinician agreement, semantic entailment or deployment reliability.

**What comes next?** Validate the PostgreSQL configuration end to end, measure latency at realistic chart sizes, collect authorized and manually verified labels, isolate untrusted parsers, and provision infrastructure and key management. Report legacy comparisons only after an authorized same-dataset run.
