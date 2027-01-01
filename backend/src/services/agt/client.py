import logging
import threading
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from src.core.config import settings
from src.services.agt.constants import (
    AGT_ERROR_MESSAGES,
    AGT_RESULT_DONE_ALL_VALID,
    AGT_RESULT_DONE_MIXED,
    AGT_RESULT_DONE_NONE_VALID,
    MAX_DOCUMENTS_PER_REQUEST,
)
from src.services.agt.schema2 import validate_payload

logger = logging.getLogger("patas.agt")


AGT_MESSAGES: dict[str, str] = {
    **AGT_ERROR_MESSAGES,
    "E48": "Estabelecimento desconhecido na AGT; confirme o número do estabelecimento (ou SEDE) na configuração fiscal",
    "E49": "A AGT recusou a criação da série",
    "E93": "Documento desconhecido na AGT",
    "E95": "NIF do emissor da chamada diferente do NIF do documento",
    "E96": "O pedido ainda está em processamento na AGT",
    "E97": "Consulta prematura; a AGT pede para aguardar",
}
PERMANENT_ERRORS = frozenset({"E94", "E95"})
TEMPORARY_ERRORS = frozenset({"E96", "E97", "E98"})
DUPLICATE_ERROR = "E09"
UNKNOWN_DOCUMENT_ERROR = "E93"
RATE_LIMIT_ERROR = "E98"


@dataclass(frozen=True)
class AgtCredentials:
    username: str | None = None
    password: str | None = field(default=None, repr=False)


