from __future__ import annotations

from datetime import UTC, datetime, timedelta

import jwt
from fastapi.testclient import TestClient

from tests.test_event_controller import admin_auth_headers, event_payload, professor_auth_headers
from tests.test_subscription_controller import register_ana

CERTIFICATE_FIELDS = {"has_certificate": True, "workload_minutes": 4, "hours_group": "group_1"}


def _iso(moment: datetime) -> str:
    return moment.replace(tzinfo=None).isoformat()


def create_event(client: TestClient, headers: dict[str, str], **fields: object) -> dict:
    """Evento com certificado que ja terminou (comecou ha 3 h e acabou ha 1 h)."""
    now = datetime.now(UTC)
    payload = {
        **event_payload(),
        **CERTIFICATE_FIELDS,
        "event_datetime": _iso(now - timedelta(hours=3)),
        "event_end_datetime": _iso(now - timedelta(hours=1)),
        **fields,
    }
    response = client.post("/events", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def subscribe(client: TestClient, headers: dict[str, str], event_id: int) -> None:
    assert client.post(f"/events/{event_id}/subscription", headers=headers).status_code == 201


def ana_id(headers: dict[str, str]) -> int:
    token = headers["Authorization"].removeprefix("Bearer ")
    return int(jwt.decode(token, options={"verify_signature": False})["sub"])


def issue(client: TestClient, headers: dict[str, str], event_id: int):  # noqa: ANN201
    return client.post(f"/events/{event_id}/certificates", headers=headers)


# --- lancamento --------------------------------------------------------------


def test_issue_creates_certificate_for_subscribed_student(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])

    response = issue(client, professor, event["id"])

    assert response.status_code == 201
    assert response.json() == {"issued": 1, "already_issued": 0, "not_eligible": 0}


def test_issue_twice_does_not_duplicate_certificates(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])
    issue(client, professor, event["id"])

    response = issue(client, professor, event["id"])

    assert response.json() == {"issued": 0, "already_issued": 1, "not_eligible": 0}
    listed = client.get(f"/events/{event['id']}/certificates", headers=professor).json()
    assert len(listed) == 1


def test_issue_skips_students_without_confirmed_attendance(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor, attendance_mode="professor")
    subscribe(client, ana, event["id"])

    first = issue(client, professor, event["id"])
    assert first.json() == {"issued": 0, "already_issued": 0, "not_eligible": 1}
    assert client.get("/certificates/me", headers=ana).json() == []

    # Confirmando a presenca depois, o proximo lancamento ja inclui o aluno.
    confirm = client.put(
        f"/events/{event['id']}/participants/{ana_id(ana)}/attendance",
        json={"present": True},
        headers=professor,
    )
    assert confirm.status_code == 200
    second = issue(client, professor, event["id"])
    assert second.json() == {"issued": 1, "already_issued": 0, "not_eligible": 0}


def test_issue_requires_event_to_have_ended(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    now = datetime.now(UTC)
    event = create_event(
        client,
        professor,
        event_datetime=_iso(now - timedelta(hours=1)),
        event_end_datetime=_iso(now + timedelta(hours=1)),
    )

    response = issue(client, professor, event["id"])

    assert response.status_code == 409
    assert response.json()["code"] == "certificate_not_available"
    assert response.json()["details"]["reason"] == "not_ended"


def test_issue_requires_event_with_certificate(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    event = create_event(
        client, professor, has_certificate=False, workload_minutes=None, hours_group=None
    )

    response = issue(client, professor, event["id"])

    assert response.status_code == 409
    assert response.json()["details"]["reason"] == "no_certificate"


def test_issue_is_restricted_to_owner_or_admin(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])

    assert issue(client, ana, event["id"]).status_code == 403
    assert issue(client, admin_auth_headers(client), event["id"]).status_code == 201


def test_issue_unknown_event_returns_not_found(client: TestClient) -> None:
    response = issue(client, admin_auth_headers(client), 999)

    assert response.status_code == 404
    assert response.json()["code"] == "event_not_found"


# --- consulta do aluno -------------------------------------------------------


def test_student_sees_certificate_with_event_and_student_info(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])
    issue(client, professor, event["id"])

    response = client.get("/certificates/me", headers=ana)

    assert response.status_code == 200
    [certificate] = response.json()
    assert certificate["workload_minutes"] == 4
    assert certificate["hours_group"] == "group_1"
    assert certificate["validation_code"]
    assert certificate["issued_by"] == "Maria Silva"
    assert certificate["event"]["id"] == event["id"]
    assert certificate["event"]["name"] == event["name"]
    assert certificate["event"]["event_location"] == event["event_location"]
    assert certificate["student"]["name"] == "Ana"
    assert certificate["student"]["last_name"] == "Silva"
    assert certificate["student"]["ra"] == "1234567"


