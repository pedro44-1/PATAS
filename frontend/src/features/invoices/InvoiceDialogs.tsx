import { useEffect, useId, useState } from "react";
import { useTranslation } from "react-i18next";

import type { AgtCancelReason, Invoice, PaymentMethod } from "@/api/invoices";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/form-error";
import { FormSelect } from "@/components/ui/form-select";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { formatKz } from "@/lib/format";
import { previewLine, previewTotals } from "@/lib/invoice-tax";

export const PAYMENT_METHODS: PaymentMethod[] = ["cash", "bank-transfer", "tpa", "other"];

interface ActionDialogProps {
  invoice: Invoice | null;
  onOpenChange: (open: boolean) => void;
  pending: boolean;
}

export function ReceiptDialog({ invoice, onOpenChange, pending, onConfirm }: ActionDialogProps & { onConfirm: (method: PaymentMethod) => void }) {
  const { t } = useTranslation();
  const id = useId();
  const [method, setMethod] = useState<PaymentMethod>("tpa");

  useEffect(() => { if (invoice) setMethod(invoice.payment_method ?? "tpa"); }, [invoice]);

  return (
    <Dialog open={invoice !== null} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent showCloseButton={false}>
        <form className="grid gap-4" onSubmit={(event) => { event.preventDefault(); onConfirm(method); }}>
          <DialogHeader>
            <DialogTitle>{t("invoices.receiptDialog.title")}</DialogTitle>
            <DialogDescription>{t("invoices.receiptDialog.description", { number: invoice?.document_number ?? "" })}</DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5">
            <Label htmlFor={id}>{t("invoices.form.paymentMethod")}</Label>
            <FormSelect id={id} ariaLabel={t("invoices.form.paymentMethod")} value={method} onValueChange={(value) => setMethod(value as PaymentMethod)} options={PAYMENT_METHODS.map((value) => ({ value, label: t(`invoices.paymentMethod.${value}`) }))} />
          </div>
          <p className="flex justify-between rounded-xl bg-muted/50 p-3 text-sm"><span>{t("invoices.summary.total")}</span><strong className="tabular-nums">{formatKz(invoice?.amount)}</strong></p>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
            <Button type="submit" disabled={pending}>{t("invoices.receiptDialog.confirm")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function CancelInvoiceDialog({ invoice, onOpenChange, pending, onConfirm }: ActionDialogProps & { onConfirm: (reasonCode: AgtCancelReason, reason: string) => void }) {
  const { t } = useTranslation();
  const codeId = useId();
  const reasonId = useId();
  const [reasonCode, setReasonCode] = useState<AgtCancelReason>("I");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (invoice) {
      setReasonCode("I");
      setReason("");
    }
  }, [invoice]);

  return (
    <Dialog open={invoice !== null} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent showCloseButton={false}>
        <form className="grid gap-4" onSubmit={(event) => { event.preventDefault(); if (reason.trim()) onConfirm(reasonCode, reason.trim()); }}>
          <DialogHeader>
            <DialogTitle>{t("invoices.cancelDialog.title", { number: invoice?.document_number ?? "" })}</DialogTitle>
            <DialogDescription>{t("invoices.cancelDialog.description")}</DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5">
            <Label htmlFor={codeId}>{t("invoices.cancelDialog.reasonCode")}</Label>
            <FormSelect id={codeId} ariaLabel={t("invoices.cancelDialog.reasonCode")} value={reasonCode} onValueChange={(value) => setReasonCode(value as AgtCancelReason)} options={(["I", "N"] as AgtCancelReason[]).map((value) => ({ value, label: `${value} — ${t(`invoices.cancelReason.${value}`)}` }))} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={reasonId}>{t("invoices.cancelDialog.reason")}</Label>
            <Input id={reasonId} value={reason} maxLength={255} required onChange={(event) => setReason(event.target.value)} />
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>{t("common.back")}</Button>
            <Button type="submit" variant="destructive" disabled={pending || !reason.trim()}>{t("invoices.cancelDialog.confirm")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function CreditNoteDialog({ invoice, onOpenChange, pending, onConfirm }: ActionDialogProps & { onConfirm: (lines: { source_line_id: number; quantity: number }[], reason: string) => void }) {
  const { t } = useTranslation();
  const reasonId = useId();
  const [quantities, setQuantities] = useState<Record<number, number>>({});
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (invoice) {
      setQuantities({});
      setReason("");
      setError("");
    }
  }, [invoice]);

  const items = invoice?.items ?? [];
  const totals = previewTotals(items.map((item) => {
    const quantity = quantities[item.id] ?? 0;
    // Opposite roundings would show a full credit one cent above the invoice; the server closes it exactly.
    if (quantity === Number(item.quantity)) return { subtotal: Number(item.subtotal), tax: Number(item.tax_amount), total: Number(item.total) };
    return previewLine(quantity, item.unit_price_base || item.unit_price, item.tax_rate, "NC");
  }));

  function submit(event: React.FormEvent) {
    event.preventDefault();
    const lines = items
      .filter((item) => (quantities[item.id] ?? 0) > 0)
      .map((item) => ({ source_line_id: item.id, quantity: quantities[item.id] }));
    if (lines.length === 0) {
      setError(t("invoices.creditNoteDialog.noLines"));
      return;
    }
    if (!reason.trim()) return;
    onConfirm(lines, reason.trim());
  }

  return (
    <Dialog open={invoice !== null} onOpenChange={(next) => !pending && onOpenChange(next)}>
      <DialogContent showCloseButton={false} className="sm:max-w-2xl">
        <form className="grid gap-4" onSubmit={submit}>
          <DialogHeader>
            <DialogTitle>{t("invoices.creditNoteDialog.title")}</DialogTitle>
            <DialogDescription>{t("invoices.creditNoteDialog.description", { number: invoice?.document_number ?? "" })}</DialogDescription>
          </DialogHeader>
          <FormError message={error} />
          <div className="max-h-72 space-y-2 overflow-y-auto">
            {items.map((item) => {
              const inputId = `credit-line-${item.id}`;
              return (
                <div key={item.id} className="flex flex-wrap items-end justify-between gap-3 rounded-xl border border-border/70 p-3">
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold">{item.description}</p>
                    <p className="text-xs text-muted-foreground">{t("invoices.creditNoteDialog.available", { quantity: Number(item.quantity) })} · {formatKz(item.unit_price)}</p>
                  </div>
                  <div className="w-36 space-y-1">
                    <Label htmlFor={inputId} className="text-xs">{t("invoices.creditNoteDialog.quantity")}</Label>
                    <Input id={inputId} type="number" min="0" max={Number(item.quantity)} step="0.001" value={quantities[item.id] ?? ""} onChange={(event) => setQuantities((current) => ({ ...current, [item.id]: Math.min(Number(event.target.value) || 0, Number(item.quantity)) }))} />
                  </div>
                </div>
              );
            })}
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor={reasonId}>{t("invoices.creditNoteDialog.reason")}</Label>
            <Input id={reasonId} value={reason} maxLength={255} required onChange={(event) => setReason(event.target.value)} />
          </div>
          <p className="flex justify-between rounded-xl bg-muted/50 p-3 text-sm"><span>{t("invoices.creditNoteDialog.total")}</span><strong className="tabular-nums">{formatKz(totals.total)}</strong></p>
          <DialogFooter>
            <Button type="button" variant="outline" disabled={pending} onClick={() => onOpenChange(false)}>{t("common.cancel")}</Button>
            <Button type="submit" disabled={pending || !reason.trim()}>{t("invoices.creditNoteDialog.confirm")}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
