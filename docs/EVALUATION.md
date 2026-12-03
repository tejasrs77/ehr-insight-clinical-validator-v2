# Evaluation

Run `python -m scripts.run_evaluation` from the repository root. The default run creates a disposable SQLite database, indexes generated synthetic records, and writes `evaluation/local/report.json` for the dashboard. Use `--charts 3` for a quick run and `--output` to retain separate reports. The fixed seed is `20261202`.

The corpus has 50 charts and 200 questions covering multi-document lookup, single-document lookup, missing evidence and unsupported clinical requests. Retrieval scores use 100 answerable questions and document-level labels. The workflow set has 50 examples across clean charts, conflicting values, unit mismatches and missing structured entries. Expected labels are generated with the fixtures.

## Measured default run

| Strategy | Precision@5 | Recall@5 | MRR | nDCG@5 | Hit rate@5 | Mean ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Dense hash vectors | 0.400 | 1.000 | 0.988 | 0.989 | 1.000 | 4.98 |
| Sparse token overlap | 0.400 | 1.000 | 1.000 | 1.000 | 1.000 | 0.15 |
| Hybrid RRF | 0.400 | 1.000 | 1.000 | 1.000 | 1.000 | 5.17 |
| Hybrid plus lexical reranking | 0.400 | 1.000 | 1.000 | 1.000 | 1.000 | 5.29 |

Sparse latency is the incremental stage after candidate loading in the SQLite runner. Hybrid and reranked latency cover the combined stages. These are local timings on the development host.

Answer value accuracy, citation correctness, abstention accuracy and extractive faithfulness were all 100%. Unsupported-claim rate was 0%. Mean answer latency was 4.02 ms. The LangGraph workflow completed and matched expected findings and review routing for all 50 cases, averaging 30.88 ms. Citation correctness requires the expected document and exact offsets, while extractive faithfulness requires the response claim to match the source span. The default run made zero model calls.

The synthetic queries share exact lab names with the corpus and the charts are small. These results measure engineering behavior under controlled conditions and do not establish semantic entailment, clinician agreement, real-chart quality or behavior at production scale. No authorized legacy database/model benchmark was available.

## Real local neural retrieval

The same 200 synthetic queries were run using the local 384-dimensional `all-minilm:22m` encoder through Ollama. Dense MRR increased from 0.98833 to 1.00000 and dense nDCG@5 from 0.98943 to 1.00000. Every strategy reached 1.000 Recall@5 and 0.400 Precision@5. Hybrid MRR and nDCG@5 remained 1.000 with both embedding providers. Mean hybrid-plus-reranking latency was 661.35 ms with the neural encoder and 5.29 ms with hash vectors. The neural run used extractive answers and returned 100% citation correctness, extractive faithfulness and abstention accuracy.

## Real local generation smoke run

A separate 12-case SQLite run used the local `smollm2:135m` model with hash embeddings. It completed six real calls. Two model selections passed exact verification and four fell back to extractive output. Citation correctness and exact-source faithfulness were 100% across the final responses. Aggregate model usage was 1,165 input and 2,286 output tokens. Mean answer latency across all 12 cases was 4.15 seconds. The default demo uses extractive output.

## Release verification

The release set has 30 synthetic cases. It adds semantic distractors, similar
medications, conflicts, incomplete records, ambiguous wording, multi-source
questions, simulated OCR corruption, untrusted note text and separate-chart
controls. The retrieval metrics use the 19 cases with labeled evidence.
Regression tests also reject invalid citation positions and incomplete
permutations. No clinical validity or semantic entailment is established.

| Strategy | Hash MRR | MiniLM MRR | Hash nDCG@5 | MiniLM nDCG@5 |
| --- | ---: | ---: | ---: | ---: |
| Dense | 0.86842 | 0.85965 | 0.90451 | 0.90256 |
| Sparse | 0.86842 | 0.86842 | 0.90945 | 0.90945 |
| Hybrid RRF | 0.86842 | 0.85965 | 0.90945 | 0.90256 |
| Reranked at 5, 10 or 25 | 0.86842 | 0.86842 | 0.90945 | 0.90945 |

Recall@5 was 100% and Precision@5 was 34.74% in this small synthetic corpus.
Five reranked candidates matched the quality of the larger tested prefixes.
For MiniLM, the lexical reranker alone averaged 0.056 ms at five candidates
and 0.082 ms at 25. An eight-question paired embedding probe averaged
585.38 ms with a recreated client and 45.45 ms with a reused client.
P95 was 628.07 ms and 58.82 ms respectively. The first local embedding
request took 3.16 seconds and warm hybrid latency was 45.82 ms P50 and
64.14 ms P95. These are development-host SQLite timings. The optional learned
cross-encoder was not benchmarked.

The extractive run had 96.55% citation correctness (28 of 29 citations),
100% exact-source faithfulness, 100% expected abstentions (11 of 11),
and 86.67% exact expected source-set accuracy. The inconsistent metrics are
intentional. Exact quote attribution does not guarantee the right evidence
set for a date-specific or multi-source question.

Ollama `smollm2:135m` received 19 eligible requests out of the same 30 cases.
The unconstrained array ran to the output limit on all 19 attempts. After
bounding the array to the supplied positions, 19 of 19 completed and passed
structure and quote verification, with zero deterministic fallbacks. The
11 other cases abstained before generation. The local model consumed 1,654
input and 180 output tokens. Mean and P95 end-to-end latency over all 30
cases were 611 ms and 1,225 ms. Citation correctness was 96.55% and
attribution faithfulness 100% among the verified model responses.

OpenAI's six smoke questions and 30-case evaluation are blocked by the missing
backend key. Actual OpenAI requests and token counts are zero, with $0
estimated usage. The mocked SDK tests cover the request shape, evidence
verification, retry reservations and stopping on unknown usage. The paid
runner uses one ledger across the smoke and full phases and requires all
six smoke cases to pass before opening the full phase. [Responses structured output](https://developers.openai.com/api/docs/guides/structured-outputs)

## December 3 live provider check

The configured OpenAI credential was present and a model metadata lookup returned
HTTP 401. Account access to `gpt-6-luna` could not be established, and no
Responses calls were sent. The six live smoke questions and the 30-case OpenAI
comparison remain unexecuted. Usage was 0 input tokens, 0 output tokens, and
$0.00 in generation charges. Authentication must succeed before testing model
availability or any substitution. The budget's reservation rates remain above
the documented standard short-input rates for Luna ($0.10 input and $0.50 output
per million tokens). [GPT-6 Luna pricing and features](https://developers.openai.com/api/docs/models/gpt-6-luna)

The host Ollama 0.40.19 rerun used the existing `smollm2:135m` weights and the
same 30 synthetic cases. It verified all 19 calls with no fallbacks and
abstained on the other 11 cases. It used 1,654 input and 180 output tokens
locally. Overall mean latency was 705 ms and P95 was 1,174 ms. Both the
current Ollama run and the previous extractive baseline had 96.55% labeled
citation correctness, 100% exact-source attribution and 86.67% exact
source-set accuracy. These figures characterize the synthetic fixtures.
