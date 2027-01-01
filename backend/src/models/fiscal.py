import enum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship

from src.core.database import Base
from src.core.timezones import utc_now


class VatRegime(str, enum.Enum):
    GENERAL = "GERAL"
    SIMPLIFIED = "SIMPLIFICADO"
    EXCLUSION = "EXCLUSAO"


class SeriesStatus(str, enum.Enum):
    OPEN = "A"
    IN_USE = "U"
    CLOSED = "F"


class KeySource(str, enum.Enum):
    GENERATED = "generated"
    IMPORTED = "imported"


class AgtOperation(str, enum.Enum):
    REGISTER = "registarFactura"
    STATUS = "obterEstado"
    QUERY = "consultarFactura"


class AgtErrorKind(str, enum.Enum):
    TEMPORARY = "temporary"
    REJECTED = "rejected"
    BLOCKED = "blocked"


def _enum(enum_cls, length: int):
    return Enum(
        enum_cls, native_enum=False, length=length, values_callable=lambda enum: [item.value for item in enum]
    )


class ClinicFiscalSettings(Base):
    __tablename__ = "clinic_fiscal_settings"

    id = Column(Integer, primary_key=True)
    clinic_id = Column(Integer, ForeignKey("clinics.id"), nullable=False, unique=True)
    enabled = Column(Boolean, nullable=False, default=False)
    agt_username = Column(String(150), nullable=True)
    agt_password_enc = Column(Text, nullable=True)
    private_key_enc = Column(Text, nullable=True)
    public_key_pem = Column(Text, nullable=True)
    key_generated_at = Column(DateTime, nullable=True)
    key_source = Column(_enum(KeySource, 10), nullable=True)
    vat_regime = Column(
        Enum(VatRegime, native_enum=False, values_callable=lambda enum: [item.value for item in enum]),
        nullable=False,
        default=VatRegime.GENERAL,
    )
    eac_code = Column(String(10), nullable=False, default="75000")
    establishment_number = Column(String(20), nullable=False, default="1")
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    clinic = relationship("Clinic")


class FiscalSeries(Base):
    __tablename__ = "fiscal_series"

    id = Column(Integer, primary_key=True)
    clinic_id = Column(Integer, ForeignKey("clinics.id"), nullable=False, index=True)
    document_type = Column(String(2), nullable=False)
    series_code = Column(String(64), nullable=False)
    series_year = Column(Integer, nullable=False)
    contingency = Column(Boolean, nullable=False, default=False)
    establishment_number = Column(String(20), nullable=True)
    first_number = Column(Integer, nullable=False, default=1)
    last_number = Column(Integer, nullable=True)
    next_number = Column(Integer, nullable=False, default=1)
    status = Column(
        Enum(SeriesStatus, native_enum=False, values_callable=lambda enum: [item.value for item in enum]),
        nullable=False,
        default=SeriesStatus.OPEN,
    )
    created_at = Column(DateTime, default=utc_now)

    __table_args__ = (UniqueConstraint("clinic_id", "series_code", name="uq_fiscal_series_clinic_code"),)


class AgtSubmission(Base):
    __tablename__ = "agt_submissions"

    id = Column(Integer, primary_key=True)
    clinic_id = Column(Integer, ForeignKey("clinics.id"), nullable=False, index=True)
    submission_uuid = Column(String(36), nullable=False, unique=True)
    request_id = Column(String(100), nullable=True)
    result_code = Column(String(4), nullable=True)
    next_operation = Column(_enum(AgtOperation, 20), nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    send_attempts = Column(Integer, nullable=False, default=0)
    document_count = Column(Integer, nullable=True)
    follows_duplicate = Column(Boolean, nullable=False, default=False)
    error_kind = Column(_enum(AgtErrorKind, 10), nullable=True)
    next_poll_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    invoices = relationship("Invoice", back_populates="agt_submission")
