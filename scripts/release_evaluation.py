"""Opt-in synthetic evaluation, or stage-by-stage retrieval profiling."""

import argparse
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

from evaluation.challenges import cases
from scripts.run_evaluation import aggregate, scores
from src.platform_v2.db import Base, Document, Patient, make_engine, sessions
from src.platform_v2.documents import extract, index_document
from src.platform_v2.openai_provider import PRICES
from src.platform_v2.retrieval import Retriever
from src.platform_v2.settings import get_settings


def latency(values):
    if not values:
        return None
    values = sorted(values)
    return {
        "mean_ms": mean(values),
        "p50_ms": median(values),
        "p95_ms": values[math.ceil(0.95 * len(values)) - 1],
    }


def build(db, fixtures, retriever):
    references = {}
    for label, _, rows, _, _ in fixtures:
        db.add(Patient(id=label, label=label))
        db.flush()
        docs = {}
        for name, body in rows.items():
            raw = body.encode()
            filename, kind, pages, resources = extract(
                name + ".txt", raw, label, retriever.settings
            )
            doc = Document(
                id=str(uuid5(NAMESPACE_URL, f"ehr-release/{label}/{name}")),
                patient_id=label,
                name=filename,
                version=1,
                kind=kind,
                pages=pages,
                resources=resources,
                digest=hashlib.sha256(raw).hexdigest(),
            )
            db.add(doc)
            db.flush()
            index_document(db, doc, retriever.embeddings, retriever.settings)
            docs[doc.id] = (name, body)
        references[label] = docs
    return references


def assess(db, retriever, fixtures, references):
    rows = []
    for label, question, _, expected, expected_status in fixtures:
        start = perf_counter()
        answer = retriever.answer(db, label, question, 5, None, None)
        duration = (perf_counter() - start) * 1000
        sources = references[label]
        emitted = {
            sources[item.document_id][0]
            for item in answer.citations
            if item.document_id in sources
        }
        exact = sum(
            item.document_id in sources
            and sources[item.document_id][1][item.start : item.end] == item.snippet
            for item in answer.citations
        )
        relevant = sum(
            item.document_id in sources and sources[item.document_id][0] in expected
            for item in answer.citations
        )
        rows.append(
            {
                "case": label,
                "mode": answer.mode,
                "status": answer.status,
                "expected_status": expected_status,
                "matched_status": answer.status == expected_status,
                "source_set_match": emitted == expected,
                "cites": len(answer.citations),
                "exact": exact,
                "relevant": relevant,
                "latency_ms": duration,
                **{f"provider_{key}": val for key, val in answer.inference.items()},
            }
        )
    return rows


def summarize(rows, mode):
    attempted = [row for row in rows if row.get("provider_attempts")]
    counts = Counter(row["mode"] for row in rows)
    negative = [row for row in rows if row["expected_status"] != "answered"]
    groups = {}
    for key in counts:
        group = [r for r in rows if r["mode"] == key]
        count = sum(r["cites"] for r in group)
        exact = sum(r["exact"] for r in group)
        groups[key] = {
            "cases": len(group),
            "citations": count,
            "citation_correctness": sum(r["relevant"] for r in group) / count
            if count
            else None,
            "extractive_faithfulness": exact / count if count else None,
            "unsupported_claim_rate": 1 - exact / count if count else None,
            "latency": latency([r["latency_ms"] for r in group]),
        }
    estimate = sum(row.get("provider_estimated_cost_usd", 0) for row in attempted)
    return {
        "cases": len(rows),
        "groups": groups,
        "attempted_questions": len(attempted),
        "attempts": sum(row.get("provider_attempts", 0) for row in attempted),
        "input_tokens": sum(row.get("provider_input_tokens", 0) for row in attempted),
        "output_tokens": sum(row.get("provider_output_tokens", 0) for row in attempted),
        "verified_rate": counts[mode] / len(attempted) if attempted else None,
        "fallback_rate": sum(r["mode"] == "extractive" for r in attempted)
        / len(attempted)
        if attempted
        else None,
        "structured_rate": mean(r.get("provider_structured", 0) for r in attempted)
        if attempted
        else None,
        "abstention_accuracy": mean(row["matched_status"] for row in negative)
        if negative
        else None,
        "exact_source_set_accuracy": mean(row["source_set_match"] for row in rows),
        "latency": latency([row["latency_ms"] for row in rows]),
        "estimated_cost_upper_usd": estimate,
        "estimated_cost_upper_per_attempted_question_usd": estimate / len(attempted)
        if attempted
        else None,
    }


