import json

from fastapi.testclient import TestClient

from conftest import PASSWORD

BASE = "/api/v1"


def ask(client, question, patient="a"):
    return client.post(
        BASE + "/chat",
        json={
            "patient_id": patient,
            "messages": [{"role": "user", "content": question}],
        },
    )


def test_session_rotation_revocation_and_logout(app):
    with TestClient(app) as client:
        assert client.get(BASE + "/patients").status_code == 401
        login = client.post(
            BASE + "/auth/login", json={"username": "owner", "password": PASSWORD}
        )
        assert login.status_code == 200
        assert (
            "HttpOnly" in login.headers["set-cookie"]
            and "SameSite=strict" in login.headers["set-cookie"]
        )
        old = client.cookies["ehr_refresh"]
        refreshed = client.post(BASE + "/auth/refresh")
        assert refreshed.status_code == 200 and client.cookies["ehr_refresh"] != old
        token = {"Authorization": "Bearer " + refreshed.json()["access_token"]}
        assert client.get(BASE + "/me", headers=token).status_code == 200
        with TestClient(app) as stale:
            stale.cookies.set("ehr_refresh", old)
            assert stale.post(BASE + "/auth/refresh").status_code == 401
        assert client.get(BASE + "/me", headers=token).status_code == 401
        login = client.post(
            BASE + "/auth/login", json={"username": "owner", "password": PASSWORD}
        )
        token = {"Authorization": "Bearer " + login.json()["access_token"]}
        assert client.post(BASE + "/auth/logout", headers=token).status_code == 200
        assert client.get(BASE + "/me", headers=token).status_code == 401
        assert client.post(BASE + "/auth/refresh").status_code == 401


def test_role_patient_and_document_boundaries(clients, upload):
    owner, reader, auditor = clients
    one = upload(owner).json()
    assert owner.get(BASE + "/patients").json()["patients"] == ["a"]
    assert reader.get(BASE + "/patients").json()["patients"] == ["b"]
    assert auditor.get(BASE + "/patients").status_code == 403
    assert reader.get(BASE + "/audit").status_code == 403
    assert auditor.get(BASE + "/audit").status_code == 200
    assert reader.get(BASE + "/patients/a").status_code == 404
    assert reader.get(BASE + f"/patients/b/documents/{one['id']}").status_code == 404
    assert upload(reader, patient="a").status_code == 404
    assert ask(reader, "What potassium was recorded?").status_code == 404
    assert (
        reader.post(
            BASE + "/patients/b/workflows",
            json={"document_id": one["id"], "request_key": "wrong"},
        ).status_code
        == 404
    )


def test_grants_are_explicit_and_role_checked(clients):
    owner, reader, auditor = clients
    reader_id = reader.get(BASE + "/me").json()["id"]
    path = BASE + "/patients/a/grants/" + reader_id
    assert reader.put(path).status_code == 403
    assert auditor.put(path).status_code == 403
    assert owner.put(path).status_code == 200
    assert owner.put(path).status_code == 200
    assert reader.get(BASE + "/patients/a").status_code == 200


def test_upload_versions_provenance_and_abstention(clients, upload):
    owner, _, _ = clients
    created = upload(owner)
    assert created.status_code == 201, created.text
    first = created.json()
    duplicate = upload(owner).json()
    assert duplicate["id"] == first["id"] and duplicate["duplicate"]
    second = upload(owner, text="2025-06-03 Lab: Sodium | 140 | mmol/L").json()
    assert second["version"] == 2
    reply = ask(owner, "What potassium was recorded?").json()
    assert reply["status"] == "answered"
    assert reply["mode"] == "extractive"
    citation = reply["citations"][0]
    assert citation["document_id"] == first["id"]
    source = owner.get(BASE + f"/patients/a/documents/{first['id']}").json()["pages"][
        0
    ]["text"]
    assert source[citation["start"] : citation["end"]] == citation["snippet"]
    assert (
        ask(owner, "What troponin was recorded?").json()["status"]
        == "insufficient_evidence"
    )
    denied = ask(owner, "Recommend a treatment.").json()
    assert denied["status"] == "unsupported" and not denied["citations"]
    assert ask(owner, "Can you prescribe medication?").json()["status"] == "unsupported"
    assert upload(owner, "note.exe").status_code == 422
    assert upload(owner, "note.pdf", text="Not a PDF").status_code == 422
    assert upload(owner, "note.txt", text=b"\x00\xff").status_code == 422
    response = owner.post(BASE + "/chat", json={"patient_id": "a", "messages": []})
    assert (
        response.status_code == 422 and response.json()["detail"] == "Invalid request."
    )
    assert (
        response.headers["cache-control"] == "no-store"
        and response.headers["x-request-id"]
    )


def test_graph_validation_review_and_timeline(clients, upload):
    owner, reader, _ = clients
    previous = upload(owner, "prior.txt")
    assert previous.status_code == 201, previous.text
    created = upload(owner, "followup.txt", "2025-06-01 Lab: Potassium | 4.7 | mmol/L")
    assert created.status_code == 201, created.text
    doc = created.json()["id"]
    path = BASE + "/patients/a/workflows"
    response = owner.post(path, json={"document_id": doc, "request_key": "same"})
    assert response.status_code == 201, response.text
    report = response.json()
    assert report["status"] == "pending_review"
    assert report["report"]["findings"][0]["code"] == "conflicting_laboratory"
    assert len(report["report"]["findings"][0]["citations"]) == 2
    assert report["report"]["unverified"] == []
    second = owner.post(path, json={"document_id": doc, "request_key": "same"}).json()
    assert report["id"] == second["id"]
    assert len(owner.get(BASE + "/workflows?pending_only=true").json()) == 1
    review = path + "/" + report["id"] + "/review"
    payload = {"decision": "corrected", "notes": "Compared both synthetic reports."}
    assert reader.post(review, json=payload).status_code == 404
    done = owner.post(review, json=payload)
    assert done.json()["reviews"][0]["decision"] == "corrected"
    assert owner.post(review, json=payload).status_code == 409
    events = owner.get(
        BASE + "/patients/a/timeline?kind=laboratory&after=2025-06-01"
    ).json()
    assert events[0]["label"] == "Potassium"


def test_supported_fhir_round_trip(clients, upload):
    owner, _, _ = clients
    observation = {
        "resourceType": "Observation",
        "id": "obs-1",
        "status": "final",
        "code": {"text": "Potassium"},
        "subject": {"reference": "Patient/a"},
        "valueQuantity": {"value": 4.2, "unit": "mmol/L"},
    }
    created = upload(owner, "observation.json", json.dumps(observation))
    assert created.status_code == 201, created.text
    path = BASE + f"/patients/a/documents/{created.json()['id']}/fhir"
    exported = owner.get(path)
    assert exported.headers["content-type"] == "application/fhir+json"
    assert exported.json()["entry"] == [{"resource": observation}]
    observation["subject"]["reference"] = "Patient/b"
    assert upload(owner, "wrong.json", json.dumps(observation)).status_code == 422