def test_student_gets_own_certificate_by_event(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])

    before = client.get(f"/events/{event['id']}/certificates/me", headers=ana)
    assert before.status_code == 404
    assert before.json()["code"] == "certificate_not_found"

    issue(client, professor, event["id"])
    after = client.get(f"/events/{event['id']}/certificates/me", headers=ana)
    assert after.status_code == 200
    assert after.json()["event"]["id"] == event["id"]


def test_certificate_keeps_values_when_event_is_edited(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])
    issue(client, professor, event["id"])

    client.put(f"/events/{event['id']}", json={"workload_minutes": 10}, headers=professor)

    [certificate] = client.get("/certificates/me", headers=ana).json()
    assert certificate["workload_minutes"] == 4


def test_get_certificate_by_id_is_limited_to_owner_and_event_managers(
    client: TestClient,
) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])
    issue(client, professor, event["id"])
    certificate_id = client.get("/certificates/me", headers=ana).json()[0]["id"]

    assert client.get(f"/certificates/{certificate_id}", headers=ana).status_code == 200
    assert client.get(f"/certificates/{certificate_id}", headers=professor).status_code == 200
    assert client.get("/certificates/999", headers=ana).status_code == 404

    # Outro aluno nao enxerga o certificado da Ana.
    other = client.post(
        "/users/register",
        json={
            "role": "student",
            "email": "bia@example.com",
            "name": "Bia",
            "last_name": "Souza",
            "is_active": True,
            "ra": "7654321",
            "password": "bia12345",
        },
    )
    assert other.status_code == 201
    login = client.post("/users/login", json={"email": "bia@example.com", "password": "bia12345"})
    bia = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get(f"/certificates/{certificate_id}", headers=bia).status_code == 404


def test_list_event_certificates_requires_owner_or_admin(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)

    assert client.get(f"/events/{event['id']}/certificates", headers=ana).status_code == 403
    assert client.get(f"/events/{event['id']}/certificates", headers=professor).status_code == 200


# --- validacao publica -------------------------------------------------------


def test_validate_certificate_is_public_and_hides_private_data(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])
    issue(client, professor, event["id"])
    code = client.get("/certificates/me", headers=ana).json()[0]["validation_code"]

    response = client.get(f"/certificates/validate/{code}")

    assert response.status_code == 200
    body = response.json()
    assert body["valid"] is True
    assert body["student_name"] == "Ana Silva"
    assert body["event_name"] == event["name"]
    assert "ra" not in body
    assert "student" not in body


def test_validate_unknown_code_returns_not_found(client: TestClient) -> None:
    response = client.get("/certificates/validate/does-not-exist")

    assert response.status_code == 404
    assert response.json()["code"] == "certificate_not_found"


def test_certificate_routes_require_authentication(client: TestClient) -> None:
    assert client.get("/certificates/me").status_code == 401
    assert client.post("/events/1/certificates").status_code == 401


# --- PDF ---------------------------------------------------------------------


def issued_certificate_id(
    client: TestClient, ana: dict[str, str], professor: dict[str, str]
) -> int:
    event = create_event(client, professor)
    subscribe(client, ana, event["id"])
    issue(client, professor, event["id"])
    return client.get("/certificates/me", headers=ana).json()[0]["id"]


def test_student_downloads_own_certificate_as_pdf(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    certificate_id = issued_certificate_id(client, ana, professor)

    response = client.get(f"/certificates/{certificate_id}/pdf", headers=ana)

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith('attachment; filename="certificado-')
    assert response.content.startswith(b"%PDF")
    assert len(response.content) > 1000


def test_pdf_handles_long_names_and_characters_outside_latin1(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    event = create_event(
        client, professor, name="Oficina de 日本語 e emojis 🎉 " + "muito longo " * 15
    )
    subscribe(client, ana, event["id"])
    issue(client, professor, event["id"])
    certificate_id = client.get("/certificates/me", headers=ana).json()[0]["id"]

    response = client.get(f"/certificates/{certificate_id}/pdf", headers=ana)

    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")


def test_pdf_is_limited_to_owner_and_event_managers(client: TestClient) -> None:
    professor = professor_auth_headers(client)
    ana = register_ana(client)
    certificate_id = issued_certificate_id(client, ana, professor)
    client.post(
        "/users/register",
        json={
            "role": "student",
            "email": "bia@example.com",
            "name": "Bia",
            "last_name": "Souza",
            "is_active": True,
            "ra": "7654321",
            "password": "bia12345",
        },
    )
    login = client.post("/users/login", json={"email": "bia@example.com", "password": "bia12345"})
    bia = {"Authorization": f"Bearer {login.json()['access_token']}"}

    assert client.get(f"/certificates/{certificate_id}/pdf", headers=professor).status_code == 200
    assert client.get(f"/certificates/{certificate_id}/pdf", headers=bia).status_code == 404
    assert client.get(f"/certificates/{certificate_id}/pdf").status_code == 401
    assert client.get("/certificates/999/pdf", headers=ana).status_code == 404
