import json
from types import SimpleNamespace

import httpx
from groq import APIConnectionError, APIStatusError

from src.platform_v2.db import Document, Patient, sessions
from src.platform_v2.documents import extract, index_document
from src.platform_v2.groq_provider import GroqClinicalAnswerer
from src.platform_v2.retrieval import Retriever
from src.platform_v2.schemas import Evidence
from src.platform_v2.settings import Settings


def evidence(snippet="2025-06-01 Lab: Potassium | 4.2 | mmol/L", document_id="doc-1"):
    return Evidence(
        id="chunk-1",
        document_id=document_id,
        document="demo-labs.txt",
        version=1,
        page=1,
        section="Laboratory",
        start=0,
        end=len(snippet),
        snippet=snippet,
    )


def fake_client(responder):
    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=responder)),
        close=lambda: None,
    )


def chat_response(payload: dict, prompt_tokens=90, completion_tokens=24):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload)))],
        usage=SimpleNamespace(
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens
        ),
    )


def test_groq_grounded_answer_remaps_reordered_citations():
    def respond(**kwargs):
        assert kwargs["model"] == "openai/gpt-oss-120b"
        assert kwargs["response_format"]["type"] == "json_schema"
        assert kwargs["response_format"]["json_schema"]["strict"] is True
        return chat_response(
            {
                "order": [2, 1],
                "cited_positions": [1, 2],
                "answer": "Two same-day potassium results conflict: 4.7 mmol/L [2] and 4.2 mmol/L [1].",
            }
        )

    settings = Settings(groq_enabled=True, groq_api_key="unit-test-key")
    answerer = GroqClinicalAnswerer(settings, client=fake_client(respond))
    items = [
        evidence("2025-06-01 Lab: Potassium | 4.2 | mmol/L"),
        evidence("2025-06-01 Lab: Potassium | 4.7 | mmol/L", document_id="doc-2"),
    ]
    metrics = {}
    result = answerer("What potassium was recorded?", items, metrics)
    assert result is not None
    reordered, text = result
    assert reordered == [items[1], items[0]]
    assert "4.7 mmol/L [1]" in text and "4.2 mmol/L [2]" in text
    assert metrics["structured"] == 1
    assert metrics["input_tokens"] == 90 and metrics["output_tokens"] == 24


def test_groq_rejects_ungrounded_numbers_invalid_citations_and_advice():
    settings = Settings(groq_enabled=True, groq_api_key="unit-test-key")
    items = [evidence("2025-06-01 Lab: Potassium | 4.2 | mmol/L")]

    bad_number = fake_client(
        lambda **_kw: chat_response(
            {
                "order": [1],
                "cited_positions": [1],
                "answer": "Potassium was 9.9 mmol/L [1].",
            }
        )
    )
    assert (
        GroqClinicalAnswerer(
            settings, client=fake_client(bad_number.chat.completions.create)
        )("What potassium was recorded?", items, {})
        is None
    )

    bad_marker = fake_client(
        lambda **_kw: chat_response(
            {
                "order": [1],
                "cited_positions": [1],
                "answer": "Potassium was 4.2 mmol/L [2].",
            }
        )
    )
    assert (
        GroqClinicalAnswerer(settings, client=bad_marker)(
            "What potassium was recorded?", items, {}
        )
        is None
    )

    advice = fake_client(
        lambda **_kw: chat_response(
            {
                "order": [1],
                "cited_positions": [1],
                "answer": "Potassium was 4.2 mmol/L [1]; we should prescribe supplementation.",
            }
        )
    )
    assert (
        GroqClinicalAnswerer(settings, client=advice)(
            "What potassium was recorded?", items, {}
        )
        is None
    )


