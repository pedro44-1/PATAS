import os
from typing import Any, Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings

AGT_SUPPORTED_SCHEMA_VERSION = "2.0"


class Settings(BaseSettings):
    APP_ENV: str = "development"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "dev-secret-change-in-production")
    ENCRYPTION_KEY: str = os.getenv("ENCRYPTION_KEY", "dev-encryption-change-in-production")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    APP_TIMEZONE: str = "Africa/Luanda"

    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql://patas:patas_dev_password@db:5432/patas"
    )

    REDIS_URL: str = os.getenv("REDIS_URL", "redis://redis:6379/0")

    CORS_ORIGINS: str = os.getenv("CORS_ORIGINS", "http://localhost:3000,http://localhost:5173")

    WHATSAPP_ENABLED: bool = False
    WHATSAPP_GRAPH_API_VERSION: str = ""
    WHATSAPP_PHONE_NUMBER_ID: str = ""
    WHATSAPP_ACCESS_TOKEN: SecretStr = SecretStr("")
    WHATSAPP_APP_SECRET: SecretStr = SecretStr("")
    WHATSAPP_VERIFY_TOKEN: SecretStr = SecretStr("")
    WHATSAPP_REQUEST_TIMEOUT_SECONDS: float = 10.0
    AGT_MODE: str = "mock"
    AGT_BASE_URL: str = "https://sifphml.minfin.gov.ao/sigt/fe/v1"
    AGT_SCHEMA_VERSION: str = AGT_SUPPORTED_SCHEMA_VERSION
    AGT_TIMEOUT_SECONDS: float = 30.0
    AGT_SOFTWARE_PRODUCT_ID: str = "PATAS"
    AGT_SOFTWARE_PRODUCT_VERSION: str = "1.0.0"
    AGT_SOFTWARE_VALIDATION_NUMBER: str | None = None
    AGT_SOFTWARE_PRIVATE_KEY_PATH: str | None = None
    AGT_SIGNATURE_VERSION: int = Field(1, ge=1)
    AGT_JWS_HEADER_TYP: Literal["JWT", "JOSE"] = "JWT"
    AGT_SOFTWARE_SIGNATURE_SCOPE: Literal["full", "core"] = "full"
    AGT_SERIES_SIGNATURE_INCLUDES_CONTINGENCY: bool = False
    AGT_SERIES_OMIT_SIGNATURE_VERSION: bool = False
    AGT_QUERY_DOCUMENT_PARAMETER: Literal["invoiceNo", "documentNo"] = "invoiceNo"
    AGT_COMPANY_NAME_SOURCE: Literal["customer", "issuer"] = "customer"
    FISCAL_KEY_ENCRYPTION_KEY: SecretStr | None = None
    AGT_WORKER_ENABLED: bool = False
    AGT_POLL_INTERVAL_SECONDS: int = 30

    @field_validator(
        "AGT_SOFTWARE_VALIDATION_NUMBER",
        "AGT_SOFTWARE_PRIVATE_KEY_PATH",
        "FISCAL_KEY_ENCRYPTION_KEY",
        mode="before",
    )
    @classmethod
    def _empty_as_none(cls, value: Any) -> Any:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def CORS_ORIGINS_LIST(self) -> list[str]:
        raw = self.CORS_ORIGINS.strip()
        if not raw:
            return ["*"]
        return [o.strip() for o in raw.split(",")]

    class Config:
        env_file = ".env"
        extra = "ignore"

    def model_post_init(self, __context: Any, /) -> None:
        if self.APP_ENV == "production" and self.SECRET_KEY in (
            "dev-secret-change-in-production",
            "change-me-in-production",
        ):
            raise ValueError(
                "SECRET_KEY must be changed in production! "
                "Generate a secure key and set it via environment variable."
            )

        if self.WHATSAPP_ENABLED:
            required = {
                "WHATSAPP_GRAPH_API_VERSION": self.WHATSAPP_GRAPH_API_VERSION,
                "WHATSAPP_PHONE_NUMBER_ID": self.WHATSAPP_PHONE_NUMBER_ID,
                "WHATSAPP_ACCESS_TOKEN": self.WHATSAPP_ACCESS_TOKEN.get_secret_value(),
                "WHATSAPP_APP_SECRET": self.WHATSAPP_APP_SECRET.get_secret_value(),
                "WHATSAPP_VERIFY_TOKEN": self.WHATSAPP_VERIFY_TOKEN.get_secret_value(),
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError(
                    "WhatsApp integration is enabled but required settings are missing: "
                    + ", ".join(missing)
                )

        if self.AGT_MODE not in {"mock", "agt"}:
            raise ValueError("AGT_MODE must be 'mock' or 'agt'")

        if self.AGT_SCHEMA_VERSION != AGT_SUPPORTED_SCHEMA_VERSION:
            raise ValueError(
                f"AGT_SCHEMA_VERSION must be {AGT_SUPPORTED_SCHEMA_VERSION}; AGT no longer accepts schema 1"
            )

        if self.AGT_MODE == "agt":
            required = {
                "AGT_SOFTWARE_VALIDATION_NUMBER": self.AGT_SOFTWARE_VALIDATION_NUMBER,
                "AGT_SOFTWARE_PRIVATE_KEY_PATH": self.AGT_SOFTWARE_PRIVATE_KEY_PATH,
                "FISCAL_KEY_ENCRYPTION_KEY": (
                    self.FISCAL_KEY_ENCRYPTION_KEY.get_secret_value() if self.FISCAL_KEY_ENCRYPTION_KEY else None
                ),
            }
            missing = [name for name, value in required.items() if not value]
            if missing:
                raise ValueError(
                    "AGT electronic invoicing is enabled but required settings are missing: "
                    + ", ".join(missing)
                )

settings = Settings()
