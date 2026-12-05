import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { ArrowLeft, Printer } from "lucide-react";

import { Button } from "@/components/ui/button";
import InvoiceA4 from "@/features/invoices/InvoiceA4";
import InvoiceThermal from "@/features/invoices/InvoiceThermal";
import { useInvoicePrintData } from "@/features/invoices/useInvoicePrintData";
import { PRESCRIPTION_FORMATS, PrescriptionFormat, parsePrescriptionFormat } from "@/features/prescription/usePrescriptionData";
import "@/features/prescription/prescription.css";
import "@/features/invoices/invoice.css";

const PAGE_RULES: Record<PrescriptionFormat, string> = {
  "a4-color": "@page { size: A4; margin: 12mm; }",
  "a4-bw": "@page { size: A4; margin: 12mm; }",
  thermal: "@page { size: 80mm auto; margin: 0; }",
};

const FORMAT_LABEL_KEYS: Record<PrescriptionFormat, string> = {
  "a4-color": "prescription.formats.a4Color",
  "a4-bw": "prescription.formats.a4Bw",
  thermal: "prescription.formats.thermal",
};

export default function InvoicePrint() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { id } = useParams<{ id: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const format = parsePrescriptionFormat(searchParams.get("format"));
  const { data, loading, failed } = useInvoicePrintData(Number(id));

  function closeOrBack() {
    if (window.history.length > 1) navigate(-1);
    else window.close();
  }

  return (
    <div className="rx-screen">
      <style>{PAGE_RULES[format]}</style>
      <div className="mx-auto mb-5 flex max-w-[210mm] flex-wrap items-center justify-between gap-3 print:hidden">
        <Button variant="outline" onClick={closeOrBack}><ArrowLeft className="mr-2 size-4" />{t("common.back")}</Button>
        <div role="group" aria-label={t("prescription.formatLabel")} className="flex flex-wrap items-center gap-1 rounded-xl border border-border bg-white p-1">
          {PRESCRIPTION_FORMATS.map((option) => (
            <Button
              key={option}
              type="button"
              size="sm"
              variant={option === format ? "default" : "ghost"}
              aria-pressed={option === format}
              onClick={() => setSearchParams({ format: option }, { replace: true })}
            >
              {t(FORMAT_LABEL_KEYS[option])}
            </Button>
          ))}
        </div>
        <Button onClick={() => window.print()} disabled={!data}><Printer className="mr-2 size-4" />{t("prescription.print")}</Button>
      </div>

      {loading && <div className="flex h-64 items-center justify-center print:hidden"><div className="size-7 animate-spin rounded-full border-2 border-primary/30 border-t-primary" /></div>}
      {!loading && failed && <p role="alert" className="py-16 text-center text-sm text-muted-foreground">{t("invoicePrint.loadError")}</p>}
      {data && (format === "thermal"
        ? <InvoiceThermal data={data} />
        : <InvoiceA4 data={data} mode={format === "a4-bw" ? "bw" : "color"} />)}
    </div>
  );
}
