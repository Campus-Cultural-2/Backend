from __future__ import annotations

import unicodedata
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fpdf import FPDF

from api.features.certificate.certificate_repository import CertificateRow
from api.features.event.event import HoursGroup

# O campus fica no Parana. As datas ficam em UTC no banco; no documento, vao no
# horario de la.
try:
    CAMPUS_TIME_ZONE = ZoneInfo("America/Sao_Paulo")
except ZoneInfoNotFoundError:  # pragma: no cover - sistema sem base de fusos
    CAMPUS_TIME_ZONE = timezone(timedelta(hours=-3))

MONTHS = [
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
]

HOURS_GROUP_LABELS = {
    HoursGroup.GROUP_1: "Complementação da formação social, humana e cultural",
    HoursGroup.GROUP_2: "Atividades de cunho comunitário e de interesse coletivo",
    HoursGroup.GROUP_3: "Iniciação científica, tecnológica e formação profissional",
}

# Mesmas cores do certificado mostrado no app.
PAPER = (245, 238, 220)
GOLD = (166, 139, 80)
INK = (77, 62, 32)
MUTED = (117, 90, 37)


def _latin1(text: str) -> str:
    # As fontes embutidas do PDF so cobrem Latin-1 (acentos do portugues
    # incluidos). Caracteres de fora viram "?" em vez de derrubar a geracao.
    return text.encode("latin-1", "replace").decode("latin-1")


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def format_long_date(value: datetime) -> str:
    local = _as_utc(value).astimezone(CAMPUS_TIME_ZONE)
    return f"{local.day} de {MONTHS[local.month - 1]} de {local.year}"


def format_workload(total_minutes: int) -> str:
    hours, minutes = divmod(total_minutes, 60)
    if hours == 0:
        return f"{minutes} {'minuto' if minutes == 1 else 'minutos'}"
    if minutes == 0:
        return f"{hours} {'hora' if hours == 1 else 'horas'}"
    return f"{hours}h{minutes:02d}"


def certificate_filename(row: CertificateRow) -> str:
    _certificate, event, _student, _issuer = row
    # So ASCII: o nome vai num cabecalho HTTP, que nao aceita outros caracteres.
    ascii_name = unicodedata.normalize("NFKD", event.name).encode("ascii", "ignore").decode()
    slug = "".join(ch if ch.isalnum() else "-" for ch in ascii_name.lower()).strip("-")
    return f"certificado-{slug[:40] or 'evento'}.pdf"


def render_certificate_pdf(row: CertificateRow) -> bytes:
    certificate, event, student, issuer = row
    student_name = f"{student.name} {student.last_name}".strip()

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=False)
    pdf.set_title(_latin1(f"Certificado - {event.name}"))
    pdf.set_author("UTFPR - Campus Cultural")
    pdf.add_page()
    width, height = pdf.w, pdf.h

    pdf.set_fill_color(*PAPER)
    pdf.rect(0, 0, width, height, style="F")
    pdf.set_draw_color(*GOLD)
    pdf.set_line_width(1.2)
    pdf.rect(8, 8, width - 16, height - 16)
    pdf.set_line_width(0.35)
    pdf.rect(12, 12, width - 24, height - 24)

    def centered(
        text: str,
        y: float,
        size: float,
        *,
        style: str = "",
        color: tuple[int, int, int] = INK,
        spacing: float = 0,
        line_height: float | None = None,
    ) -> None:
        pdf.set_font("Helvetica", style, size)
        pdf.set_text_color(*color)
        pdf.set_char_spacing(spacing)
        pdf.set_xy(25, y)
        pdf.multi_cell(
            width - 50,
            line_height or size * 0.45,
            _latin1(text),
            align="C",
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.set_char_spacing(0)

    centered("UNIVERSIDADE TECNOLÓGICA FEDERAL DO PARANÁ", 22, 13, style="B", spacing=0.8)
    centered("COORDENAÇÃO UTFPR · CAMPUS CULTURAL", 30, 9, color=MUTED, spacing=0.7)
    pdf.set_draw_color(*GOLD)
    pdf.set_line_width(0.3)
    pdf.line(width / 2 - 25, 38, width / 2 + 25, 38)

    centered("CERTIFICADO", 46, 34, style="B", spacing=3)
    centered("DE PARTICIPAÇÃO", 62, 12, color=MUTED, spacing=2)

    centered("Certificamos que", 78, 13)
    centered(student_name.upper(), 87, 24, style="B", spacing=0.6)
    if student.ra:
        centered(f"RA {student.ra}", 99, 10, color=MUTED)

    centered("participou do evento", 108, 13)
    centered(event.name, 116, 18, style="B", line_height=8)

    details = f"{format_workload(certificate.workload_minutes)} · " + HOURS_GROUP_LABELS.get(
        certificate.hours_group, ""
    )
    centered(details, 138, 11)
    centered(
        f"Realizado em {format_long_date(event.event_datetime)} · {event.event_location}",
        146,
        10,
        color=MUTED,
    )

    # Assinatura e dados de emissao no rodape.
    pdf.set_draw_color(*GOLD)
    pdf.line(width / 2 - 40, 168, width / 2 + 40, 168)
    centered("Coordenação UTFPR", 170, 10, style="B")
    centered(
        f"Responsável pelo evento: {issuer.name} {issuer.last_name}".strip(),
        176,
        8.5,
        color=MUTED,
    )
    centered(
        f"Emitido em {format_long_date(certificate.issued_at)} · "
        f"Código de validação: {certificate.validation_code}",
        184,
        8,
        color=MUTED,
    )

    return bytes(pdf.output())
