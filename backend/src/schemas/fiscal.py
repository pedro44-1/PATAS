from datetime import datetime

from pydantic import BaseModel, Field

from src.models.fiscal import SeriesStatus, VatRegime
from src.models.invoice import InvoiceDocumentType


class FiscalSettingsResponse(BaseModel):
    enabled: bool
    agt_username: str | None
    has_agt_password: bool
    has_private_key: bool
    public_key_pem: str | None
    key_generated_at: datetime | None
    vat_regime: VatRegime
    eac_code: str
    establishment_number: str
    agt_mode: str
    software_validation_number: str | None


class FiscalSettingsUpdate(BaseModel):
    enabled: bool | None = None
    agt_username: str | None = Field(None, max_length=150)
    agt_password: str | None = Field(None, min_length=1, max_length=500)
    vat_regime: VatRegime | None = None
    eac_code: str | None = Field(None, pattern=r"^\d{5}$")
    establishment_number: str | None = Field(None, min_length=1, max_length=20)


class FiscalKeyResponse(BaseModel):
    public_key_pem: str
    key_generated_at: datetime


class FiscalSeriesResponse(BaseModel):
    id: int
    document_type: str
    series_code: str
    series_year: int
    contingency: bool
    establishment_number: str | None
    first_number: int
    last_number: int | None
    next_number: int
    status: SeriesStatus
    created_at: datetime | None

    class Config:
        from_attributes = True


class FiscalSeriesRequest(BaseModel):
    document_type: InvoiceDocumentType
    series_year: int = Field(..., ge=2025, le=2100)
    contingency: bool = False