class AgtError(Exception):
    def __init__(self, message: str, errors: list[dict] | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.errors = errors or []
        self.status_code = status_code

    @property
    def codes(self) -> set[str]:
        return {str(error.get("idError") or "") for error in self.errors}


class AgtTransientError(AgtError):
    """Worth repeating later. `uncertain` means the AGT may already have processed the request."""

    def __init__(
        self,
        message: str,
        errors: list[dict] | None = None,
        status_code: int | None = None,
        *,
        uncertain: bool = False,
    ):
        super().__init__(message, errors, status_code)
        self.uncertain = uncertain

    @property
    def rate_limited(self) -> bool:
        return self.status_code == 429 or RATE_LIMIT_ERROR in self.codes


class AgtRejectedError(AgtError):
    @property
    def permanent(self) -> bool:
        return bool(self.codes & PERMANENT_ERRORS)


class AgtClient(Protocol):
    def registar_factura(self, payload: dict, credentials: AgtCredentials) -> dict: ...

    def obter_estado(self, payload: dict, credentials: AgtCredentials) -> dict: ...

    def solicitar_serie(self, payload: dict, credentials: AgtCredentials) -> dict: ...

    def listar_series(self, payload: dict, credentials: AgtCredentials) -> dict: ...

    def consultar_factura(self, payload: dict, credentials: AgtCredentials) -> dict: ...


def normalize_errors(data: Any) -> list[dict]:
    if isinstance(data, list):
        raw = data
    elif isinstance(data, dict):
        raw = []
        for key in ("errorList", "requestErrorList"):
            value = data.get(key)
            raw.extend(value if isinstance(value, list) else [value])
        if data.get("idError") or data.get("errorCode"):
            raw.append(data)
    else:
        return []
    errors = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        code = str(item.get("idError") or item.get("errorCode") or "")
        description = str(item.get("descriptionError") or item.get("errorDescription") or AGT_MESSAGES.get(code, ""))
        if not code and not description:
            continue
        error = {"idError": code, "descriptionError": description}
        if item.get("documentNo"):
            error["documentNo"] = str(item["documentNo"])
        errors.append(error)
    return errors


def describe_errors(errors: list[dict]) -> str:
    parts = []
    for error in errors:
        code = error.get("idError") or ""
        description = error.get("descriptionError") or AGT_MESSAGES.get(code, "")
        parts.append(": ".join(part for part in (code, description) if part))
    return "; ".join(parts)


def error_from_response(errors: list[dict], status: int) -> AgtError:
    """Classify a refused call. The AGT codes win over the HTTP status (schema 2.0: 422 may be either)."""
    codes = {error["idError"] for error in errors}
    details = f": {describe_errors(errors)}" if errors else ""
    if codes & PERMANENT_ERRORS:
        return AgtRejectedError(f"A AGT recusou o pedido{details}", errors, status)
    if status == 429 or RATE_LIMIT_ERROR in codes:
        return AgtTransientError(
            "A AGT recebeu demasiados pedidos repetidos; tente mais tarde",
            errors or [{"idError": RATE_LIMIT_ERROR, "descriptionError": AGT_MESSAGES[RATE_LIMIT_ERROR]}],
            status,
        )
    if codes & TEMPORARY_ERRORS:
        return AgtTransientError(f"A AGT ainda não pode responder{details}", errors, status)
    if status >= 500 or status == 408:
        return AgtTransientError("A AGT está temporariamente indisponível", errors, status, uncertain=True)
    if status == 425 or (status == 422 and not errors):
        return AgtTransientError("A AGT ainda não pode responder", errors, status)
    if status in {401, 403}:
        return AgtRejectedError(f"A AGT recusou as credenciais da clínica{details}", errors, status)
    return AgtRejectedError(f"A AGT recusou o pedido{details}", errors, status)


class HttpAgtClient:
    def __init__(self, base_url: str, timeout: float, transport: httpx.BaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport

    def _post(self, operation: str, payload: dict, credentials: AgtCredentials) -> dict:
        if not credentials.username or not credentials.password:
            raise AgtRejectedError("As credenciais AGT da clínica não estão configuradas")
        if ":" in credentials.username:
            raise AgtRejectedError("O utilizador AGT da clínica não pode conter dois pontos")
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as http:
                response = http.post(
                    f"{self.base_url}/{operation}",
                    json=payload,
                    headers={"Accept": "application/json"},
                    auth=httpx.BasicAuth(credentials.username, credentials.password),
                )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise AgtTransientError("Não foi possível contactar a AGT") from exc
        except httpx.TimeoutException as exc:
            raise AgtTransientError("A AGT não respondeu dentro do tempo limite", uncertain=True) from exc
        except httpx.HTTPError as exc:
            raise AgtTransientError("A ligação à AGT foi interrompida", uncertain=True) from exc

        try:
            data = response.json() if response.content else None
        except ValueError:
            data = None
        status = response.status_code
        logger.info("AGT %s -> HTTP %s", operation, status)
        if not 200 <= status < 300:
            raise error_from_response(normalize_errors(data), status)
        if not isinstance(data, dict):
            raise AgtTransientError("A AGT devolveu uma resposta inválida", status_code=status, uncertain=True)
        return data

    def registar_factura(self, payload: dict, credentials: AgtCredentials) -> dict:
        return self._post("registarFactura", payload, credentials)

    def obter_estado(self, payload: dict, credentials: AgtCredentials) -> dict:
        return self._post("obterEstado", payload, credentials)

    def solicitar_serie(self, payload: dict, credentials: AgtCredentials) -> dict:
        return self._post("solicitarSerie", payload, credentials)

    def listar_series(self, payload: dict, credentials: AgtCredentials) -> dict:
        return self._post("listarSeries", payload, credentials)

    def consultar_factura(self, payload: dict, credentials: AgtCredentials) -> dict:
        return self._post("consultarFactura", payload, credentials)


class MockAgtClient:
    """In-memory AGT. Unless `strict` is off, it refuses payloads that do not follow schema 2.0."""

    def __init__(self, series_size: int = 1000, *, strict: bool = True):
        self.series_size = series_size
        self.strict = strict
        self.poll_script: list[str] = []
        self.invalid_documents: dict[str, list[dict]] = {}
        self.fail_next: list[Exception] = []
        self.lose_responses = 0
        self.calls: list[tuple[str, dict]] = []
        self.requests: dict[str, dict] = {}
        self.documents: dict[tuple[str, str], dict] = {}
        self.series: dict[str, list[dict]] = {}
        self._registered: dict[tuple[str, str, str], str] = {}
        self._counter = 0
        self._lock = threading.Lock()

    def _enter(self, operation: str, payload: dict) -> None:
        self.calls.append((operation, payload))
        if self.fail_next:
            raise self.fail_next.pop(0)
        if self.strict:
            errors = validate_payload(operation, payload)
            if errors:
                raise error_from_response(errors, 400)

    def _leave(self, response: dict) -> dict:
        if self.lose_responses:
            self.lose_responses -= 1
            raise AgtTransientError("A AGT não respondeu dentro do tempo limite", uncertain=True)
        return response

    def _next(self) -> int:
        self._counter += 1
        return self._counter

    def registar_factura(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("registarFactura", payload)
            documents = payload.get("documents") or []
            if len(documents) > MAX_DOCUMENTS_PER_REQUEST or str(len(documents)) != str(payload.get("numberOfEntries")):
                raise AgtRejectedError(
                    "A AGT recusou o pedido",
                    [{"idError": "E01", "descriptionError": "Número de documentos inválido"}],
                    400,
                )
            request_id = f"MOCK-{self._next():08d}"
            nif = payload.get("taxRegistrationNumber", "")
            duplicates = {}
            for document in documents:
                number = document["documentNo"]
                key = (nif, number, document.get("documentStatus", "N"))
                if key in self._registered:
                    duplicates[number] = self._registered[key]
                    continue
                self.documents[(nif, number)] = document
                if number not in self.invalid_documents:
                    self._registered[key] = request_id
            self.requests[request_id] = {
                "nif": nif,
                "documents": [document["documentNo"] for document in documents],
                "duplicates": duplicates,
            }
            return self._leave({"requestID": request_id, "errorList": []})

    def obter_estado(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("obterEstado", payload)
            request_id = payload.get("requestID")
            request = self.requests.get(request_id)
            if not request:
                raise AgtRejectedError(
                    "A AGT recusou o pedido", [{"idError": "E40", "descriptionError": "Pedido desconhecido"}], 400
                )
            if self.poll_script:
                return self._leave({"requestID": request_id, "resultCode": int(self.poll_script.pop(0))})
            statuses = []
            for document_no in request["documents"]:
                errors = self.invalid_documents.get(document_no)
                if document_no in request["duplicates"]:
                    errors = [{"idError": DUPLICATE_ERROR, "descriptionError": AGT_MESSAGES[DUPLICATE_ERROR]}]
                entry = {"documentNo": document_no, "documentStatus": "I" if errors else "V"}
                if errors:
                    entry["errorList"] = [{**error, "documentNo": document_no} for error in errors]
                statuses.append(entry)
            invalid = sum(1 for entry in statuses if entry["documentStatus"] == "I")
            if not invalid:
                code = AGT_RESULT_DONE_ALL_VALID
            elif invalid == len(statuses):
                code = AGT_RESULT_DONE_NONE_VALID
            else:
                code = AGT_RESULT_DONE_MIXED
            response = {
                "requestID": request_id,
                "resultCode": int(code),
                "documentStatusList": statuses,
                "requestErrorList": [],
            }
            if request["duplicates"]:
                response["successRequestID"] = next(iter(request["duplicates"].values()))
            return self._leave(response)

    def solicitar_serie(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("solicitarSerie", payload)
            nif = payload.get("taxRegistrationNumber", "")
            document_type = payload["documentType"]
            year = int(payload["seriesYear"])
            code = f"{document_type}{year % 100:02d}M{self._next():03d}"
            self.series.setdefault(nif, []).append({
                "seriesCode": code,
                "seriesYear": year,
                "seriesStatus": "A",
                "documentType": document_type,
                "seriesCreationDate": f"{year}-01-01",
                "firstDocumentApproved": "1",
                "lastDocumentApproved": str(self.series_size),
                "firstDocumentCreated": "",
                "lastDocumentCreated": "",
                "invoicingMethod": "FESF",
                "seriesContingencyIndicator": payload.get("seriesContingencyIndicator", "N"),
            })
            return self._leave({
                "resultCode": 1,
                "errorList": [],
                "seriesFEResult": {
                    "seriesCode": code,
                    "authorizedQuantity": str(self.series_size),
                    "firstDocumentNo": "1",
                    "lastDocumentNo": str(self.series_size),
                },
            })

    def listar_series(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("listarSeries", payload)
            items = [
                item for item in self.series.get(payload.get("taxRegistrationNumber", ""), [])
                if not payload.get("documentType") or item["documentType"] == payload["documentType"]
            ]
            return self._leave(
                {"resultCode": 1, "errorList": [], "seriesResultCount": len(items), "seriesInfo": items}
            )

    def consultar_factura(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("consultarFactura", payload)
            number = payload.get("documentNo") or payload.get("invoiceNo") or ""
            document = self.documents.get((payload.get("taxRegistrationNumber", ""), number))
            rejected = any(
                error.get("idError") != DUPLICATE_ERROR for error in self.invalid_documents.get(number, [])
            )
            if not document or rejected:
                raise error_from_response(
                    [{"idError": UNKNOWN_DOCUMENT_ERROR, "descriptionError": AGT_MESSAGES[UNKNOWN_DOCUMENT_ERROR]}], 400
                )
            return self._leave({"documentNo": number, "validationStatus": "V", "documents": [document]})


_override: AgtClient | None = None
_mock_client: MockAgtClient | None = None


def get_agt_client() -> AgtClient:
    global _mock_client
    if _override is not None:
        return _override
    if settings.AGT_MODE == "agt":
        return HttpAgtClient(settings.AGT_BASE_URL, settings.AGT_TIMEOUT_SECONDS)
    if _mock_client is None:
        _mock_client = MockAgtClient()
    return _mock_client


def set_agt_client(client: AgtClient | None) -> None:
    global _override
    _override = client
