import { useEffect, useState } from "react";
import type { TFunction } from "i18next";

import { Clinic, clinicsApi } from "@/api/clinics";
import { FiscalSettings, fiscalApi } from "@/api/fiscal";
import { Invoice, invoicesApi } from "@/api/invoices";
import { amountInWords } from "@/lib/amount-in-words";
import { formatClinicDate, formatClinicDateTime } from "@/lib/format";
import { agtQrUrl } from "./AgtQrCode";

const ANONYMOUS_CUSTOMER_NIF = "999999999";
const MOCK_REQUEST_PREFIX = "MOCK-";

type FiscalNotice = "mock" | "homologation" | "draft" | "cancelled" | "unknownMode" | "invalid" | "pending";

export interface PrintParty {
  name: string;
  nif: string | null;
  address: string | null;
  phone: string | null;
}

export interface PrintMetaItem {
  label: string;
  value: string;
  customerNif?: boolean;
}

export interface InvoicePrintView {
  cancelled: boolean;
  chip: string;
  clinicName: string;
  issuer: PrintParty;
  customer: PrintParty;
  meta: PrintMetaItem[];
  notes: string[];
  states: string[];
  qrValue: string | null;
  qrCaption: string;
  softwareMention: string;
  amountInWords: string;
  fiscalNotice: string | null;
}

export const isReceipt = (invoice: Invoice) => invoice.document_type === "RG" || invoice.document_type === "RC";

function fiscalNotice({ invoice, fiscal, mockSubmission }: InvoicePrintData): FiscalNotice | null {
  if (fiscal?.agt_mode === "mock" || mockSubmission) return "mock";
  if (!invoice.document_number) return "draft";
  if (invoice.document_status === "A") return "cancelled";
  if (!fiscal) return "unknownMode";
  if (fiscal.agt_environment !== "production") return "homologation";
  if (invoice.agt_status === "invalid") return "invalid";
  return invoice.agt_status === "valid" ? null : "pending";
}

export function invoicePrintView(data: InvoicePrintData, t: TFunction): InvoicePrintView {
  const { invoice, clinic, fiscal, reference } = data;
  const notice = fiscalNotice(data);
  const cancelled = invoice.document_status === "A";
  const issued = Boolean(invoice.document_number);
  const issuer: PrintParty = {
    name: invoice.issuer_name ?? clinic?.name ?? "",
    nif: invoice.issuer_nif ?? clinic?.nif ?? null,
    address: invoice.issuer_address ?? clinic?.address ?? null,
    phone: invoice.issuer_phone ?? clinic?.phone ?? null,
  };
  const anonymous = !invoice.customer_nif || invoice.customer_nif === ANONYMOUS_CUSTOMER_NIF;
  const customer: PrintParty = anonymous
    ? { name: t("invoicePrint.consumerFinal"), nif: null, address: null, phone: null }
    : { name: invoice.customer_name ?? "—", nif: invoice.customer_nif, address: invoice.customer_address, phone: invoice.customer_phone };

  const meta: PrintMetaItem[] = [{ label: t("invoicePrint.issueDate"), value: formatClinicDateTime(invoice.issued_at ?? invoice.created_at) }];
  if (invoice.document_type === "FT" && invoice.due_at) meta.push({ label: t("invoicePrint.dueDate"), value: formatClinicDate(invoice.due_at) });
  if ((invoice.document_type === "FR" || isReceipt(invoice)) && invoice.payment_method) {
    meta.push({ label: t("invoicePrint.paymentMethod"), value: t(`invoices.paymentMethod.${invoice.payment_method}`) });
  }
  if (reference?.document_number) meta.push({ label: t("invoicePrint.reference"), value: reference.document_number });
  if (invoice.rejected_document_no) meta.push({ label: t("invoicePrint.correctionOfLabel"), value: invoice.rejected_document_no });
  meta.push({ label: t("invoicePrint.customerNif"), value: customer.nif ?? t("invoicePrint.consumerFinal"), customerNif: true });
  if (invoice.appointment_id) meta.push({ label: t("invoicePrint.appointment"), value: `#${invoice.appointment_id}` });

  const notes = [invoice.description?.trim() || null];
  if (invoice.reason) notes.push(t(cancelled ? "invoicePrint.cancelReasonLine" : "invoicePrint.reasonLine", { reason: invoice.reason }));

  const documentState = cancelled ? t("invoicePrint.stateCancelled") : issued ? t("invoicePrint.stateIssued") : t("invoicePrint.stateDraft");
  const states = [t("invoicePrint.stateDocument", { state: documentState })];
  if (invoice.document_type === "FT" && issued && !cancelled) states.push(t("invoicePrint.statePayment", { state: t(`invoices.status.${invoice.status}`) }));
  states.push(t("invoicePrint.stateAgt", { state: t(`invoices.agtStatus.${notice === "mock" ? "draft" : invoice.agt_status}`) }));

  return {
    cancelled,
    chip: cancelled ? t("invoicePrint.cancelled") : issued ? t("invoicePrint.originalChip") : t("invoicePrint.draftChip"),
    clinicName: clinic?.name ?? issuer.name,
    issuer,
    customer,
    meta,
    notes: notes.filter((note): note is string => Boolean(note)),
    states,
    qrValue: issued && issuer.nif && invoice.document_number ? agtQrUrl(issuer.nif, invoice.document_number) : null,
    qrCaption: t(notice ? "invoicePrint.qrCaptionUnvalidated" : "invoicePrint.qrCaption"),
    amountInWords: amountInWords(invoice.amount),
    fiscalNotice: notice && t(`invoicePrint.fiscalNotice.${notice}`),
    softwareMention: fiscal?.software_validation_number
      ? t("invoicePrint.software", { number: fiscal.software_validation_number })
      : t("invoicePrint.softwarePending"),
  };
}

