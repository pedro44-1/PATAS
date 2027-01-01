from datetime import datetime

from pydantic import BaseModel, Field, SecretStr, field_validator

from src.models.fiscal import KeySource, SeriesStatus, VatRegime
from src.models.invoice import InvoiceDocumentType

HEAD_OFFICE = "SEDE"
LEGACY_RECEIPT = "RC"


class FiscalSettingsResponse(BaseModel):
    enabled: bool
    agt_username: str | None
    has_agt_password: bool
    has_private_key: bool
    public_key_pem: str | None
    key_generated_at: datetime | None
    key_source: KeySource | None
    vat_regime: VatRegime
    eac_code: str
    establishment_number: str
    agt_mode: str
    agt_environment: str
    software_validation_number: str | None


class FiscalSettingsUpdate(BaseModel):
    enabled: bool | None = None
    agt_username: str | None = Field(None, max_length=150)
    agt_password: str | None = Field(None, min_length=1, max_length=500)
    vat_regime: VatRegime | None = None
    eac_code: str | None = Field(None, pattern=r"^\d{5}$")
    establishment_number: str | None = Field(None, min_length=1, max_length=20)

    @field_validator("establishment_number", mode="before")
    @classmethod
    def normalize_establishment(cls, value):
        if not isinstance(value, str):
            return value
        value = value.strip()
        return HEAD_OFFICE if value.upper() == HEAD_OFFICE else value


class FiscalKeyImport(BaseModel):
    private_key_pem: SecretStr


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

    @field_validator("document_type")
    @classmethod
    def refuse_legacy_receipt(cls, value: InvoiceDocumentType) -> InvoiceDocumentType:
        if value.value == LEGACY_RECEIPT:
            raise ValueError("A AGT já não aceita séries RC para recibos; solicite uma série RG")
        return value
