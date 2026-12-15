import pytest
from fastapi.testclient import TestClient

from src.api.public_demo import _load_public_settings, create_public_demo
from src.platform_v2.settings import Settings


def _setup_static(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>Demo</html>", encoding="utf-8")


def test_load_public_settings_preserves_secret_str(monkeypatch):
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://example.onrender.com")
    loaded = _load_public_settings()
    assert loaded.jwt_secret.get_secret_value()
    assert loaded.secure_cookie is True
    assert "https://example.onrender.com" in loaded.allowed_origins


def test_public_demo_requires_postgresql_unless_test_override(tmp_path):
    _setup_static(tmp_path)
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        create_public_demo(
            tmp_path, Settings(database_url="sqlite:///./unused.sqlite3")
        )


def test_public_demo_isolated_interactive_workspaces_and_workflows(tmp_path):
    _setup_static(tmp_path)
    settings = Settings(
        database_url=f"sqlite:///{(tmp_path / 'demo.sqlite3').as_posix()}",
        public_demo=True,
        secure_cookie=True,
    )
    app = create_public_demo(tmp_path, settings, allow_sqlite_for_tests=True)
    with (
        TestClient(app, base_url="https://testserver") as visitor_a,
        TestClient(app, base_url="https://testserver") as visitor_b,
    ):
        assert visitor_a.get("/ready").status_code == 200
        assert visitor_a.get("/api/v1/auth/mode").json()["public_demo"] is True
        assert visitor_a.get("/api/v1/patients").status_code == 401
        assert visitor_a.get("/docs").status_code == 404
        assert (
            visitor_a.post(
                "/api/v1/auth/demo",
                json={},
                headers={"Origin": "https://elsewhere.invalid"},
            ).status_code
            == 403
        )

        login_a = visitor_a.post("/api/v1/auth/demo", json={})
        login_b = visitor_b.post("/api/v1/auth/demo", json={})
        assert login_a.status_code == 200 and login_b.status_code == 200
        assert login_a.json()["user"]["demo_workspace"] is True
        assert "Secure" in login_a.headers["Set-Cookie"]

        headers_a = {"Authorization": "Bearer " + login_a.json()["access_token"]}
        headers_b = {"Authorization": "Bearer " + login_b.json()["access_token"]}

        charts_a = visitor_a.get("/api/v1/patients", headers=headers_a).json()[
            "records"
        ]
        charts_b = visitor_b.get("/api/v1/patients", headers=headers_b).json()[
            "records"
        ]
        assert len(charts_a) == 10 and len(charts_b) == 10
        ids_a = {item["id"] for item in charts_a}
        ids_b = {item["id"] for item in charts_b}
        assert ids_a.isdisjoint(ids_b)

        chart_01_a = next(
            item["id"] for item in charts_a if item["id"].endswith("demo-001")
        )
        chart_07_a = next(
            item["id"] for item in charts_a if item["id"].endswith("demo-007")
        )

        # Isolation check: Visitor B cannot read Visitor A's chart
        assert (
            visitor_b.get(
                f"/api/v1/patients/{chart_01_a}", headers=headers_b
            ).status_code
            == 404
        )
        # Admin endpoints remain forbidden for demo visitors
        assert (
            visitor_a.post(
                "/api/v1/users",
                json={
                    "username": "bad",
                    "password": "VeryLongPassword123",
                    "role": "admin",
                },
                headers=headers_a,
            ).status_code
            == 403
        )
        # Workspace-scoped audit log and evaluation are accessible
        audit_rows = visitor_a.get("/api/v1/audit", headers=headers_a).json()
        assert all(row["actor"] == login_a.json()["user"]["id"] for row in audit_rows)

        # Free-form clinical questions work (no preset restriction) + abstention works
        q1 = visitor_a.post(
            "/api/v1/chat",
            headers=headers_a,
            json={
                "patient_id": chart_01_a,
                "messages": [
                    {
                        "role": "user",
                        "content": "What potassium values were recorded for this chart?",
                    }
                ],
            },
        )
        assert q1.status_code == 200
        assert q1.json()["status"] == "answered"
        assert len(q1.json()["citations"]) == 2

        q_missing = visitor_a.post(
            "/api/v1/chat",
            headers=headers_a,
            json={
                "patient_id": chart_01_a,
                "messages": [
                    {"role": "user", "content": "What was the troponin result?"}
                ],
            },
        )
        assert q_missing.status_code == 200
        assert q_missing.json()["status"] == "insufficient_evidence"

        # Interactive create chart + bundled synthetic document ingestion + arbitrary upload rejection
        created_chart = visitor_a.post(
            "/api/v1/patients",
            json={"id": "custom-01", "label": "Custom Synthetic Chart"},
            headers=headers_a,
        )
        assert created_chart.status_code == 201
        custom_id = created_chart.json()["id"]

        arbitrary = visitor_a.post(
            f"/api/v1/patients/{custom_id}/documents",
            files={
                "file": ("arbitrary.txt", b"Real patient PHI should not be allowed")
            },
            headers=headers_a,
        )
        assert arbitrary.status_code == 422

        samples = visitor_a.get("/api/v1/demo/samples", headers=headers_a).json()[
            "samples"
        ]
        assert len(samples) == 5
        ingested = visitor_a.post(
            f"/api/v1/patients/{custom_id}/documents/sample",
            json={"sample_id": "potassium-conflict-txt"},
            headers=headers_a,
        )
        assert ingested.status_code == 201
        doc_id = ingested.json()["id"]

        # Execute real LangGraph validation + submit interactive review decision
        run = visitor_a.post(
            f"/api/v1/patients/{custom_id}/workflows",
            json={"document_id": doc_id, "request_key": "demo-run-1"},
            headers=headers_a,
        )
        assert run.status_code == 201
        run_data = run.json()
        assert run_data["status"] == "pending_review"
        assert run_data["report"]["findings"][0]["code"] == "conflicting_laboratory"

        review = visitor_a.post(
            f"/api/v1/patients/{custom_id}/workflows/{run_data['id']}/review",
            json={
                "decision": "rejected",
                "notes": "Interactive reviewer rejected conflicting potassium.",
            },
            headers=headers_a,
        )
        assert review.status_code == 200
        assert review.json()["status"] == "rejected"

        # Visitor B's pending queue is untouched
        b_pending = visitor_b.get(
            "/api/v1/workflows?pending_only=true", headers=headers_b
        ).json()
        assert len(b_pending) == 4

        # FHIR R4 export works on demo-007
        docs_07 = visitor_a.get(
            f"/api/v1/patients/{chart_07_a}/documents", headers=headers_a
        ).json()
        fhir_export = visitor_a.get(
            f"/api/v1/patients/{chart_07_a}/documents/{docs_07[0]['id']}/fhir",
            headers=headers_a,
        )
        assert fhir_export.status_code == 200
        assert fhir_export.json()["resourceType"] == "Bundle"

        # Rotating spoofed X-Forwarded-For prefixes cannot bypass the per-IP demo workspace limit
        statuses = [
            visitor_a.post(
                "/api/v1/auth/demo",
                json={},
                headers={"X-Forwarded-For": f"198.51.100.{i}, 203.0.113.50, 10.0.0.1"},
            ).status_code
            for i in range(1, 8)
        ]
        assert 429 in statuses
