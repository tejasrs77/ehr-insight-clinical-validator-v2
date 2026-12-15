from evaluation.challenges import cases
from scripts import release_evaluation
from src.platform_v2.settings import Settings


def test_evaluation_sets_have_fixed_sizes_and_distinct_cases():
    smoke, timed = cases()
    assert (len(smoke), len(timed)) == (6, 30)
    assert len({row[0] for row in smoke + timed}) == 36


def test_unverified_model_stops_after_six_smoke_questions(monkeypatch):
    settings = Settings(openai_api_key="unit-test-only")
    monkeypatch.setattr(release_evaluation, "get_settings", lambda: settings)
    requests = []

    def reject(_self, question, citations, metrics):
        requests.append(question)
        metrics.update(attempts=1, structured=1)
        return []

    monkeypatch.setattr("src.platform_v2.retrieval.OpenAIQuotes.__call__", reject)
    result = release_evaluation.run("openai")
    assert result["status"] == "blocked_smoke_gate"
    assert len(requests) == 6 and "evaluation" not in result
