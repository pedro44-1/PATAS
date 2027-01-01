from collections.abc import Callable
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from src.core.config import settings
from src.core.database import get_db
from src.core.deps import CurrentUser, require_permission
from src.core.timezones import utc_now
from src.models.fiscal import ClinicFiscalSettings, FiscalSeries, KeySource, VatRegime
from src.schemas.fiscal import (
    FiscalKeyImport,
    FiscalKeyResponse,
    FiscalSeriesRequest,
    FiscalSeriesResponse,
    FiscalSettingsResponse,
    FiscalSettingsUpdate,
)
from src.services.agt.client import AgtRejectedError, AgtTransientError, get_agt_client
from src.services.agt.constants import DEFAULT_EAC_CODE, VAT_EXEMPTIONS
from src.services.agt.issuance import FiscalConfigError, get_fiscal_settings, load_fiscal_context
from src.services.agt.keys import (
    FiscalKeyError,
    FiscalKeyImportError,
    encrypt_secret,
    generate_rsa_keypair,
    import_rsa_keypair,
)
from src.services.agt.series import SeriesError, request_series, sync_series
from src.services.agt.submission import release_stopped
from src.services.audit import audit


class RedactedValidationRoute(APIRoute):
    """FastAPI echoes the rejected input in 422 answers; here it could be a private key or a password."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def redacted(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                raise RequestValidationError(
                    [{key: error[key] for key in ("type", "loc", "msg") if key in error} for error in exc.errors()]
                ) from None

        return redacted


router = APIRouter(route_class=RedactedValidationRoute)


def _client_ip(request: Request | None) -> str | None:
    return request.client.host if request and request.client else None


def _agt_environment() -> str:
    if settings.AGT_MODE != "agt":
        return "mock"
    return "homologation" if "hml" in (urlsplit(settings.AGT_BASE_URL).hostname or "") else "production"


def _settings_response(fiscal: ClinicFiscalSettings | None) -> FiscalSettingsResponse:
    return FiscalSettingsResponse(
        enabled=bool(fiscal and fiscal.enabled),
        agt_username=fiscal.agt_username if fiscal else None,
        has_agt_password=bool(fiscal and fiscal.agt_password_enc),
        has_private_key=bool(fiscal and fiscal.private_key_enc),
        public_key_pem=fiscal.public_key_pem if fiscal else None,
        key_generated_at=fiscal.key_generated_at if fiscal else None,
        key_source=fiscal.key_source if fiscal else None,
        vat_regime=fiscal.vat_regime if fiscal else VatRegime.GENERAL,
        eac_code=fiscal.eac_code if fiscal else DEFAULT_EAC_CODE,
        establishment_number=fiscal.establishment_number if fiscal else "1",
        agt_mode=settings.AGT_MODE,
        agt_environment=_agt_environment(),
        software_validation_number=settings.AGT_SOFTWARE_VALIDATION_NUMBER,
    )


def _get_or_create(db: Session, clinic_id: int) -> ClinicFiscalSettings:
    fiscal = get_fiscal_settings(db, clinic_id)
    if fiscal is None:
        fiscal = ClinicFiscalSettings(
            clinic_id=clinic_id,
            enabled=False,
            vat_regime=VatRegime.GENERAL,
            eac_code=DEFAULT_EAC_CODE,
            establishment_number="1",
        )
        db.add(fiscal)
        db.flush()
    return fiscal


def _agt_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, AgtTransientError):
        return HTTPException(status_code=503, detail=f"{exc.message}. Tente novamente mais tarde.")
    if isinstance(exc, AgtRejectedError):
        return HTTPException(status_code=422, detail=exc.message)
    if isinstance(exc, FiscalConfigError | SeriesError):
        return HTTPException(status_code=exc.status_code, detail=exc.detail)
    return HTTPException(status_code=409, detail=str(exc))


@router.get("/settings", response_model=FiscalSettingsResponse)
def get_settings(
    current_user: CurrentUser = Depends(require_permission("invoice:read")),
    db: Session = Depends(get_db),
):
    return _settings_response(get_fiscal_settings(db, current_user.clinic_id))


@router.put("/settings", response_model=FiscalSettingsResponse)
def update_settings(
    data: FiscalSettingsUpdate,
    current_user: CurrentUser = Depends(require_permission("fiscal:manage")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    fiscal = _get_or_create(db, current_user.clinic_id)
    updates = data.model_dump(exclude_unset=True)
    password = updates.pop("agt_password", None)
    try:
        if password:
            fiscal.agt_password_enc = encrypt_secret(password)
    except FiscalKeyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    for key, value in updates.items():
        if value is None and key != "agt_username":
            continue
        setattr(fiscal, key, value)
    if password or "agt_username" in updates:
        release_stopped(db, clinic_id=current_user.clinic_id)
    db.commit()
    db.refresh(fiscal)
    changed = sorted(updates) + (["agt_password"] if password else [])
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="UPDATE",
        resource="fiscal_settings",
        resource_id=fiscal.id,
        details={"fields": changed, "enabled": fiscal.enabled},
        ip_address=_client_ip(request),
    )
    return _settings_response(fiscal)


def _store_key(
    db: Session,
    fiscal: ClinicFiscalSettings,
    keypair: tuple[str, str],
    source: KeySource,
    *,
    action: str,
    user: CurrentUser,
    request: Request | None,
) -> FiscalKeyResponse:
    private_pem, public_pem = keypair
    try:
        fiscal.private_key_enc = encrypt_secret(private_pem)
    except FiscalKeyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    fiscal.public_key_pem = public_pem
    fiscal.key_generated_at = utc_now()
    fiscal.key_source = source
    release_stopped(db, clinic_id=user.clinic_id)
    db.commit()
    db.refresh(fiscal)
    audit(
        db,
        clinic_id=user.clinic_id,
        user_id=user.id,
        action=action,
        resource="fiscal_settings",
        resource_id=fiscal.id,
        details={"key_generated_at": fiscal.key_generated_at, "key_source": source.value},
        ip_address=_client_ip(request),
    )
    return FiscalKeyResponse(public_key_pem=fiscal.public_key_pem, key_generated_at=fiscal.key_generated_at)


@router.post("/keys/generate", response_model=FiscalKeyResponse)
def generate_keys(
    rotate: bool = False,
    current_user: CurrentUser = Depends(require_permission("fiscal:manage")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    if settings.AGT_MODE == "agt":
        raise HTTPException(
            status_code=409,
            detail="A chave da clínica é emitida pela AGT; levante-a no Portal do Contribuinte e importe-a",
        )
    fiscal = _get_or_create(db, current_user.clinic_id)
    if fiscal.private_key_enc and not rotate:
        raise HTTPException(
            status_code=409,
            detail="A clínica já tem uma chave de assinatura; confirme a rotação para gerar outra",
        )
    return _store_key(
        db, fiscal, generate_rsa_keypair(), KeySource.GENERATED,
        action="ROTATE_KEY" if rotate else "GENERATE_KEY", user=current_user, request=request,
    )


@router.post("/keys/import", response_model=FiscalKeyResponse)
def import_keys(
    data: FiscalKeyImport,
    current_user: CurrentUser = Depends(require_permission("fiscal:manage")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    try:
        keypair = import_rsa_keypair(data.private_key_pem.get_secret_value())
    except FiscalKeyImportError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return _store_key(
        db, _get_or_create(db, current_user.clinic_id), keypair, KeySource.IMPORTED,
        action="IMPORT_KEY", user=current_user, request=request,
    )


@router.get("/series", response_model=list[FiscalSeriesResponse])
def list_series(
    current_user: CurrentUser = Depends(require_permission("fiscal:manage")),
    db: Session = Depends(get_db),
):
    return (
        db.query(FiscalSeries)
        .filter(FiscalSeries.clinic_id == current_user.clinic_id)
        .order_by(FiscalSeries.series_year.desc(), FiscalSeries.document_type, FiscalSeries.id)
        .all()
    )


@router.post("/series/sync", response_model=list[FiscalSeriesResponse])
def sync_fiscal_series(
    current_user: CurrentUser = Depends(require_permission("fiscal:manage")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    try:
        ctx = load_fiscal_context(db, current_user.clinic_id, require_enabled=False)
        series = sync_series(
            db,
            clinic_id=current_user.clinic_id,
            tax_registration_number=ctx.tax_registration_number,
            establishment_number=ctx.fiscal.establishment_number,
            issuer_key=ctx.issuer_key,
            client=get_agt_client(),
            credentials=ctx.credentials,
        )
    except (AgtTransientError, AgtRejectedError, FiscalConfigError, FiscalKeyError) as exc:
        raise _agt_http_error(exc) from exc
    db.commit()
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="SYNC",
        resource="fiscal_series",
        details={"count": len(series)},
        ip_address=_client_ip(request),
    )
    return series


@router.post("/series/request", response_model=FiscalSeriesResponse)
def request_fiscal_series(
    data: FiscalSeriesRequest,
    current_user: CurrentUser = Depends(require_permission("fiscal:manage")),
    db: Session = Depends(get_db),
    request: Request = None,
):
    try:
        ctx = load_fiscal_context(db, current_user.clinic_id, require_enabled=False)
        series = request_series(
            db,
            clinic_id=current_user.clinic_id,
            tax_registration_number=ctx.tax_registration_number,
            establishment_number=ctx.fiscal.establishment_number,
            document_type=data.document_type.value,
            series_year=data.series_year,
            contingency=data.contingency,
            issuer_key=ctx.issuer_key,
            client=get_agt_client(),
            credentials=ctx.credentials,
        )
    except (AgtTransientError, AgtRejectedError, FiscalConfigError, FiscalKeyError, SeriesError) as exc:
        raise _agt_http_error(exc) from exc
    db.commit()
    db.refresh(series)
    audit(
        db,
        clinic_id=current_user.clinic_id,
        user_id=current_user.id,
        action="REQUEST",
        resource="fiscal_series",
        resource_id=series.id,
        details={
            "series_code": series.series_code,
            "document_type": series.document_type,
            "series_year": series.series_year,
        },
        ip_address=_client_ip(request),
    )
    return series


@router.get("/vat-exemptions")
def list_vat_exemptions(current_user: CurrentUser = Depends(require_permission("invoice:read"))):
    return [{"code": code, "mention": mention} for code, mention in VAT_EXEMPTIONS.items()]
