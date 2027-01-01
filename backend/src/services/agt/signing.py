import base64
import json
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey, RSAPublicKey

from src.core.config import settings


class SignatureError(ValueError):
    pass


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def jws_header() -> dict[str, str]:
    if settings.AGT_JWS_HEADER_TYP == "JOSE":
        return {"typ": "JOSE", "alg": "RS256"}
    return {"alg": "RS256", "typ": "JWT"}


def signing_payload(fields: list[tuple[str, Any]]) -> str:
    return json.dumps(dict(fields), ensure_ascii=False, separators=(",", ":"))


def sign_jws(fields: list[tuple[str, Any]], private_key: RSAPrivateKey) -> str:
    header = _b64url(json.dumps(jws_header(), separators=(",", ":")).encode("utf-8"))
    payload = _b64url(signing_payload(fields).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    signature = private_key.sign(signing_input, padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{payload}.{_b64url(signature)}"


def read_jws_claims(token: str) -> dict:
    try:
        _, payload, _ = token.split(".")
        return json.loads(_b64url_decode(payload))
    except ValueError as exc:
        raise SignatureError("JWS compacto inválido") from exc


def verify_jws(token: str, public_key: RSAPublicKey | str) -> dict:
    if isinstance(public_key, str):
        loaded = serialization.load_pem_public_key(public_key.encode("ascii"))
        if not isinstance(loaded, RSAPublicKey):
            raise SignatureError("A chave pública tem de ser RSA")
        public_key = loaded
    try:
        header, payload, signature = token.split(".")
    except ValueError as exc:
        raise SignatureError("JWS compacto inválido") from exc
    if json.loads(_b64url_decode(header)).get("alg") != "RS256":
        raise SignatureError("Algoritmo JWS inesperado")
    try:
        public_key.verify(
            _b64url_decode(signature),
            f"{header}.{payload}".encode("ascii"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except InvalidSignature as exc:
        raise SignatureError("Assinatura JWS inválida") from exc
    return json.loads(_b64url_decode(payload))
