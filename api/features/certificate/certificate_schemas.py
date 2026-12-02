from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from api.features.certificate.certificate_repository import CertificateRow
from api.features.event.event import HoursGroup


class CertificateEventOut(BaseModel):
    id: int
    name: str
    event_datetime: datetime
    event_end_datetime: datetime
    event_location: str


class CertificateStudentOut(BaseModel):
    id: int
    name: str
    last_name: str
    ra: str | None


class CertificateOut(BaseModel):
    """Certificado completo: dados do evento, do aluno e da emissao."""

    id: int
    validation_code: str
    issued_at: datetime
    workload_minutes: int
    hours_group: HoursGroup
    event: CertificateEventOut
    student: CertificateStudentOut
    # Nome de quem responde pelo evento (professor ou admin dono dele).
    issued_by: str

    @classmethod
    def from_row(cls, row: CertificateRow) -> CertificateOut:
        certificate, event, student, issuer = row
        return cls(
            id=certificate.id,
            validation_code=certificate.validation_code,
            issued_at=certificate.issued_at,
            workload_minutes=certificate.workload_minutes,
            hours_group=certificate.hours_group,
            event=CertificateEventOut.model_validate(event, from_attributes=True),
            student=CertificateStudentOut.model_validate(student, from_attributes=True),
            issued_by=f"{issuer.name} {issuer.last_name}".strip(),
        )


class CertificateValidationOut(BaseModel):
    """Resposta publica da conferencia: nao expoe RA nem dados de contato."""

    valid: bool
    validation_code: str
    issued_at: datetime
    workload_minutes: int
    hours_group: HoursGroup
    event_name: str
    event_datetime: datetime
    student_name: str

    @classmethod
    def from_row(cls, row: CertificateRow) -> CertificateValidationOut:
        certificate, event, student, _issuer = row
        return cls(
            valid=True,
            validation_code=certificate.validation_code,
            issued_at=certificate.issued_at,
            workload_minutes=certificate.workload_minutes,
            hours_group=certificate.hours_group,
            event_name=event.name,
            event_datetime=event.event_datetime,
            student_name=f"{student.name} {student.last_name}".strip(),
        )


class CertificateIssueOut(BaseModel):
    """Resultado do lancamento dos certificados de um evento."""

    # Certificados criados agora.
    issued: int
    # Alunos que ja tinham o certificado de um lancamento anterior.
    already_issued: int
    # Inscritos sem presenca confirmada: nao recebem o certificado.
    not_eligible: int
