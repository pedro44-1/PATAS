import logging
import threading
from dataclasses import dataclass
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

logger = logging.getLogger("patas.agt")


@dataclass(frozen=True)
class AgtCredentials:
    username: str | None = None
    password: str | None = None


class AgtError(Exception):
    def __init__(self, message: str, errors: list[dict] | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.errors = errors or []
        self.status_code = status_code


class AgtTransientError(AgtError):
    pass


class AgtRejectedError(AgtError):
    pass


class AgtClient(Protocol):
    def registar_factura(self, payload: dict, credentials: AgtCredentials) -> dict: ...

    def obter_estado(self, payload: dict, credentials: AgtCredentials) -> dict: ...

    def solicitar_serie(self, payload: dict, credentials: AgtCredentials) -> dict: ...

    def listar_series(self, payload: dict, credentials: AgtCredentials) -> dict: ...

    def consultar_factura(self, payload: dict, credentials: AgtCredentials) -> dict: ...


def normalize_errors(data: Any) -> list[dict]:
    if not isinstance(data, dict):
        return []
    raw = data.get("errorList")
    if raw is None and data.get("idError"):
        raw = [data]
    if isinstance(raw, dict):
        raw = [raw]
    errors = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        error = {
            "idError": str(item.get("idError") or ""),
            "descriptionError": str(
                item.get("descriptionError") or AGT_ERROR_MESSAGES.get(str(item.get("idError")), "")
            ),
        }
        if item.get("documentNo"):
            error["documentNo"] = str(item["documentNo"])
        errors.append(error)
    return errors


def describe_errors(errors: list[dict]) -> str:
    return "; ".join(
        f"{error.get('idError')}: {error.get('descriptionError') or AGT_ERROR_MESSAGES.get(error.get('idError', ''), '')}"
        for error in errors
    )


class HttpAgtClient:
    def __init__(self, base_url: str, timeout: float, transport: httpx.BaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport

    def _post(self, operation: str, payload: dict, credentials: AgtCredentials) -> dict:
        if not credentials.username or not credentials.password:
            raise AgtRejectedError("As credenciais AGT da clínica não estão configuradas")
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "Username": credentials.username,
            "Password": credentials.password,
        }
        try:
            with httpx.Client(timeout=self.timeout, transport=self.transport) as http:
                response = http.post(f"{self.base_url}/{operation}", json=payload, headers=headers)
        except httpx.TimeoutException as exc:
            raise AgtTransientError("A AGT não respondeu dentro do tempo limite") from exc
        except httpx.HTTPError as exc:
            raise AgtTransientError("Não foi possível contactar a AGT") from exc

        try:
            data = response.json() if response.content else {}
        except ValueError:
            data = None
        status = response.status_code
        logger.info("AGT %s -> HTTP %s", operation, status)
        if status == 429:
            raise AgtTransientError(
                "A AGT recebeu demasiados pedidos repetidos; tente mais tarde",
                normalize_errors(data) or [{"idError": "E98", "descriptionError": AGT_ERROR_MESSAGES["E98"]}],
                status,
            )
        if status >= 500:
            raise AgtTransientError("A AGT está temporariamente indisponível", normalize_errors(data), status)
        if status in {401, 403}:
            raise AgtRejectedError("A AGT recusou as credenciais da clínica", normalize_errors(data), status)
        if status >= 400:
            errors = normalize_errors(data)
            if status == 422 and not errors:
                errors = [{"idError": "E94", "descriptionError": AGT_ERROR_MESSAGES["E94"]}]
            raise AgtRejectedError(
                "A AGT recusou o pedido" + (f": {describe_errors(errors)}" if errors else ""),
                errors,
                status,
            )
        if not isinstance(data, dict):
            raise AgtTransientError("A AGT devolveu uma resposta inválida", status_code=status)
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
    def __init__(self, series_size: int = 1000):
        self.series_size = series_size
        self.poll_script: list[str] = []
        self.invalid_documents: dict[str, list[dict]] = {}
        self.fail_next: list[Exception] = []
        self.calls: list[tuple[str, dict]] = []
        self.requests: dict[str, dict] = {}
        self.documents: dict[tuple[str, str], dict] = {}
        self.series: dict[str, list[dict]] = {}
        self._counter = 0
        self._lock = threading.Lock()

    def _enter(self, operation: str, payload: dict) -> None:
        self.calls.append((operation, payload))
        if self.fail_next:
            raise self.fail_next.pop(0)

    def _next(self) -> int:
        self._counter += 1
        return self._counter

    def registar_factura(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("registarFactura", payload)
            documents = payload.get("documents") or []
            if len(documents) > MAX_DOCUMENTS_PER_REQUEST or str(len(documents)) != payload.get("numberOfEntries"):
                raise AgtRejectedError(
                    "A AGT recusou o pedido",
                    [{"idError": "E01", "descriptionError": "Número de documentos inválido"}],
                    400,
                )
            request_id = f"MOCK-{self._next():08d}"
            nif = payload.get("taxRegistrationNumber", "")
            self.requests[request_id] = {"nif": nif, "documents": [doc["documentNo"] for doc in documents]}
            for document in documents:
                self.documents[(nif, document["documentNo"])] = document
            return {"requestID": request_id, "errorList": []}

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
                return {"requestID": request_id, "resultCode": self.poll_script.pop(0)}
            statuses = []
            for document_no in request["documents"]:
                errors = self.invalid_documents.get(document_no)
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
            return {
                "requestID": request_id,
                "resultCode": code,
                "documentStatusList": statuses,
                "requestErrorList": [],
            }

    def solicitar_serie(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("solicitarSerie", payload)
            nif = payload.get("taxRegistrationNumber", "")
            document_type = payload["documentType"]
            year = int(payload["seriesYear"])
            code = f"{document_type}{year % 100:02d}M{self._next():03d}"
            self.series.setdefault(nif, []).append({
                "seriesCode": code,
                "seriesYear": str(year),
                "seriesStatus": "A",
                "documentType": document_type,
                "seriesCreationDate": f"{year}-01-01",
                "firstDocumentCreated": "",
                "lastDocumentCreated": "",
                "invoicingMethod": "FESF",
                "seriesContingencyIndicator": payload.get("seriesContingencyIndicator", "N"),
            })
            return {
                "resultCode": "0",
                "errorList": [],
                "seriesFEResult": {
                    "seriesCode": code,
                    "authorizedQuantity": str(self.series_size),
                    "firstDocumentNo": "1",
                    "lastDocumentNo": str(self.series_size),
                },
            }

    def listar_series(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("listarSeries", payload)
            items = [
                item for item in self.series.get(payload.get("taxRegistrationNumber", ""), [])
                if not payload.get("documentType") or item["documentType"] == payload["documentType"]
            ]
            return {"resultCode": "0", "errorList": [], "seriesResultCount": str(len(items)), "seriesInfo": items}

    def consultar_factura(self, payload: dict, credentials: AgtCredentials) -> dict:
        with self._lock:
            self._enter("consultarFactura", payload)
            document = self.documents.get((payload.get("taxRegistrationNumber", ""), payload.get("invoiceNo", "")))
            if not document:
                return {"resultCode": "2", "errorList": [{"idError": "E34", "descriptionError": "Documento inexistente"}]}
            return {"resultCode": "0", "errorList": [], "document": document}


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
