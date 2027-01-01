import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { AlertTriangle, Ban, FilePen, FileText, Pencil, Plus, Printer, Receipt, RefreshCw, Search, Send, Trash2, Undo2, X } from "lucide-react";
import type { AgtStatus, InvoiceDocumentType, InvoiceLineCreate, VatRegime, VatTaxCode } from "@patas/shared-types";

import { appointmentsApi, Appointment } from "@/api/appointments";
import { apiErrorMessage } from "@/api/errors";
import { fiscalApi, VatExemption } from "@/api/fiscal";
import { Invoice, invoicesApi, PaymentMethod } from "@/api/invoices";
import { Owner, ownersApi } from "@/api/owners";
import { OPTIONS_LIMIT, PAGE_SIZE, totalCount } from "@/api/pagination";
import { ListPagination } from "@/components/ListPagination";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { FormDialog } from "@/components/ui/form-dialog";
import { FormError } from "@/components/ui/form-error";
import { FormSelect } from "@/components/ui/form-select";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { PromptDialog } from "@/components/ui/prompt-dialog";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useToast } from "@/contexts/ToastContext";
import { CancelInvoiceDialog, CreditNoteDialog, PAYMENT_METHODS, ReceiptDialog } from "@/features/invoices/InvoiceDialogs";
import { parseApiDate } from "@/lib/date";
import { formatKz } from "@/lib/format";
import { previewLine, previewTotals, regimeExemptionCode, VAT_RATES, VAT_TAX_CODES } from "@/lib/invoice-tax";
import { useDebouncedValue } from "@/lib/use-debounced-value";
import { useRemoteOptions } from "@/lib/use-remote-options";

type DraftLine = {
  description: string;
  code?: string;
  kind: "SERVICE" | "PRODUCT";
  unit: string;
  quantity: number;
  unit_price: number;
  tax_code: VatTaxCode;
  tax_exemption_code: string | null;
};
type InvoiceForm = { owner_id: number; appointment_id: number | null; document_type: "FT" | "FR"; payment_method: PaymentMethod; items: DraftLine[] };

const DOCUMENT_TYPES: InvoiceDocumentType[] = ["FT", "FR", "NC", "RG", "RC"];
const AGT_STATUSES: AgtStatus[] = ["pending", "submitted", "valid", "invalid"];
const REGIME_ONLY_EXEMPTIONS = new Set(["M00", "M04"]);

const AGT_BADGE_CLASSES: Record<AgtStatus, string> = {
  draft: "bg-muted text-muted-foreground",
  pending: "bg-amber-100 text-amber-800",
  submitted: "bg-sky-100 text-sky-800",
  valid: "bg-emerald-100 text-emerald-800",
  invalid: "bg-destructive/10 text-destructive",
};

const emptyLine = (): DraftLine => ({ description: "", kind: "SERVICE", unit: "UN", quantity: 1, unit_price: 0, tax_code: "NOR", tax_exemption_code: null });
const emptyForm = (): InvoiceForm => ({ owner_id: 0, appointment_id: null, document_type: "FT", payment_method: "tpa", items: [emptyLine()] });

const isIssued = (invoice: Invoice) => invoice.document_number !== null && invoice.status !== "draft";
const isCancelled = (invoice: Invoice) => invoice.status === "cancelled" || invoice.document_status === "A";

function lineRate(line: DraftLine, regime: VatRegime) {
  return regimeExemptionCode(regime) ? 0 : VAT_RATES[line.tax_code];
}

function toDraftLine(item: Invoice["items"][number]): DraftLine {
  const code = (VAT_TAX_CODES as string[]).includes(item.tax_code) ? item.tax_code as VatTaxCode : "NOR";
  return {
    description: item.description,
    code: item.code ?? undefined,
    kind: item.kind,
    unit: item.unit,
    quantity: Number(item.quantity),
    unit_price: Number(item.unit_price),
    tax_code: code,
    tax_exemption_code: code === "ISE" ? item.tax_exemption_code : null,
  };
}

function toPayloadLine(line: DraftLine, regime: VatRegime): InvoiceLineCreate {
  const payload: InvoiceLineCreate = { description: line.description, kind: line.kind, unit: line.unit, quantity: line.quantity, unit_price: line.unit_price };
  if (line.code) payload.code = line.code;
  if (!regimeExemptionCode(regime)) {
    payload.tax_code = line.tax_code;
    if (line.tax_code === "ISE" && line.tax_exemption_code) payload.tax_exemption_code = line.tax_exemption_code;
  }
  return payload;
}

