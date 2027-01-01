import { useTranslation } from "react-i18next";

import { PawMark } from "@/components/PawMark";
import { formatClinicDate, formatKz } from "@/lib/format";
import AgtQrCode from "./AgtQrCode";
import { exemptionMentions, formatQuantity, formatRate, InvoicePrintData, invoicePrintView, isReceipt, taxSummary } from "./useInvoicePrintData";

export default function InvoiceA4({ data, mode }: { data: InvoicePrintData; mode: "color" | "bw" }) {
  const { t } = useTranslation();
  const { invoice, clinic } = data;
  const view = invoicePrintView(data, t);
  const summary = taxSummary(invoice);
  const mentions = exemptionMentions(invoice);

  return (
    <article className={`rx-sheet inv-a4 inv-a4--${mode}`} data-testid="invoice-a4">
      {view.cancelled && <div className="inv-watermark" aria-hidden="true">{t("invoicePrint.cancelled")}</div>}
      <header className="inv-a4__brand">
        {clinic?.logo_data_uri ? <img className="inv-a4__logo" src={clinic.logo_data_uri} alt="" /> : <PawMark className="inv-a4__mark" />}
        <div className="inv-a4__brand-text">
          <h1>{view.clinicName}</h1>
          <p>{t("invoicePrint.clinicTagline")}</p>
        </div>
        <span className={`inv-chip${view.cancelled ? " inv-chip--danger" : ""}`}>{view.chip}</span>
      </header>

      {view.fiscalNotice && <p className="inv-notice" role="note"><strong>{t("invoicePrint.noFiscalValue")}</strong> {view.fiscalNotice}</p>}

      <section className="inv-a4__parties">
        <div className="inv-party">
          <h3>{t("invoicePrint.issuer")}</h3>
          <strong>{view.issuer.name}</strong>
          <p>{t("invoicePrint.nif", { nif: view.issuer.nif ?? t("invoicePrint.notProvided") })}</p>
          <p>{t("invoicePrint.addressLine", { address: view.issuer.address || t("invoicePrint.notProvided") })}</p>
          {view.issuer.phone && <p>{t("invoicePrint.phone", { phone: view.issuer.phone })}</p>}
        </div>
        {view.qrValue && (
          <figure className="inv-qr">
            <AgtQrCode value={view.qrValue} label={t("invoicePrint.qrLabel")} className="inv-qr__code" />
            <figcaption>{view.qrCaption}</figcaption>
          </figure>
        )}
        <div className="inv-party inv-party--right">
          <h3>{t("invoicePrint.customer")}</h3>
          <strong>{view.customer.name}</strong>
          {view.customer.nif && <>
            <p>{t("invoicePrint.nif", { nif: view.customer.nif })}</p>
            <p>{t("invoicePrint.addressLine", { address: view.customer.address || t("invoicePrint.notProvided") })}</p>
          </>}
          {view.customer.phone && <p>{t("invoicePrint.phone", { phone: view.customer.phone })}</p>}
        </div>
      </section>

      <div className="inv-a4__title">
        <h2>
          <span className="inv-a4__type">{t("invoicePrint.titleNumber", { type: t(`invoices.documentTypeShort.${invoice.document_type}`) })}</span>
          <span className="inv-a4__number">{invoice.document_number ?? t("invoicePrint.draft")}</span>
        </h2>
        <span>{t("invoicePrint.original")}</span>
      </div>

      <dl className="inv-a4__meta">
        {view.meta.map((item) => (
          <div key={item.label}>
            <dt>{item.label}</dt>
            <dd>{item.value}</dd>
          </div>
        ))}
      </dl>

      {view.notes.length > 0 && (
        <p className="inv-a4__notes">
          <strong>{t("invoicePrint.notes")}</strong>
          <span>{view.notes.join(" · ")}</span>
        </p>
      )}

      {invoice.items.length > 0 && (
        <table className="inv-a4__lines">
          <thead>
            <tr>
              <th className="inv-col-code">{t("invoicePrint.code")}</th>
              <th>{t("invoicePrint.description")}</th>
              <th className="inv-num">{t("invoicePrint.unitPrice")}</th>
              <th className="inv-num">{t("invoicePrint.unit")}</th>
              <th className="inv-num">{t("invoicePrint.quantity")}</th>
              <th className="inv-num">{t("invoicePrint.vat")}</th>
              <th className="inv-num">{t("invoicePrint.total")}</th>
            </tr>
          </thead>
          <tbody>
            {invoice.items.map((item) => (
              <tr key={item.id}>
                <td className="inv-col-code">{item.code ?? "—"}</td>
                <td className="inv-col-desc">{item.description}{Number(item.settlement_amount) > 0 && <small>{t("invoicePrint.discount", { amount: formatKz(item.settlement_amount) })}</small>}</td>
                <td className="inv-num">{formatKz(item.unit_price)}</td>
                <td className="inv-num">{item.unit}</td>
                <td className="inv-num">{formatQuantity(item.quantity)}</td>
                <td className="inv-num">{item.tax_exemption_code ? `${formatRate(item.tax_rate)} (${item.tax_exemption_code})` : formatRate(item.tax_rate)}</td>
                <td className="inv-num">{formatKz(item.subtotal)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {isReceipt(invoice) && data.reference && (
        <table className="inv-a4__lines" data-testid="invoice-settled">
          <thead>
            <tr>
              <th>{t("invoicePrint.settledDocument")}</th>
              <th className="inv-num">{t("invoicePrint.documentDate")}</th>
              <th className="inv-num">{t("invoicePrint.documentValue")}</th>
              <th className="inv-num">{t("invoicePrint.settledValue")}</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td className="inv-col-desc">{data.reference.document_number ?? "—"}</td>
              <td className="inv-num">{formatClinicDate(data.reference.issued_at ?? data.reference.created_at)}</td>
              <td className="inv-num">{formatKz(data.reference.amount)}</td>
              <td className="inv-num">{formatKz(invoice.amount)}</td>
            </tr>
          </tbody>
        </table>
      )}

      {mentions.length > 0 && (
        <ul className="inv-a4__mentions" aria-label={t("invoicePrint.exemptions")}>
          {mentions.map((item) => <li key={item.code}>({item.code}) {item.mention}</li>)}
        </ul>
      )}

      <div className="inv-a4__bottom">
        <div className="inv-a4__bottom-left">
          <section className="inv-states">
            <h3>{t("invoicePrint.states")}</h3>
            <p>{view.states.map((state) => <span key={state}>{state}</span>)}</p>
          </section>
          {summary.length > 0 && (
            <table className="inv-a4__tax">
              <thead>
                <tr>
                  <th>{t("invoicePrint.taxRate")}</th>
                  <th className="inv-num">{t("invoicePrint.taxBase")}</th>
                  <th className="inv-num">{t("invoicePrint.taxAmount")}</th>
                </tr>
              </thead>
              <tbody>
                {summary.map((row) => (
                  <tr key={row.key}>
                    <td>{row.exemptionCode ? `${t("invoicePrint.exempt")} (${row.exemptionCode})` : t("invoicePrint.vatAt", { rate: formatRate(row.rate) })}</td>
                    <td className="inv-num">{formatKz(row.base)}</td>
                    <td className="inv-num">{formatKz(row.tax)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <section className="inv-summary">
          <h3>{t("invoicePrint.summary")}</h3>
          <dl>
            <dt>{t("invoicePrint.netTotal")}</dt><dd>{formatKz(invoice.subtotal)}</dd>
            <dt>{t("invoicePrint.taxTotal")}</dt><dd>{formatKz(invoice.tax_total)}</dd>
          </dl>
          <p className="inv-summary__total">
            <span>{t("invoicePrint.grossTotal")}</span>
            <strong>{formatKz(invoice.amount)}</strong>
          </p>
          <p className="inv-summary__words"><strong>{t("invoicePrint.inWords")}</strong> {view.amountInWords}</p>
        </section>
      </div>

      <div className="inv-a4__spacer" />

      <footer className="inv-a4__footer">
        <p>{view.softwareMention}</p>
        <p>{t("invoicePrint.footerNote")}</p>
      </footer>
    </article>
  );
}
