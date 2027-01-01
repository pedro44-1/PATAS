# Backend API routers

## Purpose

Own the `/api/v1` FastAPI routers for authentication, clinics, dashboard, owners, pets, appointments, treatments, invoices, fiscal settings/series, users, service types, the waiting room, exam catalog, clinical encounters, and external integration callbacks.

## Ownership

Routers translate HTTP requests into validated domain operations and responses. Domain persistence and cross-cutting side effects remain in their owning layers.

## Local Contracts

- Protect authenticated routes with the shared dependencies and explicit permission checks.
- Scope every lookup by the current clinic; cross-clinic resources must behave as absent.
- Add audit events to mutations, including meaningful failure/security events where the existing audit contract requires them.
- List endpoints use `Skip`/`Limit` from `core/pagination.py` (`limit` 1..200) and return `X-Total-Count`; preserve their query filters.
- Appointment listing accepts either the legacy single `date` or the inclusive `date_from`/`date_to` pair in Luanda calendar time; reject incomplete, reversed, or mixed filters.
- Validate appointment lifecycle transitions, overlap rules, cancellation reasons, and invoice cancellation reasons at the API boundary.
- Only drafts are editable (`PATCH`, where `items` replaces FT/FR lines and recomputes totals) or discardable (status `cancelled` with reason). Issued documents change only through `/cancel` (reason code I/N, AGT `documentStatus` A; refused while non-cancelled receipts/NC reference an FT), `/credit-note`, `/receipt`, or `/correct` (new draft, only when `agt_status=invalid`).
- An appointment has at most one treatment (`409` on a second create) and at most one non-cancelled invoice (`409`, backed by a partial unique index); cancelled/no-show appointments cannot be invoiced.
- Drafts become FT `sent` or FR `paid` only through `POST /invoices/{id}/issue`, which returns `409` with an explanatory detail when fiscal settings, the clinic key, issuer NIF or an open series for the document type and Luanda year are missing, and `422` for invalid tax configuration or a document AGT would reject. NC and RG are issued immediately by their endpoints.
- AGT submission is asynchronous: issue returns `agt_status=pending`; `/agt-status` reads and `/agt-refresh` submits or polls on demand.
- `fiscal.py` mutations require `fiscal:manage` (admin); `GET /fiscal/settings` and `GET /fiscal/vat-exemptions` need `invoice:read`. Responses expose only `has_agt_password`/`has_private_key`, never secrets, and 422 answers of this router never echo the input. `/keys/import` stores the taxpayer key issued by AGT; `/keys/generate` is mock-only (409 in `agt` mode). Audit fiscal and invoice mutations with identifiers and state only; never log keys, passwords, signatures, or personal data.
- Audit details for owner, pet and treatment updates list changed field names, never personal or clinical values.
- Owners, pets, appointments and invoices use their `resource:read`/`resource:write` permissions; clinic settings (including the logo) require `user:write`.
- Admins activate/deactivate users through `PATCH /users/{id}/status`; self-deactivation is rejected.
- Public registration creates a clinic/admin; team creation is admin-only and produces a forced temporary-password flow.
- Owners and pets are archived rather than deleted; treatments and invoices reject physical deletion.
- Keep waiting-room transitions synchronized with the linked appointment and require cancellation reasons.
- Keep service types and physical-exam catalogues clinic-scoped; archive configurable values instead of deleting historical references.
- Keep the aggregated clinical-record endpoint permissioned separately for read and write operations.
- Keep WhatsApp callbacks public only for provider verification and require the configured verification token or valid `X-Hub-Signature-256` on every request.
- Keep route paths and response shapes synchronized with `docs/api.md` and the shared types where applicable.

## Work Guidance

Prefer extending an existing router for the same resource. Add tests for authorization, tenant isolation, validation failures, and the successful path.

## Verification

Run the relevant `backend/tests/test_*.py` file, then `PYTHONPATH=. pytest tests/ -q` from `backend`.

## Child DOX Index

No child DOX documents. Current router files include `auth.py`, `clinics.py`, `dashboard.py`, `owners.py`, `pets.py`, `appointments.py`, `treatments.py`, `clinical.py`, `invoices.py`, `fiscal.py`, `users.py`, `service_types.py`, `waiting_room.py`, `exam_catalog.py`, `encounters.py`, and `whatsapp.py`.
