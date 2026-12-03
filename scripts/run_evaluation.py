import argparse
import hashlib
import json
import math
import tempfile
from collections import defaultdict
from pathlib import Path
from statistics import mean
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from evaluation.synthetic import SEED, categories, generate
from src.platform_v2.db import Base, Document, Patient, make_engine, sessions
from src.platform_v2.documents import extract, index_document
from src.platform_v2.retrieval import Retriever
from src.platform_v2.settings import get_settings
from src.platform_v2.workflow import execute_workflow


def scores(ids, wanted, latency, k):
    rank = [key in wanted for key in ids[:k]]
    good = sum(rank)
    ideal = sum(1 / math.log2(n + 2) for n in range(min(k, len(wanted))))
    return {
        f"precision_at_{k}": good / k,
        f"recall_at_{k}": good / len(wanted),
        "mrr": next((1 / n for n, key in enumerate(ids, 1) if key in wanted), 0),
        f"ndcg_at_{k}": sum(score / math.log2(n + 2) for n, score in enumerate(rank))
        / ideal,
        f"hit_rate_at_{k}": bool(good),
        "latency_mean_ms": latency,
    }


def aggregate(data):
    return (
        {key: round(mean(row[key] for row in data), 5) for key in data[0]}
        if data
        else {}
    )


