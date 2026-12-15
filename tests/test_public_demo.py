from fastapi.testclient import TestClient

from src.api.public_demo import create_public_demo


def test_public_demo_scope_citations_and_read_only_review(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>Demo</html>", encoding="utf-8")
    app = create_public_demo(tmp_path)
    with TestClient(app, base_url="https://testserver") as client:
        assert client.get("/ready").status_code == 200
        assert client.get("/patients/demo-001").status_code == 200
        assert client.get("/api/v1/patients").status_code == 401
        assert client.get("/docs").status_code == 404
        assert (
            client.post(
                "/api/v1/auth/demo",
                json={},
                headers={"Origin": "https://elsewhere.invalid"},
            ).status_code
            == 403
        )

        login = client.post("/api/v1/auth/demo", json={})
        assert login.status_code == 200
        assert login.json()["user"]["role"] == "clinician"
        assert "Secure" in login.headers["Set-Cookie"]
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        setup = client.get("/api/v1/config", headers=headers).json()
        assert setup["answering"] == "extractive"
        charts = client.get("/api/v1/patients", headers=headers).json()["records"]
        assert {item["id"] for item in charts} == {"demo-001", "demo-002"}
        assert (
            client.get("/api/v1/patients/other-chart", headers=headers).status_code
            == 404
        )
        assert client.get("/api/v1/audit", headers=headers).status_code == 403

        def ask(question):
            return client.post(
                "/api/v1/chat",
                headers=headers,
                json={
                    "patient_id": "demo-001",
                    "messages": [{"role": "user", "content": question}],
                },
            )

        answer = ask("What potassium was recorded?")
        assert answer.status_code == 200
        evidence = answer.json()["citations"]
        assert len(evidence) == 2
        assert (
            client.get(
                "/api/v1/patients/demo-001/documents/" + evidence[0]["document_id"],
                headers=headers,
            ).status_code
            == 200
        )
        assert not ask("What hemoglobin was recorded?").json()["citations"]
        assert ask("Arbitrary input").status_code == 422

        reports = client.get("/api/v1/workflows", headers=headers).json()
        assert {item["status"] for item in reports} == {"pending_review", "rejected"}
        reviewed = next(item for item in reports if item["status"] == "rejected")
        path = "/api/v1/patients/demo-001/workflows/" + reviewed["id"]
        result = client.get(path, headers=headers).json()
        assert result["report"]["findings"][0]["code"] == "conflicting_laboratory"
        assert result["reviews"][0]["decision"] == "rejected"
        assert (
            client.post(path + "/review", json={}, headers=headers).status_code == 403
        )
        assert (
            client.post(
                "/api/v1/patients/demo-001/documents",
                files={"file": ("local.txt", b"text")},
                headers=headers,
            ).status_code
            == 403
        )
        assert (
            client.post("/api/v1/patients", json={}, headers=headers).status_code == 403
        )
