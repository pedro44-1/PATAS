import { useTranslation } from "react-i18next";
import { PawPrint } from "lucide-react";

import { formatClinicDate, formatKz } from "@/lib/format";
import { exemptionMentions, formatQuantity, formatRate, InvoicePrintData, taxSummary } from "./useInvoicePrintData";

export default function InvoiceA4({ data, mode }: { data: InvoicePrintData; mode: "color" | "bw" }) {
  const { t } = useTranslation();
  const { invoice, clinic, fiscal, reference } = data;
  const issuerName = invoice.issuer_name ?? clinic?.name ?? "";
  const issuerNif = invoice.issuer_nif ?? clinic?.nif;
  const issuerAddress = invoice.issuer_address ?? clinic?.address;
  const issuerPhone = invoice.issuer_phone ?? clinic?.phone;
  const cancelled = invoice.document_status === "A";
  const summary = taxSummary(invoice);
  const mentions = exemptionMentions(invoice);
  const showPayment = (invoice.document_type === "FR" || invoice.document_type === "RC") && invoice.payment_method;
  const referenceNumber = reference?.document_number ?? null;
  const contact = [issuerPhone && t("invoicePrint.phone", { phone: issuerPhone }), issuerNif && t("invoicePrint.nif", { nif: issuerNif })].filter(Boolean).join(" · ");

  return (
    <article className={`rx-sheet rx-a4 rx-a4--${mode} inv-sheet`} data-testid="invoice-a4">
      {cancelled && <div className="inv-watermark" aria-hidden="true">{t("invoicePrint.cancelled")}</div>}
      <header className="rx-a4__header">
        <div className="rx-a4__logo">
          {clinic?.logo_data_uri ? <img src={clinic.logo_data_uri} alt="" /> : <PawPrint aria-hidden="true" />}
        </div>
        <div className="rx-a4__clinic">
          <h1>{issuerName}</h1>
          {issuerAddress && <p>{issuerAddress}</p>}
          {contact && <p>{contact}</p>}
        </div>
        <div className="rx-a4__title">
          <h2>{t(`invoices.documentTypeShort.${invoice.document_type}`)}</h2>
          <p className="rx-a4__number">{invoice.document_number ?? t("invoicePrint.draft")}</p>
          <p>{t("invoicePrint.issueDate")}: {formatClinicDate(invoice.issued_at ?? invoice.created_at)}</p>
        </div>
      </header>

      <div className="rx-a4__cards">
        <section className="rx-a4__card">
          <h3>{t("invoicePrint.customer")}</h3>
          <dl>
            <dt>{t("invoicePrint.name")}</dt><dd>{invoice.customer_nif ? invoice.customer_name ?? "—" : t("invoicePrint.consumerFinal")}</dd>
            {invoice.customer_nif && <><dt>{t("invoicePrint.nifLabel")}</dt><dd>{invoice.customer_nif}</dd></>}
            {invoice.customer_nif && invoice.customer_address && <><dt>{t("invoicePrint.address")}</dt><dd>{invoice.customer_address}</dd></>}
          </dl>
        </section>
        <section className="rx-a4__card">
          <h3>{t("invoicePrint.document")}</h3>
          <dl>
            {referenceNumber && <><dt>{t("invoicePrint.reference")}</dt><dd>{referenceNumber}</dd></>}
            {invoice.rejected_document_no && <><dt>{t("invoicePrint.reference")}</dt><dd>{t("invoicePrint.correctionOf", { number: invoice.rejected_document_no })}</dd></>}
            {showPayment && <><dt>{t("invoicePrint.paymentMethod")}</dt><dd>{t(`invoices.paymentMethod.${invoice.payment_method}`)}</dd></>}
            {invoice.document_type === "NC" && invoice.reason && <><dt>{t("invoicePrint.reason")}</dt><dd>{invoice.reason}</dd></>}
            <dt>{t("invoicePrint.agtStatus")}</dt><dd>{t(`invoices.agtStatus.${invoice.agt_status}`)}</dd>
          </dl>
        </section>
      </div>

      {invoice.items.length > 0 && (
        <section className="rx-a4__section">
          <table className="rx-a4__table inv-table">
            <thead>
              <tr>
                <th className="inv-col-desc">{t("invoicePrint.description")}</th>
                <th className="inv-num">{t("invoicePrint.quantity")}</th>
                <th className="inv-num">{t("invoicePrint.unitPrice")}</th>
                <th className="inv-num">{t("invoicePrint.vatRate")}</th>
                <th className="inv-num">{t("invoicePrint.total")}</th>
              </tr>
            </thead>
            {invoice.items.map((item) => (
              <tbody key={item.id}>
                <tr>
                  <td className="inv-col-desc">{item.description}{item.tax_exemption_code && <sup> {item.tax_exemption_code}</sup>}</td>
                  <td className="inv-num">{formatQuantity(item.quantity)}</td>
                  <td className="inv-num">{formatKz(item.unit_price)}</td>
                  <td className="inv-num">{formatRate(item.tax_rate)}</td>
                  <td className="inv-num">{formatKz(item.subtotal)}</td>
                </tr>
              </tbody>
            ))}
          </table>
        </section>
      )}

      <div className="inv-bottom">
        <div className="inv-bottom__left">
          {summary.length > 0 && (
            <section className="rx-a4__section">
              <h3>{t("invoicePrint.taxSummary")}</h3>
              <table className="rx-a4__table inv-table">
                <thead><tr><th>{t("invoicePrint.taxRate")}</th><th className="inv-num">{t("invoicePrint.taxBase")}</th><th className="inv-num">{t("invoicePrint.taxAmount")}</th></tr></thead>
                <tbody>
                  {summary.map((row) => (
                    <tr key={row.key}>
                      <td>{row.exemptionCode ? `${t("invoicePrint.exempt")} (${row.exemptionCode})` : formatRate(row.rate)}</td>
                      <td className="inv-num">{formatKz(row.base)}</td>
                      <td className="inv-num">{formatKz(row.tax)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          )}
          {mentions.length > 0 && (
            <section className="rx-a4__section">
              <h3>{t("invoicePrint.exemptions")}</h3>
              <ul className="inv-mentions">{mentions.map((item) => <li key={item.code}>{item.code} — {item.mention}</li>)}</ul>
            </section>
          )}
        </div>
        <dl className="inv-totals">
          <dt>{t("invoicePrint.netTotal")}</dt><dd>{formatKz(invoice.subtotal)}</dd>
          <dt>{t("invoicePrint.taxTotal")}</dt><dd>{formatKz(invoice.tax_total)}</dd>
          <dt className="inv-totals__grand">{t("invoicePrint.grossTotal")}</dt><dd className="inv-totals__grand">{formatKz(invoice.amount)}</dd>
        </dl>
      </div>

      <div className="rx-a4__spacer" />

      <p className="rx-a4__fine">
        <span>{fiscal?.software_validation_number ? t("invoicePrint.software", { number: fiscal.software_validation_number }) : t("invoicePrint.softwarePending")}</span>
        <span>{t("prescription.brand")}</span>
      </p>
    </article>
  );
}