export default function Invoices() {
  const { t } = useTranslation();
  const toast = useToast();
  const [invoices, setInvoices] = useState<Invoice[]>([]);
  const [owners, setOwners] = useState<Owner[]>([]);
  const [appointments, setAppointments] = useState<Appointment[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [filterStatus, setFilterStatus] = useState("");
  const [filterDocumentType, setFilterDocumentType] = useState("");
  const [filterAgtStatus, setFilterAgtStatus] = useState("");
  const [search, setSearch] = useState("");
  const debouncedSearch = useDebouncedValue(search.trim());
  const [page, setPage] = useState(0);
  const [total, setTotal] = useState(0);
  const [pendingInvoices, setPendingInvoices] = useState<Invoice[]>([]);
  const [pendingCount, setPendingCount] = useState(0);
  const [regime, setRegime] = useState<VatRegime>("GERAL");
  const [exemptions, setExemptions] = useState<VatExemption[]>([]);

  const [showForm, setShowForm] = useState(false);
  const [editing, setEditing] = useState<Invoice | null>(null);
  const [form, setForm] = useState<InvoiceForm>(emptyForm());
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState("");
  const [nifDraft, setNifDraft] = useState("");
  const [savingNif, setSavingNif] = useState(false);

  const [busyId, setBusyId] = useState<number | null>(null);
  const [issueTarget, setIssueTarget] = useState<Invoice | null>(null);
  const [discardTarget, setDiscardTarget] = useState<Invoice | null>(null);
  const [receiptTarget, setReceiptTarget] = useState<Invoice | null>(null);
  const [creditTarget, setCreditTarget] = useState<Invoice | null>(null);
  const [cancelTarget, setCancelTarget] = useState<Invoice | null>(null);

  const ownerSearch = useRemoteOptions((query) => ownersApi.list({ q: query, limit: 50 }).then((response) => response.data));

  function load() {
    setLoading(true);
    setError("");
    Promise.all([
      invoicesApi.list({
        status: filterStatus || undefined,
        document_type: (filterDocumentType || undefined) as InvoiceDocumentType | undefined,
        agt_status: (filterAgtStatus || undefined) as AgtStatus | undefined,
        q: debouncedSearch || undefined,
        skip: page * PAGE_SIZE,
        limit: PAGE_SIZE,
      }),
      invoicesApi.list({ status: "sent", document_type: "FT", limit: OPTIONS_LIMIT }),
    ]).then(([invoiceResponse, pendingResponse]) => {
      setInvoices(invoiceResponse.data);
      setTotal(totalCount(invoiceResponse));
      setPendingInvoices(pendingResponse.data);
      setPendingCount(totalCount(pendingResponse));
    }).catch((requestError: unknown) => setError(apiErrorMessage(requestError, t, "invoices.error")))
      .finally(() => setLoading(false));
  }

  useEffect(() => { load(); }, [filterStatus, filterDocumentType, filterAgtStatus, debouncedSearch, page]);

  useEffect(() => {
    ownersApi.list({ limit: OPTIONS_LIMIT })
      .then((response) => setOwners(response.data))
      .catch((requestError: unknown) => setError(apiErrorMessage(requestError, t, "invoices.error")));
    Promise.all([fiscalApi.getSettings(), fiscalApi.vatExemptions()])
      .then(([settings, exemptionList]) => {
        setRegime(settings.data.vat_regime);
        setExemptions(exemptionList.data);
      })
      .catch(() => setError(t("invoices.fiscalLoadError")));
  }, []);

  useEffect(() => {
    if (!showForm || !form.owner_id) {
      setAppointments([]);
      return;
    }
    appointmentsApi.list({ ownerId: form.owner_id, order: "desc", limit: 50 })
      .then((response) => setAppointments(response.data))
      .catch((requestError: unknown) => setFormError(apiErrorMessage(requestError, t, "invoices.error")));
  }, [showForm, form.owner_id]);

  const ownerOptions = ownerSearch.withFound(owners);
  const owner = ownerOptions.find((item) => item.id === form.owner_id);
  const ownerAppointments = appointments.filter((item) => item.status !== "cancelled" && item.status !== "no-show");
  const regimeCode = regimeExemptionCode(regime);
  const exemptionMention = (code: string | null | undefined) => exemptions.find((item) => item.code === code)?.mention ?? "";
  const exemptionOptions = exemptions
    .filter((item) => !REGIME_ONLY_EXEMPTIONS.has(item.code))
    .map((item) => ({ value: item.code, label: `${item.code} — ${item.mention}` }));
  const linePreviews = useMemo(
    () => form.items.map((item) => previewLine(item.quantity, item.unit_price, lineRate(item, regime))),
    [form.items, regime],
  );
  const formTotals = previewTotals(linePreviews);
  const pendingTotal = pendingInvoices.reduce((sum, item) => sum + Math.round(Number(item.amount) * 100), 0) / 100;

  function openCreate() {
    setEditing(null);
    setForm(emptyForm());
    setFormError("");
    setNifDraft("");
    setShowForm(true);
  }

  function openEdit(invoice: Invoice) {
    setEditing(invoice);
    setForm({
      owner_id: invoice.owner_id,
      appointment_id: invoice.appointment_id,
      document_type: invoice.document_type === "FR" ? "FR" : "FT",
      payment_method: invoice.payment_method ?? "tpa",
      items: invoice.items.length ? invoice.items.map(toDraftLine) : [emptyLine()],
    });
    setFormError("");
    setNifDraft("");
    setShowForm(true);
  }

  function updateLine(index: number, patch: Partial<DraftLine>) {
    setForm((current) => ({ ...current, items: current.items.map((item, itemIndex) => itemIndex === index ? { ...item, ...patch } : item) }));
  }

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (!form.owner_id) {
      setFormError(t("invoices.form.ownerRequired"));
      return;
    }
    if (!regimeCode && form.items.some((item) => item.tax_code === "ISE" && !item.tax_exemption_code)) {
      setFormError(t("invoices.form.exemptionRequired"));
      return;
    }
    const items = form.items.map((item) => toPayloadLine(item, regime));
    const paymentMethod = form.document_type === "FR" ? form.payment_method : undefined;
    setSaving(true);
    setFormError("");
    try {
      if (editing) {
        await invoicesApi.update(editing.id, { items, payment_method: paymentMethod });
        toast.success(t("invoices.draftUpdated"));
      } else {
        await invoicesApi.create({
          owner_id: form.owner_id,
          appointment_id: form.appointment_id ?? undefined,
          document_type: form.document_type,
          payment_method: paymentMethod,
          items,
        });
        toast.success(t("invoices.draftSaved"));
      }
      setShowForm(false);
      load();
    } catch (requestError: unknown) {
      setFormError(apiErrorMessage(requestError, t, "invoices.error"));
    } finally {
      setSaving(false);
    }
  }

  async function saveOwnerNif() {
    if (!owner || !nifDraft.trim()) return;
    setSavingNif(true);
    setFormError("");
    try {
      const response = await ownersApi.update(owner.id, { nif: nifDraft.trim() });
      setOwners((current) => current.some((item) => item.id === owner.id)
        ? current.map((item) => item.id === owner.id ? response.data : item)
        : [response.data, ...current]);
      setNifDraft("");
      toast.success(t("invoices.form.nifSaved"));
    } catch (requestError: unknown) {
      setFormError(apiErrorMessage(requestError, t, "owners.error"));
    } finally {
      setSavingNif(false);
    }
  }

  async function runRowAction<T>(id: number, action: () => Promise<T>, onSuccess?: (result: T) => void) {
    setBusyId(id);
    try {
      const result = await action();
      onSuccess?.(result);
      return true;
    } catch (requestError: unknown) {
      toast.error(apiErrorMessage(requestError, t, "invoices.error"));
      return false;
    } finally {
      setBusyId(null);
      load();
    }
  }

  async function confirmIssue() {
    if (!issueTarget) return;
    const target = issueTarget;
    await runRowAction(target.id, () => invoicesApi.issue(target.id), (response) => toast.success(t("invoices.toast.issued", { number: response.data.document_number ?? "" })));
    setIssueTarget(null);
  }

  async function confirmDiscard(reason: string) {
    if (!discardTarget) return;
    const target = discardTarget;
    await runRowAction(target.id, () => invoicesApi.update(target.id, { status: "cancelled", reason }), () => toast.success(t("invoices.toast.discarded")));
    setDiscardTarget(null);
  }

  async function confirmReceipt(paymentMethod: PaymentMethod) {
    if (!receiptTarget) return;
    const target = receiptTarget;
    await runRowAction(target.id, () => invoicesApi.receipt(target.id, { payment_method: paymentMethod }), (response) => toast.success(t("invoices.toast.receiptIssued", { number: response.data.document_number ?? "" })));
    setReceiptTarget(null);
  }

  async function confirmCreditNote(lines: { source_line_id: number; quantity: number }[], reason: string) {
    if (!creditTarget) return;
    const target = creditTarget;
    await runRowAction(target.id, () => invoicesApi.creditNote(target.id, { reason, lines }), (response) => toast.success(t("invoices.toast.creditNoteIssued", { number: response.data.document_number ?? "" })));
    setCreditTarget(null);
  }

  async function confirmCancel(reasonCode: "I" | "N", reason: string) {
    if (!cancelTarget) return;
    const target = cancelTarget;
    await runRowAction(target.id, () => invoicesApi.cancel(target.id, { reason_code: reasonCode, reason }), () => toast.success(t("invoices.toast.cancelled")));
    setCancelTarget(null);
  }

  function correct(invoice: Invoice) {
    return runRowAction(invoice.id, () => invoicesApi.correct(invoice.id), () => toast.success(t("invoices.toast.corrected")));
  }

  function refreshAgt(invoice: Invoice) {
    return runRowAction(invoice.id, () => invoicesApi.agtRefresh(invoice.id), (response) => toast.success(t("invoices.toast.agtRefreshed", { status: t(`invoices.agtStatus.${response.data.agt_status}`) })));
  }

  function openPrint(invoice: Invoice) {
    window.open(`/invoices/${invoice.id}/print`, "_blank", "noopener");
  }

  function statusLabel(invoice: Invoice) {
    if (invoice.status === "cancelled" && !invoice.document_number) return t("invoices.status.discarded");
    if (invoice.status === "sent" && invoice.document_type === "NC") return t("invoices.status.issued");
    return t(`invoices.status.${invoice.status}`);
  }

  function rowActions(invoice: Invoice) {
    const busy = busyId === invoice.id;
    const actions: { key: string; label: string; icon: typeof Send; onClick: () => void; variant?: "outline" | "ghost" | "destructive" }[] = [];
    if (invoice.status === "draft") {
      actions.push({ key: "edit", label: t("invoices.actions.edit"), icon: Pencil, onClick: () => openEdit(invoice) });
      actions.push({ key: "issue", label: t("invoices.actions.issue"), icon: Send, onClick: () => setIssueTarget(invoice) });
      actions.push({ key: "discard", label: t("invoices.actions.discard"), icon: X, onClick: () => setDiscardTarget(invoice), variant: "ghost" });
    } else if (isIssued(invoice)) {
      const legacyReceipt = invoice.document_type === "RC";
      const active = !isCancelled(invoice) && !legacyReceipt;
      if (active && invoice.document_type === "FT" && invoice.status === "sent") {
        actions.push({ key: "receipt", label: t("invoices.actions.receipt"), icon: Receipt, onClick: () => setReceiptTarget(invoice) });
      }
      if (active && (invoice.document_type === "FT" || invoice.document_type === "FR")) {
        actions.push({ key: "creditNote", label: t("invoices.actions.creditNote"), icon: Undo2, onClick: () => setCreditTarget(invoice) });
      }
      if (active && !(invoice.document_type === "FT" && invoice.status === "paid")) {
        actions.push({ key: "cancel", label: t("invoices.actions.cancel"), icon: Ban, onClick: () => setCancelTarget(invoice), variant: "ghost" });
      }
      if (invoice.agt_status === "invalid" && !legacyReceipt) {
        actions.push({ key: "correct", label: t("invoices.actions.correct"), icon: FilePen, onClick: () => { void correct(invoice); } });
      }
      actions.push({ key: "print", label: t("invoices.actions.print"), icon: Printer, onClick: () => openPrint(invoice) });
      actions.push({ key: "refresh", label: t("invoices.actions.refreshAgt"), icon: RefreshCw, onClick: () => { void refreshAgt(invoice); }, variant: "ghost" });
    }
    return actions.map(({ key, label, icon: Icon, onClick, variant = "outline" }) => (
      <Button key={key} size="sm" variant={variant} disabled={busy} onClick={onClick}><Icon className="mr-1 size-3.5" />{label}</Button>
    ));
  }

  const statusFilterOptions = ["", "draft", "sent", "paid", "cancelled"].map((value) => ({ value, label: t(`invoices.filter.${value || "all"}`) }));
  const documentTypeFilterOptions = [{ value: "", label: t("invoices.filter.allDocumentTypes") }, ...DOCUMENT_TYPES.map((value) => ({ value, label: t(value === "RC" ? "invoices.filter.legacyReceipt" : `invoices.documentTypeShort.${value}`) }))];
  const agtFilterOptions = [{ value: "", label: t("invoices.filter.allAgtStatuses") }, ...AGT_STATUSES.map((value) => ({ value, label: t(`invoices.agtStatus.${value}`) }))];

  return <div className="space-y-6 animate-fade-in">
    <div className="flex flex-wrap items-center justify-between gap-4">
      <div><h2 className="text-2xl font-extrabold text-dark-900">{t("invoices.title")}</h2><p className="mt-0.5 text-sm text-dark-400">{t("invoices.count", { count: total })}</p></div>
      <Button onClick={openCreate}><Plus className="mr-2 size-4" />{t("invoices.new")}</Button>
    </div>

    {pendingTotal > 0 && <div className="flex items-center justify-between rounded-2xl border border-amber-200 bg-amber-50 p-4"><div><p className="text-sm font-semibold text-amber-800">{t("invoices.pendingAlert.label")}</p><p className="text-xs text-amber-600">{t("invoices.pendingAlert.hint", { amount: formatKz(pendingTotal), count: pendingCount })}</p></div><span className="text-lg font-extrabold tabular-nums text-amber-800">{formatKz(pendingTotal)}</span></div>}
    <div className="flex flex-wrap items-center gap-3">
      <div className="relative min-w-60 flex-1"><Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-dark-400" /><Input aria-label={t("invoices.search")} placeholder={t("invoices.search")} value={search} onChange={(event) => { setSearch(event.target.value); setPage(0); }} className="h-11 rounded-xl bg-white pl-10" /></div>
      <FormSelect ariaLabel={t("invoices.table.status")} value={filterStatus} onValueChange={(value) => { setFilterStatus(value); setPage(0); }} options={statusFilterOptions} className="min-w-36" />
      <FormSelect ariaLabel={t("invoices.filter.documentType")} value={filterDocumentType} onValueChange={(value) => { setFilterDocumentType(value); setPage(0); }} options={documentTypeFilterOptions} className="min-w-40" />
      <FormSelect ariaLabel={t("invoices.filter.agtStatus")} value={filterAgtStatus} onValueChange={(value) => { setFilterAgtStatus(value); setPage(0); }} options={agtFilterOptions} className="min-w-40" />
    </div>
    {error && <div role="alert" className="rounded-xl border border-destructive/20 bg-destructive/10 px-4 py-3 text-sm text-destructive">{error}</div>}

    <Card><CardContent className="p-0">{loading ? <div className="flex justify-center py-16"><div className="size-6 animate-spin rounded-full border-2 border-brand-600/30 border-t-brand-600" /></div> : invoices.length === 0 ? <div className="flex flex-col items-center py-16 text-dark-400"><FileText className="mb-3 size-10 opacity-30" /><p className="text-sm font-medium">{t("invoices.noResults")}</p></div> : <Table>
      <TableHeader><TableRow><TableHead className="pl-5">{t("invoices.table.number")}</TableHead><TableHead>{t("invoices.table.owner")}</TableHead><TableHead>{t("invoices.table.value")}</TableHead><TableHead>{t("invoices.table.status")}</TableHead><TableHead>{t("invoices.table.description")}</TableHead><TableHead className="pr-5 text-right">{t("invoices.table.actions")}</TableHead></TableRow></TableHeader>
      <TableBody>{invoices.map((invoice) => <TableRow key={invoice.id} data-testid={`invoice-row-${invoice.id}`}>
        <TableCell className="pl-5">
          <span className="block font-bold text-dark-700">{invoice.document_number ?? `#${invoice.id}`}</span>
          <span className="block text-[11px] text-dark-400">{parseApiDate(invoice.issued_at ?? invoice.created_at).toLocaleDateString("pt-AO", { timeZone: "Africa/Luanda" })}</span>
          {invoice.rejected_document_no && <span className="block text-[11px] text-dark-400">{t("invoices.correctionOf", { number: invoice.rejected_document_no })}</span>}
        </TableCell>
        <TableCell className="font-medium">{invoice.customer_name ?? owners.find((item) => item.id === invoice.owner_id)?.name ?? "-"}</TableCell>
        <TableCell className="font-bold tabular-nums">{formatKz(invoice.amount)}</TableCell>
        <TableCell>
          <div className="flex flex-wrap items-center gap-1.5">
            <Badge variant="outline">{t(`invoices.documentTypeShort.${invoice.document_type}`)}</Badge>
            <Badge variant={isCancelled(invoice) && invoice.document_number ? "destructive" : "secondary"}>{statusLabel(invoice)}</Badge>
            {invoice.agt_status !== "draft" && <Badge className={AGT_BADGE_CLASSES[invoice.agt_status]}>{invoice.agt_status === "invalid" && <AlertTriangle />}{t(`invoices.agtStatus.${invoice.agt_status}`)}</Badge>}
          </div>
          {invoice.agt_errors && invoice.agt_errors.length > 0 && <div className={`mt-1 max-w-72 text-[11px] ${invoice.agt_status === "invalid" ? "text-destructive" : "text-amber-700"}`}><p className="font-semibold">{t(invoice.agt_status === "invalid" ? "invoices.agtErrors" : "invoices.agtNotice")}</p><ul className="list-disc pl-4">{invoice.agt_errors.map((agtError, index) => <li key={`${agtError.idError}-${index}`}>{[agtError.idError, agtError.descriptionError].filter(Boolean).join(": ")}</li>)}</ul></div>}
        </TableCell>
        <TableCell className="max-w-52 truncate">{invoice.items?.[0]?.description ?? invoice.description ?? "-"}</TableCell>
        <TableCell className="pr-5"><div className="flex flex-wrap justify-end gap-2">{rowActions(invoice)}</div></TableCell>
      </TableRow>)}</TableBody>
    </Table>}<ListPagination page={page} total={total} onPageChange={setPage} /></CardContent></Card>

    <ConfirmDialog
      open={issueTarget !== null}
      onOpenChange={(open) => { if (!open) setIssueTarget(null); }}
      title={t("invoices.issueDialog.title", { type: issueTarget ? t(`invoices.documentTypeShort.${issueTarget.document_type}`) : "" })}
      description={t("invoices.issueDialog.description")}
      confirmLabel={t("invoices.issueDialog.confirm")}
      cancelLabel={t("common.cancel")}
      pending={issueTarget !== null && busyId === issueTarget.id}
      onConfirm={confirmIssue}
    >
      {issueTarget && <dl className="grid grid-cols-2 gap-2 rounded-xl bg-muted/50 p-3 text-sm">
        <dt className="text-muted-foreground">{t("invoices.issueDialog.customer")}</dt><dd className="text-right font-medium">{issueTarget.customer_nif ? `${issueTarget.customer_name ?? "-"} · ${issueTarget.customer_nif}` : t("invoices.issueDialog.consumerFinal")}</dd>
        <dt className="text-muted-foreground">{t("invoices.summary.subtotal")}</dt><dd className="text-right tabular-nums">{formatKz(issueTarget.subtotal)}</dd>
        <dt className="text-muted-foreground">{t("invoices.summary.tax")}</dt><dd className="text-right tabular-nums">{formatKz(issueTarget.tax_total)}</dd>
        <dt className="text-muted-foreground">{t("invoices.summary.total")}</dt><dd className="text-right font-bold tabular-nums">{formatKz(issueTarget.amount)}</dd>
      </dl>}
    </ConfirmDialog>

    <FormDialog open={showForm} onOpenChange={setShowForm} size="2xl" title={editing ? t("invoices.editTitle") : t("invoices.new")} description={t("invoices.createHint")}>
      <form onSubmit={handleSubmit} className="space-y-6 p-6">
        <FormError message={formError} />
        <div className="grid gap-4 md:grid-cols-4">
          <div className="space-y-1.5 md:col-span-2"><Label htmlFor="invoice-owner">{t("invoices.form.owner")} *</Label><FormSelect id="invoice-owner" ariaLabel={t("invoices.form.owner")} value={form.owner_id || null} disabled={editing !== null} onValueChange={(value) => { setNifDraft(""); setForm((current) => ({ ...current, owner_id: Number(value), appointment_id: null })); }} onSearchChange={ownerSearch.onSearchChange} options={ownerOptions.map((item) => ({ value: item.id, label: item.nif ? `${item.name} · ${item.nif}` : item.name }))} placeholder={t("invoices.form.selectOwner")} required /></div>
          <div className="space-y-1.5"><Label htmlFor="invoice-appointment">{t("invoices.form.appointment")}</Label><FormSelect id="invoice-appointment" ariaLabel={t("invoices.form.appointment")} value={form.appointment_id} disabled={editing !== null} onValueChange={(value) => setForm((current) => ({ ...current, appointment_id: value ? Number(value) : null }))} options={[{ value: "", label: t("invoices.form.noAppointment") }, ...ownerAppointments.map((item) => ({ value: item.id, label: [parseApiDate(item.scheduled_at).toLocaleDateString("pt-AO", { timeZone: "Africa/Luanda" }), item.pet_name, item.reason].filter(Boolean).join(" · ") }))]} /></div>
          <div className="space-y-1.5"><Label htmlFor="invoice-document-type">{t("invoices.form.documentType")}</Label><FormSelect id="invoice-document-type" ariaLabel={t("invoices.form.documentType")} value={form.document_type} disabled={editing !== null} onValueChange={(value) => setForm((current) => ({ ...current, document_type: value as "FT" | "FR" }))} options={[{ value: "FT", label: t("invoices.documentType.FT") }, { value: "FR", label: t("invoices.documentType.FR") }]} /></div>
          {form.document_type === "FR" && <div className="space-y-1.5"><Label htmlFor="invoice-payment-method">{t("invoices.form.paymentMethod")}</Label><FormSelect id="invoice-payment-method" ariaLabel={t("invoices.form.paymentMethod")} value={form.payment_method} onValueChange={(value) => setForm((current) => ({ ...current, payment_method: value as PaymentMethod }))} options={PAYMENT_METHODS.map((value) => ({ value, label: t(`invoices.paymentMethod.${value}`) }))} /></div>}
        </div>
        {owner && !owner.nif && !editing && <div className="space-y-2 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900"><p>{t("invoices.form.consumerFinalHint")}</p><div className="flex flex-wrap items-end gap-2"><div className="min-w-48 flex-1 space-y-1"><Label htmlFor="invoice-owner-nif" className="text-xs">{t("owners.form.nif")}</Label><Input id="invoice-owner-nif" value={nifDraft} maxLength={30} onChange={(event) => setNifDraft(event.target.value)} className="bg-white" /></div><Button type="button" variant="outline" disabled={savingNif || !nifDraft.trim()} onClick={saveOwnerNif}>{savingNif ? t("common.saving") : t("invoices.form.saveNif")}</Button></div></div>}
        <div className="space-y-3">
          <div className="flex items-center justify-between"><div><h3 className="font-bold text-dark-900">{t("invoices.form.items")}</h3><p className="text-xs text-dark-400">{t("invoices.form.itemsHint")}</p></div><Button type="button" size="sm" variant="outline" onClick={() => setForm((current) => ({ ...current, items: [...current.items, emptyLine()] }))}><Plus className="mr-1 size-3.5" />{t("invoices.form.addItem")}</Button></div>
          {regimeCode && <p className="rounded-xl border border-border/70 bg-muted/40 px-4 py-2 text-xs text-muted-foreground" data-testid="invoice-regime-note">{t("invoices.form.regimeNote", { regime: t(`invoices.regime.${regime}`), code: regimeCode, mention: exemptionMention(regimeCode) })}</p>}
          {form.items.map((item, index) => <div key={index} className="grid gap-3 rounded-xl border border-dark-100 bg-dark-50/50 p-4 md:grid-cols-2 lg:grid-cols-[110px_minmax(0,2fr)_80px_120px_150px_40px]">
            <div className="space-y-1"><Label htmlFor={`invoice-line-${index}-kind`}>{t("invoices.form.kind")}</Label><FormSelect id={`invoice-line-${index}-kind`} ariaLabel={t("invoices.form.kind")} value={item.kind} onValueChange={(value) => updateLine(index, { kind: value as "SERVICE" | "PRODUCT" })} options={[{ value: "SERVICE", label: t("invoices.lineKind.SERVICE") }, { value: "PRODUCT", label: t("invoices.lineKind.PRODUCT") }]} /></div>
            <div className="space-y-1"><Label htmlFor={`invoice-line-${index}-description`}>{t("invoices.form.description")}</Label><Input id={`invoice-line-${index}-description`} value={item.description} onChange={(event) => updateLine(index, { description: event.target.value })} required /></div>
            <div className="space-y-1"><Label htmlFor={`invoice-line-${index}-quantity`}>{t("invoices.form.quantity")}</Label><Input id={`invoice-line-${index}-quantity`} type="number" min="0.001" step="0.001" value={item.quantity} onChange={(event) => updateLine(index, { quantity: Number(event.target.value) })} required /></div>
            <div className="space-y-1"><Label htmlFor={`invoice-line-${index}-unit-price`}>{t("invoices.form.unitPrice")}</Label><Input id={`invoice-line-${index}-unit-price`} type="number" min="0" step="0.01" value={item.unit_price || ""} onChange={(event) => updateLine(index, { unit_price: Number(event.target.value) })} required /></div>
            {regimeCode ? <div className="space-y-1"><span className="text-sm font-medium">{t("invoices.form.tax")}</span><p className="pt-1.5 text-sm text-muted-foreground">{regimeCode}</p></div> : <div className="space-y-1"><Label htmlFor={`invoice-line-${index}-tax`}>{t("invoices.form.tax")}</Label><FormSelect id={`invoice-line-${index}-tax`} ariaLabel={t("invoices.form.tax")} value={item.tax_code} onValueChange={(value) => updateLine(index, { tax_code: value as VatTaxCode, tax_exemption_code: value === "ISE" ? item.tax_exemption_code : null })} options={VAT_TAX_CODES.map((code) => ({ value: code, label: t(`invoices.taxCode.${code}`) }))} /></div>}
            <Button type="button" size="icon-sm" variant="ghost" className="mt-6" aria-label={t("invoices.form.removeItem")} disabled={form.items.length === 1} onClick={() => setForm((current) => ({ ...current, items: current.items.filter((_, itemIndex) => itemIndex !== index) }))}><Trash2 className="size-4" /></Button>
            {!regimeCode && item.tax_code === "ISE" && <div className="space-y-1 md:col-span-2 lg:col-span-4"><Label htmlFor={`invoice-line-${index}-exemption`}>{t("invoices.form.exemption")}</Label><FormSelect id={`invoice-line-${index}-exemption`} ariaLabel={t("invoices.form.exemption")} value={item.tax_exemption_code} searchable onValueChange={(value) => updateLine(index, { tax_exemption_code: value || null })} options={exemptionOptions} placeholder={t("invoices.form.selectExemption")} required /></div>}
            <p className="text-right text-xs text-dark-500 tabular-nums md:col-span-2 lg:col-span-6" data-testid={`invoice-line-${index}-preview`}>{t("invoices.summary.subtotal")} {formatKz(linePreviews[index].subtotal)} · {t("invoices.summary.tax")} {formatKz(linePreviews[index].tax)} · <strong>{t("invoices.form.lineTotal")} {formatKz(linePreviews[index].total)}</strong></p>
          </div>)}
        </div>
        <div className="ml-auto w-full max-w-sm space-y-2 rounded-xl bg-dark-50 p-4 text-sm tabular-nums" data-testid="invoice-totals">
          <div className="flex justify-between"><span>{t("invoices.summary.subtotal")}</span><span>{formatKz(formTotals.subtotal)}</span></div>
          <div className="flex justify-between"><span>{t("invoices.summary.tax")}</span><span>{formatKz(formTotals.tax)}</span></div>
          <div className="flex justify-between text-lg"><span>{t("invoices.summary.total")}</span><strong>{formatKz(formTotals.total)}</strong></div>
          <p className="text-xs text-dark-500">{t("invoices.summary.previewHint")}</p>
        </div>
        <div className="flex justify-end gap-3 border-t border-dark-100 pt-4"><Button type="button" variant="outline" onClick={() => setShowForm(false)}>{t("common.cancel")}</Button><Button type="submit" disabled={saving}>{saving ? t("invoices.savingDraft") : editing ? t("invoices.saveChanges") : t("invoices.saveDraft")}</Button></div>
      </form>
    </FormDialog>

    <PromptDialog
      open={discardTarget !== null}
      onOpenChange={(open) => { if (!open) setDiscardTarget(null); }}
      title={t("invoices.discardDialog.title")}
      label={t("invoices.discardDialog.reason")}
      confirmLabel={t("invoices.actions.discard")}
      cancelLabel={t("common.back")}
      destructive
      pending={discardTarget !== null && busyId === discardTarget.id}
      onConfirm={confirmDiscard}
    />
    <ReceiptDialog invoice={receiptTarget} onOpenChange={(open) => { if (!open) setReceiptTarget(null); }} pending={receiptTarget !== null && busyId === receiptTarget.id} onConfirm={confirmReceipt} />
    <CreditNoteDialog invoice={creditTarget} onOpenChange={(open) => { if (!open) setCreditTarget(null); }} pending={creditTarget !== null && busyId === creditTarget.id} onConfirm={confirmCreditNote} />
    <CancelInvoiceDialog invoice={cancelTarget} onOpenChange={(open) => { if (!open) setCancelTarget(null); }} pending={cancelTarget !== null && busyId === cancelTarget.id} onConfirm={confirmCancel} />
  </div>;
}