export interface InvoicePrintData {
  invoice: Invoice;
  clinic: Clinic | null;
  fiscal: FiscalSettings | null;
  reference: Invoice | null;
  mockSubmission: boolean;
}

export interface TaxSummaryRow {
  key: string;
  taxCode: string;
  rate: number;
  exemptionCode: string | null;
  base: number;
  tax: number;
}

export interface ExemptionMention {
  code: string;
  mention: string;
}

export function taxSummary(invoice: Invoice): TaxSummaryRow[] {
  const rows = new Map<string, TaxSummaryRow>();
  for (const item of invoice.items) {
    const rate = Number(item.tax_rate);
    const key = `${item.tax_code}|${rate}|${item.tax_exemption_code ?? ""}`;
    const row = rows.get(key) ?? { key, taxCode: item.tax_code, rate, exemptionCode: item.tax_exemption_code, base: 0, tax: 0 };
    row.base = Math.round((row.base + Number(item.subtotal)) * 100) / 100;
    row.tax = Math.round((row.tax + Number(item.tax_amount)) * 100) / 100;
    rows.set(key, row);
  }
  return [...rows.values()].sort((a, b) => b.rate - a.rate);
}

export function exemptionMentions(invoice: Invoice): ExemptionMention[] {
  const mentions = new Map<string, string>();
  for (const item of invoice.items) {
    if (item.tax_exemption_code && item.tax_exemption_mention) mentions.set(item.tax_exemption_code, item.tax_exemption_mention);
  }
  return [...mentions.entries()].map(([code, mention]) => ({ code, mention }));
}

export function formatRate(rate: string | number): string {
  return `${Number(rate).toLocaleString("pt-AO", { maximumFractionDigits: 2 })}%`;
}

export function formatQuantity(quantity: string | number): string {
  return Number(quantity).toLocaleString("pt-AO", { maximumFractionDigits: 3 });
}

export function useInvoicePrintData(invoiceId: number) {
  const [data, setData] = useState<InvoicePrintData | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!invoiceId) {
      setFailed(true);
      setLoading(false);
      return;
    }
    let active = true;
    setLoading(true);
    setFailed(false);
    invoicesApi.get(invoiceId)
      .then(async ({ data: invoice }) => {
        const [clinic, fiscal, reference, agt] = await Promise.allSettled([
          clinicsApi.get(),
          fiscalApi.getSettings(),
          invoice.reference_invoice_id ? invoicesApi.get(invoice.reference_invoice_id) : Promise.resolve(null),
          invoice.document_number ? invoicesApi.agtStatus(invoiceId) : Promise.resolve(null),
        ]);
        if (!active) return;
        setData({
          invoice,
          clinic: clinic.status === "fulfilled" ? clinic.value.data : null,
          fiscal: fiscal.status === "fulfilled" ? fiscal.value.data : null,
          reference: reference.status === "fulfilled" && reference.value ? reference.value.data : null,
          mockSubmission: agt.status === "fulfilled" && Boolean(agt.value?.data.request_id?.startsWith(MOCK_REQUEST_PREFIX)),
        });
      })
      .catch(() => { if (active) setFailed(true); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [invoiceId]);

  return { data, loading, failed };
}
