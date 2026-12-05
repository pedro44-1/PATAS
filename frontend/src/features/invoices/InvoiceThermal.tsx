import { useTranslation } from "react-i18next";

import { formatClinicDate, formatKz } from "@/lib/format";
import { exemptionMentions, formatQuantity, formatRate, InvoicePrintData, taxSummary } from "./useInvoicePrintData";

export default function InvoiceThermal({ data }: { data: InvoicePrintData }) {
  const { t } = useTranslation();
  const { invoice, clinic, fiscal, reference } = data;
  const issuerNif = invoice.issuer_nif ?? clinic?.nif;
  const issuerAddress = invoice.issuer_address ?? clinic?.address;
  const issuerPhone = invoice.issuer_phone ?? clinic?.phone;
  const summary = taxSummary(invoice);
  const mentions = exemptionMentions(invoice);
  const showPayment = (invoice.document_type === "FR" || invoice.document_type === "RC") && invoice.payment_method;

  return (
    <article className="rx-sheet rx-thermal inv-sheet" data-testid="invoice-thermal">
      {invoice.document_status === "A" && <div className="inv-watermark inv-watermark--thermal" aria-hidden="true">{t("invoicePrint.cancelled")}</div>}
      <header className="rx-thermal__header">
        {clinic?.logo_data_uri && <img className="rx-thermal__logo" src={clinic.logo_data_uri} alt="" />}
        <h1>{invoice.issuer_name ?? clinic?.name}</h1>
        {issuerAddress && <p>{issuerAddress}</p>}
        {issuerPhone && <p>{t("invoicePrint.phone", { phone: issuerPhone })}</p>}
        {issuerNif && <p>{t("invoicePrint.nif", { nif: issuerNif })}</p>}
      </header>
      <hr />
      <section className="rx-thermal__title">
        <h2>{t(`invoices.documentTypeShort.${invoice.document_type}`)}</h2>
        <p>{invoice.document_number ?? t("invoicePrint.draft")}</p>
        <p>{formatClinicDate(invoice.issued_at ?? invoice.created_at)}</p>
      </section>
      <hr />
      <section>
        <h3>{t("invoicePrint.customer")}</h3>
        <dl>
          <dt>{t("invoicePrint.name")}</dt><dd>{invoice.customer_nif ? invoice.customer_name ?? "—" : t("invoicePrint.consumerFinal")}</dd>
          {invoice.customer_nif && <><dt>{t("invoicePrint.nifLabel")}</dt><dd>{invoice.customer_nif}</dd></>}
          {reference?.document_number && <><dt>{t("invoicePrint.reference")}</dt><dd>{reference.document_number}</dd></>}
          {invoice.rejected_document_no && <><dt>{t("invoicePrint.reference")}</dt><dd>{invoice.rejected_document_no}</dd></>}
          {showPayment && <><dt>{t("invoicePrint.paymentMethod")}</dt><dd>{t(`invoices.paymentMethod.${invoice.payment_method}`)}</dd></>}
          {invoice.document_type === "NC" && invoice.reason && <><dt>{t("invoicePrint.reason")}</dt><dd>{invoice.reason}</dd></>}
        </dl>
      </section>
      {invoice.items.length > 0 && <>
        <hr />
        <ol className="rx-thermal__meds">
          {invoice.items.map((item) => (
            <li key={item.id}>
              <strong>{item.description}</strong>
              <span className="inv-thermal-row"><span>{formatQuantity(item.quantity)} × {formatKz(item.unit_price)} · {t("invoicePrint.vatRate")} {formatRate(item.tax_rate)}{item.tax_exemption_code ? ` (${item.tax_exemption_code})` : ""}</span><span>{formatKz(item.subtotal)}</span></span>
            </li>
          ))}
        </ol>
      </>}
      <hr />
      {summary.length > 0 && <section>
        <h3>{t("invoicePrint.taxSummary")}</h3>
        {summary.map((row) => <p key={row.key} className="inv-thermal-row"><span>{row.exemptionCode ? `${t("invoicePrint.exempt")} (${row.exemptionCode})` : formatRate(row.rate)} · {formatKz(row.base)}</span><span>{formatKz(row.tax)}</span></p>)}
      </section>}
      {mentions.length > 0 && <section className="inv-thermal-mentions">{mentions.map((item) => <p key={item.code}>{item.code} — {item.mention}</p>)}</section>}
      <hr />
      <section>
        <p className="inv-thermal-row"><span>{t("invoicePrint.netTotal")}</span><span>{formatKz(invoice.subtotal)}</span></p>
        <p className="inv-thermal-row"><span>{t("invoicePrint.taxTotal")}</span><span>{formatKz(invoice.tax_total)}</span></p>
        <p className="inv-thermal-row inv-thermal-total"><span>{t("invoicePrint.grossTotal")}</span><span>{formatKz(invoice.amount)}</span></p>
      </section>
      <hr />
      <footer className="rx-thermal__footer">
        <small>{t("invoicePrint.agtStatus")}: {t(`invoices.agtStatus.${invoice.agt_status}`)}</small>
        <small>{fiscal?.software_validation_number ? t("invoicePrint.software", { number: fiscal.software_validation_number }) : t("invoicePrint.softwarePending")}</small>
        <small>{t("prescription.brand")}</small>
      </footer>
    </article>
  );
}
