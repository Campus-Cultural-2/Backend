"""Exclusao de evento com tudo o que depende dele: inscricoes e certificados.

Os testes rodam com o SQLite conferindo chave estrangeira, como o Postgres de
producao (ver database/config/session.py). Sem isso, apagar um evento com
inscricoes passava aqui e dava erro 500 em producao.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from api.features.certificate.certificate import Certificate
from api.features.event.event import HoursGroup
from api.features.event.event_repository import EventRepository
from api.features.subscription.subscription import EventSubscription
from tests.fakes import FakeImageStorage
from tests.test_event_controller import PNG_BASE64, professor_auth_headers
from tests.test_event_participant_limit import create_event, register_student, subscribe

CERTIFICATE_FIELDS = {"has_certificate": True, "workload_minutes": 4, "hours_group": "group_1"}


@pytest.fixture
def db(database_url: str) -> Generator[Session, None, None]:
    """Acesso direto ao banco do teste, para conferir o que sobrou nas tabelas."""
    engine = create_engine(database_url)
    with Session(engine) as session:
        yield session
    engine.dispose()


def count(db: Session, model: type, event_id: int) -> int:
    db.expire_all()
    return db.scalar(select(func.count()).select_from(model).where(model.event_id == event_id))


def issue_certificates(db: Session, event_id: int) -> int:
    """Emite um certificado para cada inscrito.

    Ainda nao ha rota que emita certificado, entao o teste grava direto no
    banco, do mesmo jeito que a emissao vai gravar.
    """
    subscriptions = db.scalars(
        select(EventSubscription).where(EventSubscription.event_id == event_id)
    ).all()
    for subscription in subscriptions:
        db.add(
            Certificate(
                event_id=event_id,
                user_id=subscription.user_id,
                subscription_id=subscription.id,
                workload_minutes=4,
                hours_group=HoursGroup.GROUP_1,
            )
        )
    db.commit()
    return len(subscriptions)


def event_with_students(client: TestClient, owner: dict[str, str], students: int, **fields) -> int:
    event_id = create_event(client, owner, **fields)["id"]
    for index in range(1, students + 1):
        assert subscribe(client, event_id, register_student(client, index)) == 201
    return event_id


def test_delete_event_without_subscriptions(client: TestClient, db: Session) -> None:
    owner = professor_auth_headers(client)
    event_id = create_event(client, owner)["id"]

    assert client.delete(f"/events/{event_id}", headers=owner).status_code == 204
    assert client.get(f"/events/{event_id}", headers=owner).status_code == 404


def test_delete_event_cancels_its_subscriptions(client: TestClient, db: Session) -> None:
    owner = professor_auth_headers(client)
    event_id = event_with_students(client, owner, students=2)

    response = client.delete(f"/events/{event_id}", headers=owner)

    assert response.status_code == 204
    assert count(db, EventSubscription, event_id) == 0
    assert client.get(f"/events/{event_id}", headers=owner).status_code == 404


def test_delete_event_with_issued_certificates(client: TestClient, db: Session) -> None:
    owner = professor_auth_headers(client)
    event_id = event_with_students(client, owner, students=2, **CERTIFICATE_FIELDS)
    assert issue_certificates(db, event_id) == 2

    response = client.delete(f"/events/{event_id}", headers=owner)

    assert response.status_code == 204
    assert count(db, Certificate, event_id) == 0
    assert count(db, EventSubscription, event_id) == 0


def test_delete_event_keeps_other_events_untouched(client: TestClient, db: Session) -> None:
    owner = professor_auth_headers(client)
    deleted_id = event_with_students(client, owner, students=1, **CERTIFICATE_FIELDS)
    kept_id = create_event(client, owner, **CERTIFICATE_FIELDS)["id"]
    # O mesmo aluno (aluno1) tambem esta inscrito e certificado no outro evento.
    assert subscribe(client, kept_id, register_student_again(client)) == 201
    issue_certificates(db, deleted_id)
    issue_certificates(db, kept_id)

    assert client.delete(f"/events/{deleted_id}", headers=owner).status_code == 204

    assert count(db, EventSubscription, kept_id) == 1
    assert count(db, Certificate, kept_id) == 1
    assert client.get(f"/events/{kept_id}", headers=owner).json()["subscribers_count"] == 1


def register_student_again(client: TestClient) -> dict[str, str]:
    login = client.post("/users/login", json={"email": "aluno1@example.com", "password": "secret"})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


def test_only_the_owner_can_delete(
    client: TestClient, db: Session, image_storage: FakeImageStorage
) -> None:
    owner = professor_auth_headers(client)
    event_id = event_with_students(
        client, owner, students=1, image=PNG_BASE64, **CERTIFICATE_FIELDS
    )
    issue_certificates(db, event_id)
    stranger = register_student(client, 9)

    response = client.delete(f"/events/{event_id}", headers=stranger)

    # 404, e nao 403, para nao revelar que o evento existe.
    assert response.status_code == 404
    assert count(db, EventSubscription, event_id) == 1
    assert count(db, Certificate, event_id) == 1
    assert image_storage.deleted == []


def test_failure_midway_rolls_everything_back(
    client: TestClient,
    db: Session,
    image_storage: FakeImageStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = professor_auth_headers(client)
    event_id = event_with_students(
        client, owner, students=2, image=PNG_BASE64, **CERTIFICATE_FIELDS
    )
    issue_certificates(db, event_id)

    # Falha depois de apagar certificados e inscricoes, antes do evento.
    async def fail_on_event(self, event) -> None:  # noqa: ANN001
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(EventRepository, "_delete_event_row", fail_on_event)

    response = client.delete(f"/events/{event_id}", headers=owner)

    # O erro inesperado vira 500 para o app, mas nada foi apagado pela metade.
    assert response.status_code == 500
    assert count(db, Certificate, event_id) == 2
    assert count(db, EventSubscription, event_id) == 2
    assert client.get(f"/events/{event_id}", headers=owner).status_code == 200
    # A imagem so sai do Cloudinary depois que o banco confirma a exclusao.
    assert image_storage.deleted == []


def test_image_is_deleted_only_after_the_database(
    client: TestClient, db: Session, image_storage: FakeImageStorage
) -> None:
    owner = professor_auth_headers(client)
    event_id = event_with_students(client, owner, students=1, image=PNG_BASE64)

    assert client.delete(f"/events/{event_id}", headers=owner).status_code == 204

    assert image_storage.deleted == ["campus_cultural/events/1"]
