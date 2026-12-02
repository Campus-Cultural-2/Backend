from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from api.features.certificate.certificate import Certificate
from api.features.event.event import Event
from api.features.user.user import User

# Certificado junto com o evento, o aluno e o responsavel pelo evento.
CertificateRow = tuple[Certificate, Event, User, User]


class CertificateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def _rows_statement(self):  # noqa: ANN202
        student = aliased(User)
        issuer = aliased(User)
        return (
            select(Certificate, Event, student, issuer)
            .join(Event, Event.id == Certificate.event_id)
            .join(student, student.id == Certificate.user_id)
            .join(issuer, issuer.id == Event.user_id)
        )

    async def _fetch(self, statement) -> list[CertificateRow]:  # noqa: ANN001
        result = await self.session.execute(statement)
        return [(row[0], row[1], row[2], row[3]) for row in result.all()]

    async def get_row_by_id(self, certificate_id: int) -> CertificateRow | None:
        rows = await self._fetch(self._rows_statement().where(Certificate.id == certificate_id))
        return rows[0] if rows else None

    async def get_row_by_validation_code(self, code: str) -> CertificateRow | None:
        rows = await self._fetch(self._rows_statement().where(Certificate.validation_code == code))
        return rows[0] if rows else None

    async def get_row_by_event_and_user(self, event_id: int, user_id: int) -> CertificateRow | None:
        rows = await self._fetch(
            self._rows_statement().where(
                Certificate.event_id == event_id, Certificate.user_id == user_id
            )
        )
        return rows[0] if rows else None

    async def list_rows_by_user(self, user_id: int) -> list[CertificateRow]:
        return await self._fetch(
            self._rows_statement()
            .where(Certificate.user_id == user_id)
            .order_by(Certificate.issued_at.desc(), Certificate.id.desc())
        )

    async def list_rows_by_event(self, event_id: int) -> list[CertificateRow]:
        return await self._fetch(
            self._rows_statement().where(Certificate.event_id == event_id).order_by(Certificate.id)
        )

    async def list_user_ids_by_event(self, event_id: int) -> set[int]:
        result = await self.session.scalars(
            select(Certificate.user_id).where(Certificate.event_id == event_id)
        )
        return set(result)

    async def create_many(self, certificates: list[Certificate]) -> None:
        if not certificates:
            return
        self.session.add_all(certificates)
        await self.session.commit()
