import math

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import select, type_coerce
from sqlalchemy.dialects import postgresql

from src.platform_v2.db import VECTOR_SIZE, Chunk
from src.platform_v2.retrieval import Embeddings, Retriever, ollama_quotes
from src.platform_v2.settings import Settings


def test_embedding_dimension_repeatability_and_normalization():
    model = Embeddings(Settings())
    first, second = model.encode(["Potassium and sodium", "Potassium and sodium"])
    assert len(first) == VECTOR_SIZE
    assert first == second
    assert math.isclose(math.sqrt(sum(item * item for item in first)), 1)


def test_postgresql_dialect_compiles_vector_operator():
    distance = type_coerce(Chunk.embedding, VECTOR(VECTOR_SIZE)).cosine_distance(
        [0.0] * VECTOR_SIZE
    )
    query = str(
        select(Chunk.id).order_by(distance).compile(dialect=postgresql.dialect())
    )
    assert "<=>" in query and "json" not in query.lower()


def test_retriever_safely_handles_empty_evidence(engine):
    from src.platform_v2.db import sessions

    with sessions(engine)() as db:
        assert Retriever(Settings()).retrieve(db, "nonexistent", "potassium") == []


def test_ollama_rejects_unverified_quotes(monkeypatch):
    import httpx

    from src.platform_v2.schemas import Evidence

    real_client = httpx.Client
    citation = Evidence(
        id="x",
        document_id=None,
        document="Demo",
        version=1,
        page=1,
        section="Lab",
        start=0,
        end=9,
        snippet="Sodium 10",
    )

    def response(request):
        return httpx.Response(
            200,
            request=request,
            json={
                "message": {"content": '{"order":[2]}'},
            },
        )

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: real_client(**kwargs, transport=httpx.MockTransport(response)),
    )
    assert ollama_quotes("synthetic-test-model", "sodium", [citation]) == []


def test_ollama_host_gateway_and_unreachable_provider(monkeypatch):
    import httpx

    requests = []
    real_client = httpx.Client

    def unavailable(request):
        requests.append(str(request.url))
        raise httpx.ConnectError("offline in test", request=request)

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: real_client(
            **kwargs, transport=httpx.MockTransport(unavailable)
        ),
    )
    settings = Settings(ollama_host="host.docker.internal")
    embeddings = Embeddings(settings)
    try:
        assert (
            str(embeddings.local_client.base_url) == "http://host.docker.internal:11434"
        )
    finally:
        embeddings.close()
    assert (
        ollama_quotes(
            "smollm2:135m",
            "synthetic question",
            [],
            host=settings.ollama_host,
            local_only=True,
        )
        == []
    )
    assert not requests
    assert (
        ollama_quotes(
            "smollm2:135m", "synthetic question", [], host=settings.ollama_host
        )
        == []
    )
    assert requests == ["http://host.docker.internal:11434/api/chat"]


def test_legacy_lookup_uses_persisted_subject_mapping(engine, monkeypatch):
    from src.platform_v2.db import Patient, sessions

    settings = Settings().model_copy(update={"legacy_enabled": True})
    retriever = Retriever(settings)
    calls = []
    monkeypatch.setattr(
        retriever, "legacy", lambda _db, subject, *_: calls.append(subject) or []
    )
    with sessions(engine).begin() as db:
        db.add_all(
            [
                Patient(id="unlinked", label="Unlinked chart"),
                Patient(id="linked", label="Linked chart", legacy_subject_id=25),
            ]
        )
        db.flush()
        assert retriever.retrieve(db, "unlinked", "potassium") == []
        assert calls == []
        assert retriever.retrieve(db, "linked", "potassium") == []
        assert calls == [25]


def test_legacy_encoder_uses_local_cached_model_and_checks_dimension(monkeypatch):
    import sys
    from types import SimpleNamespace

    calls = []

    def model(name, **options):
        calls.append((name, options))
        return SimpleNamespace(get_sentence_embedding_dimension=lambda: 768)

    monkeypatch.setitem(
        sys.modules, "sentence_transformers", SimpleNamespace(SentenceTransformer=model)
    )
    retriever = Retriever(Settings())
    assert retriever.legacy_model is retriever.legacy_model
    assert calls == [
        (
            "NeuML/bioclinical-modernbert-base-embeddings",
            {
                "device": "cpu",
                "local_files_only": True,
                "trust_remote_code": False,
            },
        )
    ]
