import base64
import hashlib
from functools import lru_cache
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

from src.core.config import settings

RSA_KEY_SIZE = 2048
MAX_PRIVATE_KEY_PEM_LENGTH = 20_000


class FiscalKeyError(RuntimeError):
    pass


class FiscalKeyImportError(ValueError):
    pass


def generate_rsa_keypair() -> tuple[str, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=RSA_KEY_SIZE)
    return private_key_pem(key), public_key_pem(key)


def private_key_pem(key: RSAPrivateKey) -> str:
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")


def public_key_pem(key: RSAPrivateKey) -> str:
    return key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")


def load_private_key(pem: str | bytes) -> RSAPrivateKey:
    data = pem.encode("ascii") if isinstance(pem, str) else pem
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key, RSAPrivateKey):
        raise FiscalKeyError("A chave privada tem de ser RSA")
    return key


def import_rsa_keypair(pem: str) -> tuple[str, str]:
    """Normalise a taxpayer key issued by the AGT. Errors never quote the supplied text."""
    if len(pem) > MAX_PRIVATE_KEY_PEM_LENGTH:
        raise FiscalKeyImportError("A chave privada é demasiado grande")
    try:
        key = serialization.load_pem_private_key(pem.strip().encode("ascii"), password=None)
    except TypeError:
        raise FiscalKeyImportError("A chave privada está protegida por palavra-passe; importe-a sem cifra") from None
    except (ValueError, UnsupportedAlgorithm):
        raise FiscalKeyImportError("A chave privada não é um ficheiro PEM válido") from None
    if not isinstance(key, RSAPrivateKey):
        raise FiscalKeyImportError("A chave privada tem de ser RSA")
    if key.key_size < RSA_KEY_SIZE:
        raise FiscalKeyImportError(f"A chave RSA tem de ter pelo menos {RSA_KEY_SIZE} bits")
    return private_key_pem(key), public_key_pem(key)


def _fernet_key() -> bytes:
    configured = settings.FISCAL_KEY_ENCRYPTION_KEY
    if configured and configured.get_secret_value():
        return configured.get_secret_value().encode("ascii")
    if settings.AGT_MODE == "agt":
        raise FiscalKeyError("FISCAL_KEY_ENCRYPTION_KEY não está configurada")
    # Mock/dev only: deterministic key derived from SECRET_KEY so local data stays decryptable.
    digest = hashlib.sha256(f"patas-fiscal:{settings.SECRET_KEY}".encode()).digest()
    return base64.urlsafe_b64encode(digest)


def _fernet() -> Fernet:
    return Fernet(_fernet_key())


def encrypt_secret(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise FiscalKeyError("Não foi possível decifrar o segredo fiscal armazenado") from exc


def load_issuer_key(private_key_enc: str | None) -> RSAPrivateKey:
    if not private_key_enc:
        raise FiscalKeyError("A clínica não tem chave privada de assinatura")
    return load_private_key(decrypt_secret(private_key_enc))


@lru_cache(maxsize=1)
def software_private_key() -> RSAPrivateKey:
    path = settings.AGT_SOFTWARE_PRIVATE_KEY_PATH
    if path:
        return load_private_key(Path(path).read_bytes())
    if settings.AGT_MODE == "agt":
        raise FiscalKeyError("AGT_SOFTWARE_PRIVATE_KEY_PATH não está configurado")
    return rsa.generate_private_key(public_exponent=65537, key_size=RSA_KEY_SIZE)
