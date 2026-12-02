from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from api.features.certificate.certificate_schemas import (
    CertificateIssueOut,
    CertificateOut,
    CertificateValidationOut,
)
from api.features.certificate.certificate_service import CertificateService
from api.features.user.user import User
from api.shared.dependencies import get_certificate_service, get_current_user

router = APIRouter(tags=["certificates"])


@router.post(
    "/events/{event_id}/certificates",
    response_model=CertificateIssueOut,
    status_code=status.HTTP_201_CREATED,
)
async def issue_event_certificates(
    event_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[CertificateService, Depends(get_certificate_service)],
) -> CertificateIssueOut:
    result = await service.issue_for_event(event_id, current_user)
    return CertificateIssueOut(
        issued=result.issued,
        already_issued=result.already_issued,
        not_eligible=result.not_eligible,
    )


@router.get("/events/{event_id}/certificates", response_model=list[CertificateOut])
async def list_event_certificates(
    event_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[CertificateService, Depends(get_certificate_service)],
) -> list[CertificateOut]:
    rows = await service.list_for_event(event_id, current_user)
    return [CertificateOut.from_row(row) for row in rows]


@router.get("/events/{event_id}/certificates/me", response_model=CertificateOut)
async def get_my_event_certificate(
    event_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[CertificateService, Depends(get_certificate_service)],
) -> CertificateOut:
    return CertificateOut.from_row(await service.get_mine_for_event(event_id, current_user))


@router.get("/certificates/me", response_model=list[CertificateOut])
async def list_my_certificates(
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[CertificateService, Depends(get_certificate_service)],
) -> list[CertificateOut]:
    rows = await service.list_mine(current_user)
    return [CertificateOut.from_row(row) for row in rows]


# Publica de proposito: quem recebe o certificado (empresa, coordenacao) confere
# a autenticidade sem precisar de conta no app.
@router.get("/certificates/validate/{validation_code}", response_model=CertificateValidationOut)
async def validate_certificate(
    validation_code: str,
    service: Annotated[CertificateService, Depends(get_certificate_service)],
) -> CertificateValidationOut:
    return CertificateValidationOut.from_row(await service.validate(validation_code))


@router.get("/certificates/{certificate_id}", response_model=CertificateOut)
async def get_certificate(
    certificate_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[CertificateService, Depends(get_certificate_service)],
) -> CertificateOut:
    return CertificateOut.from_row(await service.get_by_id(certificate_id, current_user))


@router.get(
    "/certificates/{certificate_id}/pdf",
    response_class=Response,
    responses={200: {"content": {"application/pdf": {}}}},
)
async def download_certificate_pdf(
    certificate_id: int,
    current_user: Annotated[User, Depends(get_current_user)],
    service: Annotated[CertificateService, Depends(get_certificate_service)],
) -> Response:
    content, filename = await service.get_pdf(certificate_id, current_user)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
