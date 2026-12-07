"""Exclusao de usuario com o que depende dele: inscricoes, certificados e eventos.

Regra combinada:
- inscricoes e certificados do proprio usuario sao apagados junto;
- quem criou eventos nao e apagado (409): os eventos levariam junto as
  inscricoes e os certificados de outros alunos. Apague os eventos antes, ou
  desative o usuario.

Os testes rodam com o SQLite conferindo chave estrangeira, como o Postgres de
producao (ver database/config/session.py). Sem isso, apagar um aluno inscrito
passava aqui e dava erro 500 em producao.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from api.features.certificate.certificate import Certificate
from api.features.event.event import Event
from api.features.subscription.subscription import EventSubscription
from api.features.user.user import User
from api.features.user.user_repository import UserRepository
from tests.fakes import FakeImageStorage
from tests.test_event_controller import PNG_BASE64, admin_auth_headers, professor_auth_headers
from tests.test_event_delete import CERTIFICATE_FIELDS, issue_certificates
from tests.test_event_participant_limit import create_event, register_student, subscribe
from tests.test_user_controller import upload_profile_picture


@pytest.fixture
def db(database_url: str) -> Generator[Session, None, None]:
    """Acesso direto ao banco do teste, para conferir o que sobrou nas tabelas."""
    engine = create_engine(database_url)
    with Session(engine) as session:
        yield session
    engine.dispose()


def count(db: Session, model: type, **filters: int) -> int:
    db.expire_all()
    statement = select(func.count()).select_from(model).filter_by(**filters)
    return db.scalar(statement)


def user_id(db: Session, email: str) -> int:
    return db.scalar(select(User.id).where(User.email == email))


def student(client: TestClient, db: Session, index: int) -> tuple[int, dict[str, str]]:
    headers = register_student(client, index)
    return user_id(db, f"aluno{index}@example.com"), headers


def test_delete_user_without_dependents(client: TestClient, db: Session) -> None:
    student_id, _ = student(client, db, 1)

    response = client.delete(f"/users/{student_id}", headers=admin_auth_headers(client))

    assert response.status_code == 204
    assert count(db, User, id=student_id) == 0


def test_delete_student_with_subscription(client: TestClient, db: Session) -> None:
    owner = professor_auth_headers(client)
    event_id = create_event(client, owner)["id"]
    student_id, headers = student(client, db, 1)
    assert subscribe(client, event_id, headers) == 201

    response = client.delete(f"/users/{student_id}", headers=admin_auth_headers(client))

    # Era aqui que dava 500 com IntegrityError.
    assert response.status_code == 204
    assert count(db, User, id=student_id) == 0
    assert count(db, EventSubscription, user_id=student_id) == 0
    # O evento continua, so sem a inscricao do aluno apagado.
    assert client.get(f"/events/{event_id}", headers=owner).json()["subscribers_count"] == 0


def test_delete_student_with_certificate_keeps_other_students(
    client: TestClient, db: Session
) -> None:
    owner = professor_auth_headers(client)
    event_id = create_event(client, owner, **CERTIFICATE_FIELDS)["id"]
    deleted_id, deleted_headers = student(client, db, 1)
    kept_id, kept_headers = student(client, db, 2)
    assert subscribe(client, event_id, deleted_headers) == 201
    assert subscribe(client, event_id, kept_headers) == 201
    assert issue_certificates(db, event_id) == 2

    response = client.delete(f"/users/{deleted_id}", headers=admin_auth_headers(client))

    assert response.status_code == 204
    assert count(db, Certificate, user_id=deleted_id) == 0
    assert count(db, EventSubscription, user_id=deleted_id) == 0
    assert count(db, Certificate, user_id=kept_id) == 1
    assert count(db, EventSubscription, user_id=kept_id) == 1


def test_professor_can_delete_student_with_subscription(client: TestClient, db: Session) -> None:
    owner = professor_auth_headers(client)
    event_id = create_event(client, owner)["id"]
    student_id, headers = student(client, db, 1)
    assert subscribe(client, event_id, headers) == 201

    assert client.delete(f"/users/{student_id}", headers=owner).status_code == 204
    assert count(db, EventSubscription, event_id=event_id) == 0


def test_delete_professor_with_events_is_blocked(
    client: TestClient, db: Session, image_storage: FakeImageStorage
) -> None:
    owner = professor_auth_headers(client)
    professor_id = user_id(db, "maria@example.com")
    upload_profile_picture(client, professor_id, admin_auth_headers(client))
    event_id = create_event(client, owner, **CERTIFICATE_FIELDS)["id"]
    create_event(client, owner)
    _, headers = student(client, db, 1)
    assert subscribe(client, event_id, headers) == 201
    issue_certificates(db, event_id)

    response = client.delete(f"/users/{professor_id}", headers=admin_auth_headers(client))

    assert response.status_code == 409
    assert response.json() == {
        "code": "user_has_events",
        "message": (
            "User has created events. Delete the events first, or deactivate the user instead"
        ),
        "details": {"user_id": professor_id, "events_count": 2},
    }
    # Nada foi apagado: nem o professor, nem os eventos, nem o que e dos alunos.
    assert count(db, User, id=professor_id) == 1
    assert count(db, Event, user_id=professor_id) == 2
    assert count(db, EventSubscription, event_id=event_id) == 1
    assert count(db, Certificate, event_id=event_id) == 1
    assert image_storage.deleted == []


def test_delete_professor_after_deleting_their_events(client: TestClient, db: Session) -> None:
    owner = professor_auth_headers(client)
    professor_id = user_id(db, "maria@example.com")
    event_id = create_event(client, owner)["id"]
    _, headers = student(client, db, 1)
    assert subscribe(client, event_id, headers) == 201
    admin = admin_auth_headers(client)
    assert client.delete(f"/users/{professor_id}", headers=admin).status_code == 409

    assert client.delete(f"/events/{event_id}", headers=owner).status_code == 204

    assert client.delete(f"/users/{professor_id}", headers=admin).status_code == 204
    assert count(db, User, id=professor_id) == 0


def test_event_created_during_deletion_returns_conflict(
    client: TestClient,
    db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Se um evento aparece entre a checagem e a exclusao, o banco recusa.

    O teste finge que a checagem nao viu nenhum evento. A exclusao das
    inscricoes do professor ja tinha rodado quando o banco recusa apagar a
    linha dele: o rollback desfaz tudo e a resposta e 409, nao 500.
    """
    owner = professor_auth_headers(client)
    professor_id = user_id(db, "maria@example.com")
    event_id = create_event(client, owner)["id"]
    other_event_id = create_event(client, admin_auth_headers(client))["id"]
    assert subscribe(client, other_event_id, owner) == 201

    async def no_events(self, user_id: int) -> int:  # noqa: ANN001
        return 0

    monkeypatch.setattr(UserRepository, "count_created_events", no_events)

    response = client.delete(f"/users/{professor_id}", headers=admin_auth_headers(client))

    assert response.status_code == 409
    assert response.json()["code"] == "user_has_events"
    assert count(db, User, id=professor_id) == 1
    assert count(db, Event, id=event_id) == 1
    assert count(db, EventSubscription, user_id=professor_id) == 1