def run(count=50, k=5):
    settings = get_settings().model_copy(
        update={"mode": "demo", "legacy_enabled": False, "redis_url": ""}
    )
    retriever = Retriever(settings)
    fixtures = list(generate(count))
    strategies = defaultdict(list)
    checks, workflows = [], []
    citation_total = citation_correct = verdicts = unsupported_claims = (
        grounded_claims
    ) = 0
    actual_model_responses = model_calls = model_input = model_output = 0
    with tempfile.TemporaryDirectory() as directory:
        engine = make_engine(f"sqlite:///{Path(directory) / 'synthetic.sqlite3'}")
        Base.metadata.create_all(engine)
        factory = sessions(engine)
        for patient, data, cases, workflow_key, workflow_code in fixtures:
            with factory.begin() as db:
                db.add(Patient(id=patient, label=patient))
                db.flush()
                documents = {}
                for name, value in data.items():
                    raw = value.encode()
                    filename, kind, pages, resources = extract(
                        name + ".txt", raw, patient, settings
                    )
                    doc = Document(
                        id=str(uuid5(NAMESPACE_URL, f"ehr-synthetic/{patient}/{name}")),
                        patient_id=patient,
                        name=filename,
                        kind=kind,
                        pages=pages,
                        resources=resources,
                        version=1,
                        digest=hashlib.sha256(raw).hexdigest(),
                    )
                    db.add(doc)
                    db.flush()
                    index_document(db, doc, retriever.embeddings, settings)
                    documents[name] = doc
            by_id = {doc.id: doc for doc in documents.values()}
            with factory() as db:
                for case in cases:
                    question = case["question"]
                    if case["expected"]:
                        wanted = {documents[name].id for name in case["expected"]}
                        times = {}
                        dense, sparse, hybrid = retriever.rankings(
                            db, patient, question, timings=times
                        )
                        start = perf_counter()
                        reranked = retriever.rerank(
                            hybrid[: settings.retrieval_candidates], question
                        )
                        times["reranked"] = (
                            times["hybrid"] + (perf_counter() - start) * 1000
                        )
                        for name, rows in zip(
                            ("dense", "sparse", "hybrid", "reranked"),
                            (dense, sparse, hybrid, reranked),
                            strict=True,
                        ):
                            ids = list(
                                dict.fromkeys(item[0].document_id for item in rows)
                            )
                            strategies[name].append(scores(ids, wanted, times[name], k))
                    start = perf_counter()
                    answer = retriever.answer(db, patient, question, k, None, None)
                    latency = (perf_counter() - start) * 1000
                    actual_model_responses += answer.mode == "ollama_verified"
                    model_calls += bool(answer.inference)
                    model_input += answer.inference.get("input_tokens", 0)
                    model_output += answer.inference.get("output_tokens", 0)
                    is_negative = not case["expected"]
                    status_ok = answer.status == case["status"]
                    value_ok = all(
                        any(
                            f"| {value} |" in citation.snippet
                            for citation in answer.citations
                        )
                        for value in case["values"]
                    )
                    checks.append((is_negative, status_ok, value_ok, latency))
                    expected_ids = {documents[name].id for name in case["expected"]}
                    for citation in answer.citations:
                        doc = by_id[citation.document_id]
                        exact = (
                            doc.pages[citation.page - 1]["text"][
                                citation.start : citation.end
                            ]
                            == citation.snippet
                        )
                        citation_total += 1
                        citation_correct += exact and doc.id in expected_ids
                        grounded_claims += exact
                    claim_lines = (
                        len(answer.llm_response.splitlines())
                        if answer.status == "answered"
                        else 0
                    )
                    verdicts += claim_lines
                    unsupported_claims += max(0, claim_lines - len(answer.citations))
                start = perf_counter()
                try:
                    state = execute_workflow(
                        db, retriever, settings, documents[workflow_key].id, patient
                    )
                    actual = {item["code"] for item in state["report"]["findings"]}
                    expected = {workflow_code} if workflow_code else set()
                    workflows.append(
                        {
                            "complete": 1,
                            "correct_routing": state.get("status")
                            == ("pending_review" if expected else None),
                            "exact_findings": expected == actual,
                            "latency_mean_ms": (perf_counter() - start) * 1000,
                        }
                    )
                except (ValueError, TimeoutError):
                    workflows.append(
                        {
                            "complete": 0,
                            "correct_routing": 0,
                            "exact_findings": 0,
                            "latency_mean_ms": (perf_counter() - start) * 1000,
                        }
                    )
        engine.dispose()
    return {
        "cases": len(checks),
        "dataset": "fixed-seed generated synthetic fixtures",
        "seed": SEED,
        "categories": categories(fixtures),
        "top_k": k,
        "mode": "synthetic_sqlite",
        "embedding_model": retriever.embeddings.identity,
        "reranker": settings.reranker_model or "lexical_overlap",
        "retrieval": {key: aggregate(rows) for key, rows in strategies.items()},
        "answers": {
            "status_accuracy": round(mean(ok for _, ok, _, _ in checks), 5),
            "answer_value_accuracy": round(
                mean(ok and value for negative, ok, value, _ in checks if not negative),
                5,
            ),
            "abstention_accuracy": round(
                mean(ok for negative, ok, _, _ in checks if negative), 5
            ),
            "citation_correctness": round(citation_correct / max(1, citation_total), 5),
            "extractive_faithfulness": round(grounded_claims / max(1, verdicts), 5),
            "unsupported_claim_rate": round(
                (unsupported_claims + citation_total - grounded_claims)
                / max(1, verdicts),
                5,
            ),
            "latency_mean_ms": round(mean(latency for _, _, _, latency in checks), 5),
            "ollama_verified_answers": actual_model_responses,
            "ollama_completed_calls": model_calls,
            "ollama_input_tokens": model_input,
            "ollama_output_tokens": model_output,
        },
        "workflow": aggregate(workflows),
        "baseline": {
            "status": "unavailable",
            "reason": "No authorized legacy database and model comparison was run.",
        },
        "limits": [
            "Automatically generated labels.",
            "Exact source-span faithfulness only.",
            "SQLite lexical matching differs from native PostgreSQL full-text search.",
            "No general clinical correctness inference.",
        ],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--charts", type=int, default=50)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--output", default="evaluation/local/report.json")
    args = parser.parse_args()
    if args.charts < 1 or not 1 <= args.top_k <= 10:
        parser.error("Choose a positive chart count and a top-k from 1 to 10.")
    metrics = run(args.charts, args.top_k)
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
