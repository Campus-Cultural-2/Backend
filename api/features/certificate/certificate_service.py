from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from api.features.certificate.certificate import Certificate
from api.features.certificate.certificate_repository import CertificateRepository, CertificateRow
from api.features.event.event import AttendanceMode, Event
from api.features.event.event_repository import EventRepository
from api.features.subscription.subscription import EventSubscription
from api.features.subscription.subscription_repository import SubscriptionRepository
from api.features.user.user import User, UserRole
from api.shared.certificate_pdf import certificate_filename, render_certificate_pdf
from api.shared.exceptions import (
    ConflictError,
    ErrorCode,
    ForbiddenError,
    ResourceNotFoundError,
)


@dataclass
class IssueResult:
    issued: int
    already_issued: int
    not_eligible: int


def _now() -> datetime:
    return datetime.now(UTC)


def _as_utc(value: datetime) -> datetime:
    # O banco pode devolver datas sem fuso; elas sao tratadas como UTC.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _attended(event: Event, subscription: EventSubscription) -> bool:
    # Mesma regra da lista de participantes: sem confirmacao de presenca, todo
    # inscrito conta como presente.
    return event.attendance_mode == AttendanceMode.NONE or subscription.checked_in_at is not None


class CertificateService:
    """Lancamento e consulta dos certificados dos alunos.

    Um aluno e elegivel ao certificado de um evento quando: o evento oferece
    certificado (com carga horaria e grupo definidos), o evento ja terminou,
    o aluno estava inscrito e a presenca dele foi confirmada.
    """

    def __init__(
        self,
        repository: CertificateRepository,
        subscription_repository: SubscriptionRepository,
        event_repository: EventRepository,
    ) -> None:
        self.repository = repository
        self.subscription_repository = subscription_repository
        self.event_repository = event_repository

    async def issue_for_event(self, event_id: int, current_user: User) -> IssueResult:
        """Lanca os certificados de todos os alunos elegiveis do evento.

        Pode ser repetido: quem ja recebeu o certificado nao e duplicado, e
        alunos que passaram a ser elegiveis depois (presenca confirmada mais
        tarde) recebem o deles no proximo lancamento.
        """
        event = await self._get_managed_event(event_id, current_user)
        self._ensure_certificate_available(event)

        already_issued_ids = await self.repository.list_user_ids_by_event(event.id)
        to_issue: list[Certificate] = []
        already_issued = 0
        not_eligible = 0
        for subscription, user in await self.subscription_repository.list_with_users(event.id):
            if user.id in already_issued_ids:
                already_issued += 1
            elif user.role == UserRole.STUDENT and _attended(event, subscription):
                to_issue.append(
                    Certificate(
                        event_id=event.id,
                        user_id=user.id,
                        subscription_id=subscription.id,
                        # Copia do evento: se ele for editado depois, os
                        # certificados ja emitidos nao mudam.
                        workload_minutes=event.workload_minutes,
                        hours_group=event.hours_group,
                    )
                )
            else:
                not_eligible += 1

        await self.repository.create_many(to_issue)
        return IssueResult(
            issued=len(to_issue), already_issued=already_issued, not_eligible=not_eligible
        )

    async def list_mine(self, current_user: User) -> list[CertificateRow]:
        return await self.repository.list_rows_by_user(current_user.id)

    async def get_mine_for_event(self, event_id: int, current_user: User) -> CertificateRow:
        row = await self.repository.get_row_by_event_and_user(event_id, current_user.id)
        if row is None:
            raise _not_found({"event_id": event_id})
        return row

    async def list_for_event(self, event_id: int, current_user: User) -> list[CertificateRow]:
        event = await self._get_managed_event(event_id, current_user)
        return await self.repository.list_rows_by_event(event.id)

    async def get_by_id(self, certificate_id: int, current_user: User) -> CertificateRow:
        row = await self.repository.get_row_by_id(certificate_id)
        if row is None:
            raise _not_found({"certificate_id": certificate_id})
        certificate, event, _student, _issuer = row
        is_owner = certificate.user_id == current_user.id
        if not is_owner and not _can_manage(event, current_user):
            # Para quem nao pode ver, o certificado "nao existe".
            raise _not_found({"certificate_id": certificate_id})
        return row

    async def get_pdf(self, certificate_id: int, current_user: User) -> tuple[bytes, str]:
        """PDF do certificado e o nome sugerido para o arquivo.

        Vale a mesma regra de acesso de get_by_id: o aluno dono do certificado,
        o responsavel pelo evento ou um admin.
        """
        row = await self.get_by_id(certificate_id, current_user)
        return render_certificate_pdf(row), certificate_filename(row)

    async def validate(self, validation_code: str) -> CertificateRow:
        row = await self.repository.get_row_by_validation_code(validation_code)
        if row is None:
            raise _not_found({})
        return row

    def _ensure_certificate_available(self, event: Event) -> None:
        if not event.has_certificate or event.workload_minutes is None or event.hours_group is None:
            raise ConflictError(
                "This event does not offer a certificate",
                code=ErrorCode.CERTIFICATE_NOT_AVAILABLE,
                details={"event_id": event.id, "reason": "no_certificate"},
            )
        if _now() < _as_utc(event.event_end_datetime):
            raise ConflictError(
                "Certificates can only be issued after the event ends",
                code=ErrorCode.CERTIFICATE_NOT_AVAILABLE,
                details={"event_id": event.id, "reason": "not_ended"},
            )

    async def _get_managed_event(self, event_id: int, current_user: User) -> Event:
        event = await self.event_repository.get_by_id(event_id)
        if event is None:
            raise ResourceNotFoundError(
                f"Event {event_id} not found",
                code=ErrorCode.EVENT_NOT_FOUND,
                details={"event_id": event_id},
            )
        if not _can_manage(event, current_user):
            raise ForbiddenError(
                "Only the event owner or an admin can manage certificates",
                code=ErrorCode.PERMISSION_DENIED,
            )
        return event


def _can_manage(event: Event, user: User) -> bool:
    return user.role == UserRole.ADMIN or event.user_id == user.id


def _not_found(details: dict[str, int]) -> ResourceNotFoundError:
    return ResourceNotFoundError(
        "Certificate not found",
        code=ErrorCode.CERTIFICATE_NOT_FOUND,
        details=details or None,
    )
