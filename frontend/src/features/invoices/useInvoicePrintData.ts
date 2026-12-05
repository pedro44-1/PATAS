import { useEffect, useState } from "react";

import { Clinic, clinicsApi } from "@/api/clinics";
import { FiscalSettings, fiscalApi } from "@/api/fiscal";
import { Invoice, invoicesApi } from "@/api/invoices";

export interface InvoicePrintData {
  invoice: Invoice;
  clinic: Clinic | null;
  fiscal: FiscalSettings | null;
  reference: Invoice | null;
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
        const [clinic, fiscal, reference] = await Promise.allSettled([
          clinicsApi.get(),
          fiscalApi.getSettings(),
          invoice.reference_invoice_id ? invoicesApi.get(invoice.reference_invoice_id) : Promise.resolve(null),
        ]);
        if (!active) return;
        setData({
          invoice,
          clinic: clinic.status === "fulfilled" ? clinic.value.data : null,
          fiscal: fiscal.status === "fulfilled" ? fiscal.value.data : null,
          reference: reference.status === "fulfilled" && reference.value ? reference.value.data : null,
        });
      })
      .catch(() => { if (active) setFailed(true); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [invoiceId]);

  return { data, loading, failed };
}
