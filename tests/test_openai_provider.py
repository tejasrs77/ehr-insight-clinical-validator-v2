import json
from types import SimpleNamespace

import httpx2
from openai import OpenAI

from src.platform_v2.demo_fixtures import approved_demo_request
from src.platform_v2.openai_provider import OpenAIQuotes
from src.platform_v2.schemas import Evidence
from src.platform_v2.settings import Settings


def evidence(snippet="Lab: Potassium | 4.2 | mmol/L", document_id="synthetic"):
    return Evidence(
        id="fixture",
        document_id=document_id,
        document="synthetic",
        version=1,
        page=1,
        start=0,
        end=len(snippet),
        snippet=snippet,
        section="Lab",
    )


def sdk(call):
    return OpenAI(
        api_key="unit-test-only",
        max_retries=0,
        http_client=httpx2.Client(transport=httpx2.MockTransport(call)),
    )


def response(request, order):
    return httpx2.Response(
        200,
        request=request,
        json={
            "id": "unit-test",
            "object": "response",
            "status": "completed",
            "model": "gpt-6-luna",
            "usage": {"input_tokens": 100, "output_tokens": 8, "total_tokens": 108},
            "output": [
                {
                    "type": "message",
                    "role": "assistant",
                    "id": "unit-message",
                    "status": "completed",
                    "content": [
                        {
                            "type": "output_text",
                            "text": json.dumps({"order": order}),
                            "annotations": [],
                        }
                    ],
                }
            ],
        },
    )


def test_responses_sdk_verifies_reordered_evidence_without_chart_metadata():
    def call(request):
        body = json.loads(request.content)
        assert request.url.path == "/v1/responses"
        assert body["store"] is False and body["service_tier"] == "default"
        fmt = body["text"]["format"]
        assert fmt["strict"] is True
        order = fmt["schema"]["properties"]["order"]
        assert order["minItems"] == order["maxItems"] == 2
        assert order["items"]["enum"] == [1, 2]
        assert set(json.loads(body["input"])) == {"question", "quotes"}
        assert "fixture" not in body["input"]
        return response(request, [2, 1])

    provider = OpenAIQuotes(Settings(openai_api_key="unit-test-only"), sdk(call))
    items = [evidence(), evidence("Lab: Potassium | 5.2 | mmol/L")]
    metrics = {}
    try:
        assert provider("What potassium was recorded?", items, metrics) == items[::-1]
        assert metrics["structured"] == 1 and metrics["input_tokens"] == 100
        assert 0 < provider.usage()["estimated_cost_upper_usd"] < 1
    finally:
        provider.close()


def test_retry_reservation_prevents_spending_through_unreconciled_errors(monkeypatch):
    monkeypatch.setattr("src.platform_v2.openai_provider.sleep", lambda _: None)

    def call(request):
        return httpx2.Response(
            429, request=request, json={"error": {"message": "simulated rate limit"}}
        )

    provider = OpenAIQuotes(
        Settings(openai_api_key="unit-test-only", openai_budget_usd=".30"), sdk(call)
    )
    try:
        assert provider("Question", [evidence()], {}) == []
        assert provider("Question", [evidence()], {}) == []
        usage = provider.usage()
        assert usage["attempts"] == 1 and 0.26 < usage["budget_committed_usd"] <= 0.30
    finally:
        provider.close()


def test_invalid_order_keeps_conflicts_and_unknown_token_usage_halts():
    class Responses:
        def create(self, **kwargs):
            return SimpleNamespace(usage=None)

    provider = OpenAIQuotes(
        Settings(openai_api_key="unit-test-only"),
        SimpleNamespace(responses=Responses()),
    )
    assert provider("Question", [evidence()], {}) == []
    assert provider("Question", [evidence()], {}) == []
    assert provider.usage()["attempts"] == 1

    client = sdk(lambda request: response(request, [1]))
    provider = OpenAIQuotes(Settings(openai_api_key="unit-test-only"), client)
    try:
        assert (
            provider("Question", [evidence(), evidence("Conflicting result")], {}) == []
        )
    finally:
        provider.close()


def test_runtime_egress_requires_fixed_question_and_fixed_quote():
    question = "What potassium was recorded?"
    quote = evidence("2025-06-01 Lab: Potassium | 4.2 | mmol/L")
    assert approved_demo_request("demo-001", question, [quote])
    assert not approved_demo_request("other-chart", question, [quote])
    assert not approved_demo_request(
        "demo-001", question + " Additional context.", [quote]
    )
    assert not approved_demo_request("demo-001", question, [quote, evidence()])
    provider = OpenAIQuotes(Settings(openai_api_key="unit-test-only"))
    assert provider(question, [evidence(document_id=None)], {}) == []
    assert provider.usage()["attempts"] == 0