def profile(db, retriever, fixtures, references):
    stages, strategies, rerank_times = (
        defaultdict(list),
        defaultdict(list),
        defaultdict(list),
    )
    cold = None
    for label, question, _, expected, _ in fixtures:
        times = {}
        dense, sparse, fused = retriever.rankings(db, label, question, timings=times)
        if cold is None:
            cold = times
        else:
            for stage, value in times.items():
                stages[stage].append(value)
        variants = {"dense": dense, "sparse": sparse, "hybrid": fused}
        for n in (5, 10, 25):
            start = perf_counter()
            variants[f"rerank_{n}"] = retriever.rerank(fused, question, n)
            rerank_times[n].append((perf_counter() - start) * 1000)
        if expected:
            wanted = {
                identity
                for identity, (name, _) in references[label].items()
                if name in expected
            }
            for key, records in variants.items():
                ids = list(dict.fromkeys(row[0].document_id for row in records))
                strategies[key].append(scores(ids, wanted, 0, 5))
    quality = {key: aggregate(value) for key, value in strategies.items()}
    for entry in quality.values():
        entry.pop("latency_mean_ms")
    paired = {}
    if retriever.settings.embedding_model.startswith("ollama/"):
        questions = [row[1] for row in fixtures[:8]]
        for reused in (True, False):
            values = []
            for question in questions:
                if not reused:
                    retriever.embeddings.local_client.close()
                    retriever.embeddings.__dict__.pop("local_client")
                start = perf_counter()
                retriever.embeddings.encode([question])
                values.append((perf_counter() - start) * 1000)
            paired["pooled" if reused else "recreated_client"] = latency(values)
    return {
        "paired_embedding_ms": paired,
        "cases": len(fixtures),
        "scored_for_rank": len(strategies["dense"]),
        "embedding_model": retriever.embeddings.identity,
        "first_query_ms": cold,
        "warm_stages": {key: latency(value) for key, value in stages.items()},
        "rerank_only": {key: latency(val) for key, val in rerank_times.items()},
        "ranking_quality": quality,
    }


def run(provider):
    config = get_settings()
    settings = config.model_copy(
        update={
            "mode": "demo",
            "legacy_enabled": False,
            "redis_url": "",
            "openai_enabled": provider == "openai",
            "ollama_model": config.ollama_model if provider == "ollama" else "",
        }
    )
    if provider == "openai" and (
        not settings.openai_api_key
        or not settings.openai_api_key.get_secret_value()
        or settings.openai_model not in PRICES
        or not settings.openai_budget_usd
    ):
        return {
            "provider": provider,
            "status": "blocked_key_or_unpriced_configuration",
            "attempts": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "estimated_cost_upper_usd": 0.0,
        }
    if provider == "ollama" and not settings.ollama_model:
        return {"provider": provider, "status": "blocked_unconfigured_local_model"}
    retriever = Retriever(settings, synthetic_evaluation=provider == "openai")
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    smoke, evaluation = cases()
    output = {"provider": provider}
    try:
        if provider == "profile":
            start = perf_counter()
            retriever.embeddings.encode(["synthetic embedding readiness"])
            output["cold_first_embedding_ms"] = (perf_counter() - start) * 1000
        with sessions(engine).begin() as db:
            reference = build(
                db, smoke if provider == "openai" else evaluation, retriever
            )
            if provider == "profile":
                return {**output, **profile(db, retriever, evaluation, reference)}
            if provider == "openai":
                first = assess(db, retriever, smoke, reference)
                output["smoke"] = summarize(first, "openai_verified")
                if any(
                    row["mode"] != "openai_verified"
                    or not row["matched_status"]
                    or not row["source_set_match"]
                    or row["exact"] != row["cites"]
                    for row in first
                ):
                    return {
                        **output,
                        "status": "blocked_smoke_gate",
                        "usage": retriever.openai_quotes.usage(),
                    }
                reference = build(db, evaluation, retriever)
            rows = assess(db, retriever, evaluation, reference)
            output.update(
                status="completed",
                evaluation=summarize(rows, provider + "_verified"),
                cases=rows,
            )
            if provider == "openai":
                output["usage"] = retriever.openai_quotes.usage()
                if any(row.get("provider_attempts") == 0 for row in rows):
                    output["status"] = "budget_or_request_limits_reached"
            return output
    finally:
        retriever.close()
        engine.dispose()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "provider", choices=("profile", "extractive", "ollama", "openai")
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.provider)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {k: v for k, v in report.items() if k != "cases" or isinstance(v, int)},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