def test_failure_midway_rolls_everything_back(
    client: TestClient,
    db: Session,
    image_storage: FakeImageStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = professor_auth_headers(client)
    event_id = create_event(client, owner, **CERTIFICATE_FIELDS)["id"]
    student_id, headers = student(client, db, 1)
    admin = admin_auth_headers(client)
    upload_profile_picture(client, student_id, admin)
    assert subscribe(client, event_id, headers) == 201
    issue_certificates(db, event_id)

    # Falha depois de apagar certificados e inscricoes, antes do usuario.
    async def fail_on_user(self, user) -> None:  # noqa: ANN001
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(UserRepository, "_delete_user_row", fail_on_user)

    response = client.delete(f"/users/{student_id}", headers=admin)

    # O erro inesperado vira 500, mas nada foi apagado pela metade.
    assert response.status_code == 500
    assert count(db, User, id=student_id) == 1
    assert count(db, EventSubscription, user_id=student_id) == 1
    assert count(db, Certificate, user_id=student_id) == 1
    # A foto so sai do Cloudinary depois que o banco confirma a exclusao.
    assert image_storage.deleted == []


def test_profile_picture_is_deleted_only_after_the_database(
    client: TestClient, db: Session, image_storage: FakeImageStorage
) -> None:
    owner = professor_auth_headers(client)
    event_id = create_event(client, owner, image=PNG_BASE64)["id"]
    student_id, headers = student(client, db, 1)
    admin = admin_auth_headers(client)
    upload_profile_picture(client, student_id, admin)
    assert subscribe(client, event_id, headers) == 201

    assert client.delete(f"/users/{student_id}", headers=admin).status_code == 204

    # So a foto do aluno; a imagem do evento continua.
    assert image_storage.deleted == ["campus_cultural/profile_pictures/2"]


@pytest.mark.parametrize(
    ("who", "target"),
    [
        ("student", "other_student"),
        ("professor", "admin"),
        ("professor", "self"),
    ],
)
def test_forbidden_delete_keeps_everything(
    client: TestClient, db: Session, image_storage: FakeImageStorage, who: str, target: str
) -> None:
    owner = professor_auth_headers(client)
    event_id = create_event(client, owner, **CERTIFICATE_FIELDS)["id"]
    _, first_headers = student(client, db, 1)
    second_id, second_headers = student(client, db, 2)
    for headers in (first_headers, second_headers):
        assert subscribe(client, event_id, headers) == 201
    issue_certificates(db, event_id)
    upload_profile_picture(client, second_id, admin_auth_headers(client))

    actor = {"student": first_headers, "professor": owner}[who]
    target_id = {
        "other_student": second_id,
        "admin": user_id(db, "admin@example.com"),
        "self": user_id(db, "maria@example.com"),
    }[target]

    response = client.delete(f"/users/{target_id}", headers=actor)

    assert response.status_code == 403
    assert count(db, User, id=target_id) == 1
    assert count(db, EventSubscription, event_id=event_id) == 2
    assert count(db, Certificate, event_id=event_id) == 2
    assert image_storage.deleted == []


def test_delete_missing_user_returns_not_found(client: TestClient) -> None:
    response = client.delete("/users/999", headers=admin_auth_headers(client))

    assert response.status_code == 404
    assert response.json()["code"] == "user_not_found"


def test_delete_user_requires_bearer_token(client: TestClient) -> None:
    assert client.delete("/users/1").status_code == 401
