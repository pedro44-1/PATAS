# Backend services

## Purpose

Own reusable side effects and integrations under `backend/src/services`, including audit logging, cache/token-blacklist behavior, the AGT e-invoicing package (`agt/`), WhatsApp Cloud API boundary, and clinic clinical-catalogue defaults.

## Ownership

Services encapsulate side effects that should not be duplicated in routers. They do not own HTTP route registration or database schema history.

## Local Contracts

- Audit mutations and security events using the existing audit service contract.
- Cache and blacklist operations must degrade according to the existing application health/error behavior.
- `agt/` implements the AGT e-invoicing contract with schema 2.0 (schema 1 is refused): `constants.py` (IVA rates NOR 14 / INT 7 / RED 5 / ISE 0, regime exemption codes SIMPLIFICADO→M00 and EXCLUSAO→M04, exemption mentions, result/error codes, max 30 documents per request) and `tax.py` (line tax resolution and totals). FT/FR `creditAmount` is truncated to the cent, `taxContribution` and NC `debitAmount` round up. Partial NCs credit the cumulative share minus what was already credited, so notes that credit everything add up exactly to the invoice. Tax is computed only here; routers and the frontend never recompute it.
- `AGT_MODE=mock` (default) never calls AGT; `agt` POSTs JSON to `AGT_BASE_URL/<operation>` with HTTP Basic credentials of the clinic, and refuses to sign unless `key_source` is `imported` (the taxpayer key issued by AGT; locally generated keys work only in mock). The mock validates every request with `schema2.py` unless built with `strict=False`. Amounts, quantities, `lineNumber`, `lineNo`, `numberOfEntries` and `seriesYear` are JSON numbers; amounts never exceed two decimals. Lines map `unitPriceBase` from `unit_price` (before discount), `unitPrice` from `unit_price_base` (after discount), and `operationType` from the line kind (`SERVICE`→`SG`, `PRODUCT`→`TB`).
- Signatures are compact JWS RS256: `jwsSoftwareSignature` with the producer key (`AGT_SOFTWARE_PRIVATE_KEY_PATH`), `jwsDocumentSignature` and request `jwsSignature` with the clinic key. Signed-payload field order lives in one serializer, and the variants the AGT documentation leaves ambiguous are explicit settings (`AGT_SIGNATURE_VERSION`, `AGT_JWS_HEADER_TYP`, `AGT_SOFTWARE_SIGNATURE_SCOPE`, `AGT_SERIES_SIGNATURE_INCLUDES_CONTINGENCY`, `AGT_SERIES_OMIT_SIGNATURE_VERSION`, `AGT_QUERY_DOCUMENT_PARAMETER`, `AGT_COMPANY_NAME_SOURCE`); change them only with a written AGT answer. `solicitarSerie` signs NIF, establishment, year and document type; `listarSeries` signs only the NIF.
- Before allocating a number, `validate_document` checks the built document locally (E16, E17, E21 to E24, NC reference, field sizes, decimals, three-character exemption code). Once signed, the identity and totals sent to AGT are read from the stored signature; issued documents are never re-signed or recalculated.
- `documentStatus` A in `registarFactura` is unconfirmed for schema 2.0 and no `anularFactura` payload is published; do not rely on cancellation against the real AGT before it answers.
- Issuing allocates the next number of an open `FiscalSeries` atomically (row lock), signs, and sets `agt_status=pending`; submission (`registarFactura`, ≤30 documents) and polling (`obterEstado`; codes 7/8 mean retry later, E98/429 backs off) run in the worker. `AgtSubmission` is a resumable queue: each call is leased before it leaves, the same documents are resent with the same UUID, and retries wait 1 min, 5 min, 30 min, 1 h, then 6 h. E09 (already registered) is settled through `successRequestID` or `consultarFactura`, never by renumbering. E94/E95 stop until credentials or key change or someone refreshes. NCs and receipts wait until AGT decides their source document and earlier NCs. Anonymous customers use NIF `999999999`.
- Series come from AGT (`solicitarSerie`, `listarSeries`); PATAS never invents a series or number. Clinic AGT passwords and private keys are Fernet-encrypted with `FISCAL_KEY_ENCRYPTION_KEY` and never logged, audited, or returned.
- WhatsApp is disabled by default; validate webhook signatures, keep provider secrets out of errors/logs, and access the Graph API only through the replaceable service boundary.
- Service operations must preserve clinic ownership and avoid leaking secrets or personal data into logs.
- Clinical catalogue seeding must be repeatable, clinic-scoped, and safe for existing historical records.
- Overlap checks treat stored appointment instants as naive UTC (`stored_utc`) and only incoming API values as Luanda local time when they lack an offset (`utc_naive`).
- An issued FT becomes `paid` only by issuing an RG that settles its full gross total (source invoice in `creditAmount`, its NCs in `debitAmount`, both without tax). RC is read-only history: it is never created or issued, and a rejected RC is replaced by a normal RG; FR is paid at issue.
- `ensure_active_subject` blocks check-in, call, start, clinical writes and invoicing for appointments whose pet or owner is archived; `clinical_correction_reason` enforces terminal-state clinical rules (cancelled/no-show blocked, completed requires a vet/admin correction reason).
- `appointment_lifecycle.py` is the single transition authority for appointments and linked waiting-room entries; transitions must be atomic and role-aware.

## Work Guidance

Keep the AGT client behind the mock/agt switch and make external/mock state transitions explicit. Add focused tests for both success and failure/degraded paths.

## Verification

Run the relevant backend service/API tests and the full backend suite.

## Child DOX Index

No child DOX documents.
