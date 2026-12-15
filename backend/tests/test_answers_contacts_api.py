import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def job_id(client: TestClient) -> int:
    response = client.post("/api/jobs", json={"url": "https://example.com/job/1"})
    value: int = response.json()["id"]
    return value


# Answers


def test_question_and_answer_flow(client: TestClient, job_id: int) -> None:
    created = client.post(f"/api/jobs/{job_id}/answers", json={"question": "Used Kubernetes?"})
    assert created.status_code == 201
    question = created.json()
    assert question["answer"] is None
    assert question["answered_at"] is None

    answered = client.patch(f"/api/answers/{question['id']}", json={"answer": "Yes, at work."})
    assert answered.status_code == 200
    assert answered.json()["answer"] == "Yes, at work."
    assert answered.json()["answered_at"] is not None

    listed = client.get(f"/api/jobs/{job_id}/answers").json()
    assert [a["id"] for a in listed] == [question["id"]]


def test_answer_validation_and_404(client: TestClient, job_id: int) -> None:
    assert client.post(f"/api/jobs/{job_id}/answers", json={"question": ""}).status_code == 422
    assert client.post("/api/jobs/999/answers", json={"question": "Q?"}).status_code == 404
    assert client.patch("/api/answers/999", json={"answer": "A"}).status_code == 404
    q = client.post(f"/api/jobs/{job_id}/answers", json={"question": "Q?"}).json()
    assert client.patch(f"/api/answers/{q['id']}", json={"answer": ""}).status_code == 422


# Contacts


def test_add_list_delete_contacts(client: TestClient, job_id: int) -> None:
    hr = client.post(
        f"/api/jobs/{job_id}/contacts",
        json={
            "kind": "hr_email",
            "name": "Jane Doe",
            "email": "jane@example.com",
            "verified": True,
        },
    )
    assert hr.status_code == 201
    li = client.post(
        f"/api/jobs/{job_id}/contacts",
        json={
            "kind": "linkedin",
            "name": "Max Muster",
            "title": "ML Lead",
            "linkedin_url": "https://www.linkedin.com/in/example",
            "reason": "Leads the speech team named in the JD.",
            "source_url": "https://example.com/team",
        },
    )
    assert li.status_code == 201

    listed = client.get(f"/api/jobs/{job_id}/contacts").json()
    assert [c["kind"] for c in listed] == ["hr_email", "linkedin"]

    assert client.delete(f"/api/contacts/{hr.json()['id']}").status_code == 204
    assert len(client.get(f"/api/jobs/{job_id}/contacts").json()) == 1
    assert client.delete(f"/api/contacts/{hr.json()['id']}").status_code == 404


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "hr_email"},
        {"kind": "linkedin", "email": "x@example.com"},
        {"kind": "phone", "email": "x@example.com"},
    ],
)
def test_contact_validation(client: TestClient, job_id: int, payload: dict[str, str]) -> None:
    assert client.post(f"/api/jobs/{job_id}/contacts", json=payload).status_code == 422


def test_contacts_for_missing_job(client: TestClient) -> None:
    assert client.get("/api/jobs/999/contacts").status_code == 404
