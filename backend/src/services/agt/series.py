import re
from datetime import date

from sqlalchemy.orm import Session

from src.core.timezones import local_today
from src.models.fiscal import FiscalSeries, SeriesStatus
from src.models.invoice import InvoiceDocumentType
from src.services.agt.client import (
    AgtClient,
    AgtCredentials,
    AgtRejectedError,
    describe_errors,
    normalize_errors,
)
from src.services.agt.payload import build_listar_series, build_solicitar_serie

SUPPORTED_DOCUMENT_TYPES = {item.value for item in InvoiceDocumentType}
NEXT_YEAR_OPENING = (12, 15)
_TRAILING_NUMBER = re.compile(r"(\d+)\s*$")


class SeriesError(Exception):
    status_code = 409

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class SeriesUnavailableError(SeriesError):
    status_code = 409


class SeriesYearError(SeriesError):
    status_code = 422


def allowed_series_years(today: date | None = None) -> set[int]:
    today = today or local_today()
    years = {today.year}
    if (today.month, today.day) >= NEXT_YEAR_OPENING:
        years.add(today.year + 1)
    return years


def allocate_number(db: Session, clinic_id: int, document_type: str, year: int) -> tuple[FiscalSeries, int]:
    candidates = (
        db.query(FiscalSeries)
        .filter(
            FiscalSeries.clinic_id == clinic_id,
            FiscalSeries.document_type == document_type,
            FiscalSeries.status != SeriesStatus.CLOSED,
            FiscalSeries.contingency.is_(False),
        )
        .order_by(FiscalSeries.id)
        .with_for_update()
        .all()
    )
    if not candidates:
        raise SeriesUnavailableError(
            f"Não existe nenhuma série {document_type} aberta. Solicite uma série à AGT na configuração fiscal."
        )
    current = [series for series in candidates if series.series_year == year]
    if not current:
        raise SeriesUnavailableError(
            f"Não existe série {document_type} aberta para o ano {year}. Solicite uma nova série à AGT."
        )
    for series in current:
        if series.last_number is None or series.next_number <= series.last_number:
            number = series.next_number
            series.next_number = number + 1
            series.status = SeriesStatus.IN_USE
            return series, number
    raise SeriesUnavailableError(
        f"A numeração autorizada das séries {document_type} de {year} esgotou. Solicite uma nova série à AGT."
    )


def _check_result(response: dict) -> None:
    errors = normalize_errors(response)
    result_code = str(response.get("resultCode", "0"))
    if errors or result_code not in {"0", ""}:
        raise AgtRejectedError(
            "A AGT recusou o pedido" + (f": {describe_errors(errors)}" if errors else ""),
            errors,
        )


def _number(value) -> int | None:
    if value is None:
        return None
    match = _TRAILING_NUMBER.search(str(value))
    return int(match.group(1)) if match else None


def request_series(
    db: Session,
    *,
    clinic_id: int,
    tax_registration_number: str,
    establishment_number: str,
    document_type: str,
    series_year: int,
    contingency: bool,
    issuer_key,
    client: AgtClient,
    credentials: AgtCredentials,
) -> FiscalSeries:
    if series_year not in allowed_series_years():
        raise SeriesYearError(
            "A AGT só aceita séries do ano corrente (e do ano seguinte a partir de 15 de Dezembro)"
        )
    payload = build_solicitar_serie(
        tax_registration_number,
        series_year=series_year,
        document_type=document_type,
        establishment_number=establishment_number,
        contingency=contingency,
        issuer_key=issuer_key,
    )
    response = client.solicitar_serie(payload, credentials)
    _check_result(response)
    result = response.get("seriesFEResult") or {}
    code = result.get("seriesCode")
    if not code:
        raise AgtRejectedError("A AGT não devolveu o código da série")
    first = _number(result.get("firstDocumentNo")) or 1
    last = _number(result.get("lastDocumentNo"))
    series = db.query(FiscalSeries).filter(
        FiscalSeries.clinic_id == clinic_id, FiscalSeries.series_code == code
    ).first()
    if series is None:
        series = FiscalSeries(clinic_id=clinic_id, series_code=code, next_number=first)
        db.add(series)
    series.document_type = document_type
    series.series_year = series_year
    series.contingency = contingency
    series.establishment_number = establishment_number
    series.first_number = first
    series.last_number = last
    series.next_number = max(series.next_number or first, first)
    series.status = series.status or SeriesStatus.OPEN
    db.flush()
    return series


def sync_series(
    db: Session,
    *,
    clinic_id: int,
    tax_registration_number: str,
    establishment_number: str,
    issuer_key,
    client: AgtClient,
    credentials: AgtCredentials,
) -> list[FiscalSeries]:
    payload = build_listar_series(
        tax_registration_number, establishment_number=establishment_number, issuer_key=issuer_key
    )
    response = client.listar_series(payload, credentials)
    _check_result(response)
    for info in response.get("seriesInfo") or []:
        code = info.get("seriesCode")
        document_type = info.get("documentType")
        if not code or document_type not in SUPPORTED_DOCUMENT_TYPES:
            continue
        last_created = _number(info.get("lastDocumentCreated"))
        series = db.query(FiscalSeries).filter(
            FiscalSeries.clinic_id == clinic_id, FiscalSeries.series_code == code
        ).first()
        year = _number(info.get("seriesYear"))
        if series is None:
            if not year:
                continue
            series = FiscalSeries(
                clinic_id=clinic_id,
                series_code=code,
                document_type=document_type,
                first_number=1,
                next_number=1,
                establishment_number=establishment_number,
            )
            db.add(series)
        if year:
            series.series_year = year
        series.document_type = document_type
        series.contingency = info.get("seriesContingencyIndicator") == "C"
        status = info.get("seriesStatus")
        if status in {item.value for item in SeriesStatus}:
            series.status = SeriesStatus(status)
        if last_created is not None:
            series.next_number = max(series.next_number or 1, last_created + 1)
    db.flush()
    return (
        db.query(FiscalSeries)
        .filter(FiscalSeries.clinic_id == clinic_id)
        .order_by(FiscalSeries.series_year.desc(), FiscalSeries.document_type, FiscalSeries.id)
        .all()
    )