def test_groq_retries_transient_error_handles_timeout_and_enforces_rate_cap(
    monkeypatch,
):
    monkeypatch.setattr("src.platform_v2.groq_provider.sleep", lambda _: None)
    calls = 0

    def flaky(**_kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            req = httpx.Request(
                "POST", "https://api.groq.com/openai/v1/chat/completions"
            )
            resp = httpx.Response(429, request=req)
            raise APIStatusError("rate limited", response=resp, body=None)
        return chat_response(
            {
                "order": [1],
                "cited_positions": [1],
                "answer": "Potassium was 4.2 mmol/L [1].",
            }
        )

    settings = Settings(
        groq_enabled=True,
        groq_api_key="unit-test-key",
        groq_retries=1,
        groq_max_requests_per_minute=5,
        groq_max_requests_per_session=2,
        groq_max_requests_per_ip_hour=3,
        groq_max_daily_requests=10,
    )
    answerer = GroqClinicalAnswerer(settings, client=fake_client(flaky))
    metrics = {}
    assert (
        answerer(
            "What potassium was recorded?",
            [evidence()],
            metrics,
            session_key="s1",
            ip_key="203.0.113.5",
        )
        is not None
    )
    assert metrics["attempts"] == 2
    # Session s1 hit per-session cap of 2
    blocked_metrics = {}
    assert (
        answerer(
            "What potassium was recorded?",
            [evidence()],
            blocked_metrics,
            session_key="s1",
            ip_key="203.0.113.5",
        )
        is None
    )
    assert blocked_metrics.get("rate_limited") == 1
    # Session s2 from the same IP gets 1 call (total 3 for IP), then IP cap blocks s3
    assert (
        answerer(
            "What potassium was recorded?",
            [evidence()],
            {},
            session_key="s2",
            ip_key="203.0.113.5",
        )
        is not None
    )
    ip_blocked = {}
    assert (
        answerer(
            "What potassium was recorded?",
            [evidence()],
            ip_blocked,
            session_key="s3",
            ip_key="203.0.113.5",
        )
        is None
    )
    assert ip_blocked.get("rate_limited") == 1

    def timed_out(**_kwargs):
        req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        raise APIConnectionError(message="timed out", request=req)

    timeout_answerer = GroqClinicalAnswerer(settings, client=fake_client(timed_out))
    t_metrics = {}
    assert (
        timeout_answerer("What potassium was recorded?", [evidence()], t_metrics)
        is None
    )
    assert t_metrics["attempts"] == 2


def test_retriever_uses_groq_and_abstains_without_calling_model(engine):
    calls = 0

    def respond(**_kwargs):
        nonlocal calls
        calls += 1
        return chat_response(
            {
                "order": [1],
                "cited_positions": [1],
                "answer": "Recorded potassium is 4.2 mmol/L [1].",
            },
            prompt_tokens=40,
            completion_tokens=12,
        )

    settings = Settings(groq_enabled=True, groq_api_key="unit-test-key")
    retriever = Retriever(
        settings,
        groq_answerer=GroqClinicalAnswerer(settings, client=fake_client(respond)),
    )
    with sessions(engine).begin() as db:
        db.add(Patient(id="p1", label="Chart P1"))
        db.flush()
        raw = b"Laboratory:\n2025-06-01 Lab: Potassium | 4.2 | mmol/L"
        name, kind, pages, resources = extract("labs.txt", raw, "p1", settings)
        doc = Document(
            patient_id="p1",
            name=name,
            kind=kind,
            pages=pages,
            resources=resources,
            digest="abc",
            version=1,
        )
        db.add(doc)
        db.flush()
        index_document(db, doc, retriever.embeddings, settings)

    with sessions(engine)() as db:
        answered = retriever.answer(
            db, "p1", "What potassium was recorded?", 5, None, "u1"
        )
        assert answered.status == "answered"
        assert answered.mode == "groq_verified"
        assert "4.2 mmol/L [1]" in answered.llm_response
        assert calls == 1

        abstained = retriever.answer(
            db, "p1", "What was the troponin result?", 5, None, "u1"
        )
        assert abstained.status == "insufficient_evidence"
        assert calls == 1
