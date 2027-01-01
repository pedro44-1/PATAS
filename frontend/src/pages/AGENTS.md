# Routed frontend pages

## Purpose

Own the routed clinic screens for login, dashboard, owners, pets, pet history, appointments, the waiting room, clinical encounters, treatments, invoices, users, and settings.

## Ownership

Pages own screen composition, user-flow state, and route-level loading/error/empty states. Shared components, contexts, and API modules retain their respective cross-screen responsibilities.

## Local Contracts

- Respect protected routes and role-aware actions; hidden UI is not a substitute for backend authorization.
- Use the API modules and locale keys instead of direct fetch logic or hardcoded visible strings.
- Preserve clinical workflow semantics: appointments, treatments/history, and billing must reflect the backend state machine.
- The treatment form may create a clinic-scoped appointment through the appointments API and must select that new appointment before saving the treatment.
- Voice dictation in clinical fields is optional, must leave text editable before saving, and must not persist raw audio in the frontend.
- Keep destructive actions explicit and auditable from the user’s perspective.
- Keep the waiting-room flow usable for both scheduled check-ins and walk-ins, and expose clinical editing only to veterinarians and administrators.
- Present structured physical-exam findings and medication lines without replacing the free-text clinical prescription.
- `PrescriptionPrint` (`/appointments/:id/prescription?format=a4-color|a4-bw|thermal`) lives outside `Layout`, is available to every authenticated role that can read the clinical record, prints only saved data, and hides its toolbar when printing. The clinical page opens it in a new tab through the "Imprimir receita" menu so unsaved edits are never lost.
- Settings lets administrators upload the clinic logo (resized client-side to at most 480 px) used by printed prescriptions.
- Receptionists may operate scheduling, arrival/call, owner/pet and invoice workflows but clinical content stays read-only; start/complete controls belong to vets/admins.
- Admin user creation uses a temporary password without re-displaying or retaining it after a successful request.
- Owner/pet removal is presented as archive; treatment/invoice physical deletion controls do not exist.
- Appointment creation presents quick animal registration as the first animal-selector option. Its owner selector presents quick owner registration first; both nested flows preserve their parent drafts and automatically select the created record.
- The appointments page filters the agenda with an inclusive start/end date interval and defaults both boundaries to the current Luanda clinic date.
- Invoice preparation collects optional owner NIF (missing means "Consumidor final"), optional appointment, document (FT/FR) and payment type, and repeatable product/service lines with IVA code and exemption reason when exempt. Displayed totals are the backend-computed draft totals. The pending collection summary counts only issued, non-cancelled, unpaid FT gross totals.
- Per-row invoice actions report failures through toasts (a reload must not wipe the message).
- Owners, pets and invoices page and search on the server through `ListPagination`. Issuing a draft goes through a confirmation dialog stating that the document becomes final; the list shows the document number and AGT state (pending/submitted/valid/invalid) with `agt_errors` and a manual AGT refresh.
- Issued FT invoices offer a receipt (RG); issued FT/FR offer credit note (NC) and cancellation with reason code; AGT-invalid documents offer "Corrigir" (new correction draft). Editing the clinical record or treatment of a completed appointment collects a correction reason before saving.
- Creation forms never preselect a pet, owner, vet or appointment (a vet user may default to themself); submit validates the required choice explicitly.
- The agenda shows owner and vet, supports rescheduling scheduled appointments through the edit dialog, and links to the clinical record. Cancel/no-show reasons use `PromptDialog`; per-row actions are disabled while pending.
- The waiting room refreshes every 20 seconds while visible. Appointments whose pet/owner is archived show an archived badge, cannot be checked in or started, and the clinical page becomes read-only.
- Invoice creation lets reception add a missing owner NIF inline. The pet invoices tab shows the document number, gross total and AGT state, filtered to the pet's appointments plus owner-level invoices.
- Users (admin only) confirm role changes and activation/deactivation; Settings actions report success/failure through toasts.
- Drafts are discarded; issued documents are never deleted and change only through cancellation, NC, RG or correction. Legacy RC receipts are read-only: list, filter and print them, never offer them for creation, series, cancellation or correction.
- Settings exposes the AGT fiscal configuration to administrators only: credentials (password write-only), VAT regime, EAC code, establishment number, taxpayer key import with its source and public-key copy (test-key generation only outside `agt` mode), and series sync/request.

## Work Guidance

For a page change, check its route wiring, API calls, translations, permission states, and responsive layout. Keep patient/owner data readable and avoid displaying sensitive data unnecessarily.

## Verification

Run `npm run build` from `frontend` and manually exercise the affected route when the dev stack is available.

## Child DOX Index

No child DOX documents.
