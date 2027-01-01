import logging
import re
from datetime import date

from sqlalchemy.orm import Session

from src.core.timezones import local_today
from src.models.fiscal import FiscalSeries, SeriesStatus
from src.models.invoice import InvoiceDocumentType
from src.services.agt.client import (
    AgtClient,
    AgtCredentials,
    AgtTransientError,
    error_from_response,
    normalize_errors,
)
from src.services.agt.payload import build_listar_series, build_solicitar_serie

logger = logging.getLogger("patas.agt")

LEGACY_RECEIPT = "RC"
SERIES_STATE_UNKNOWN = "A série pode ter sido criada; sincronize as séries antes de pedir outra"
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


class SeriesTypeError(SeriesError):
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
    if errors:
        raise error_from_response(errors, 200)


def _whole_number(value) -> int | None:
    text = str(value if value is not None else "").strip()
    return int(text) if text.isascii() and text.isdigit() else None


def _authorization(response: dict) -> tuple[str, int, int]:
    """The documentation gives no meaning to `resultCode`; a complete `seriesFEResult` is the authorization."""
    _check_result(response)
    result = response.get("seriesFEResult")
    result = result if isinstance(result, dict) else {}
    code = str(result.get("seriesCode") or "").strip()
    first = _whole_number(result.get("firstDocumentNo"))
    last = _whole_number(result.get("lastDocumentNo"))
    quantity = _whole_number(result.get("authorizedQuantity"))
    if not 3 <= len(code) <= 60 or first is None or last is None or quantity is None or not 1 <= first <= last:
        raise AgtTransientError("A AGT devolveu uma autorização de série incompleta", uncertain=True)
    return code, first, last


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
    if document_type == LEGACY_RECEIPT:
        raise SeriesTypeError("A AGT já não aceita séries RC para recibos; solicite uma série RG")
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
    try:
        code, first, last = _authorization(client.solicitar_serie(payload, credentials))
    except AgtTransientError as exc:
        if not exc.uncertain:
            raise
        raise AgtTransientError(
            f"{exc.message}. {SERIES_STATE_UNKNOWN}", exc.errors, exc.status_code, uncertain=True
        ) from exc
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
    listed = response.get("seriesInfo")
    if listed is None:
        # The published example misspells the field.
        listed = response.get("seriresInfo")
    if not isinstance(listed, list):
        raise AgtTransientError("A AGT não devolveu a lista de séries")
    for info in listed:
        if not isinstance(info, dict):
            continue
        code = info.get("seriesCode")
        document_type = info.get("documentType")
        if not code or document_type not in SUPPORTED_DOCUMENT_TYPES:
            continue
        last_created = _number(info.get("lastDocumentCreated"))
        series = db.query(FiscalSeries).filter(
            FiscalSeries.clinic_id == clinic_id, FiscalSeries.series_code == code
        ).first()
        year = _number(info.get("seriesYear"))
        first = _whole_number(info.get("firstDocumentApproved"))
        last = _whole_number(info.get("lastDocumentApproved"))
        if series is None:
            if document_type == LEGACY_RECEIPT:
                continue
            if not year or first is None or last is None or not 1 <= first <= last:
                logger.warning("AGT series %s ignored: the approved range is missing", code)
                continue
            series = FiscalSeries(
                clinic_id=clinic_id,
                series_code=code,
                document_type=document_type,
                first_number=first,
                last_number=last,
                next_number=first,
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
