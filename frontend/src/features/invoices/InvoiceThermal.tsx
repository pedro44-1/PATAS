import { useTranslation } from "react-i18next";

import { PawMark } from "@/components/PawMark";
import { formatKz } from "@/lib/format";
import AgtQrCode from "./AgtQrCode";
import { exemptionMentions, formatQuantity, formatRate, InvoicePrintData, invoicePrintView, taxSummary } from "./useInvoicePrintData";

export default function InvoiceThermal({ data }: { data: InvoicePrintData }) {
  const { t } = useTranslation();
  const { invoice, clinic } = data;
  const view = invoicePrintView(data, t);
  const summary = taxSummary(invoice);
  const mentions = exemptionMentions(invoice);

  return (
    <article className="rx-sheet inv-th" data-testid="invoice-thermal">
      {view.cancelled && <div className="inv-watermark inv-watermark--thermal" aria-hidden="true">{t("invoicePrint.cancelled")}</div>}
      <header className="inv-th__brand">
        {clinic?.logo_data_uri ? <img className="inv-th__logo" src={clinic.logo_data_uri} alt="" /> : <PawMark className="inv-th__mark" />}
        <div>
          <h1>{view.clinicName}</h1>
          <p className="inv-th__tag">{t("invoicePrint.clinicTagline")}</p>
        </div>
      </header>
      {view.fiscalNotice && <p className="inv-notice" role="note"><strong>{t("invoicePrint.noFiscalValue")}</strong> {view.fiscalNotice}</p>}
      <section className="inv-th__issuer">
        <strong>{view.issuer.name}</strong>
        <p>{[t("invoicePrint.nif", { nif: view.issuer.nif ?? t("invoicePrint.notProvided") }), view.issuer.phone && t("invoicePrint.phone", { phone: view.issuer.phone })].filter(Boolean).join(" · ")}</p>
        <p>{t("invoicePrint.addressLine", { address: view.issuer.address || t("invoicePrint.notProvided") })}</p>
      </section>
      <hr className="inv-th__rule" />
      <section className="inv-th__title">
        <h2>{t(`invoices.documentTypeShort.${invoice.document_type}`)}</h2>
        <p>{invoice.document_number ?? t("invoicePrint.draft")} · {view.chip}</p>
      </section>
      <section className="inv-th__ident">
        <div>
          <h3>{t("invoicePrint.customer")}</h3>
          <strong>{view.customer.name}</strong>
          {view.customer.nif && <>
            <p>{t("invoicePrint.nif", { nif: view.customer.nif })}</p>
            <p>{t("invoicePrint.addressLine", { address: view.customer.address || t("invoicePrint.notProvided") })}</p>
          </>}
          {view.meta.filter((item) => !item.customerNif).map((item) => <p key={item.label}>{item.label}: {item.value}</p>)}
          {view.notes.map((note) => <p key={note}>{note}</p>)}
        </div>
        {view.qrValue && (
          <figure className="inv-qr">
            <AgtQrCode value={view.qrValue} label={t("invoicePrint.qrLabel")} className="inv-th__qr" />
            <figcaption>{view.qrCaption}</figcaption>
          </figure>
        )}
      </section>
      {invoice.items.length > 0 && <>
        <p className="inv-th__head"><span>{t("invoicePrint.description")}</span><span>{t("invoicePrint.totalKz")}</span></p>
        <ol className="inv-th__lines">
          {invoice.items.map((item) => (
            <li key={item.id}>
              <p className="inv-th__row"><strong>{item.description}</strong><strong>{formatKz(item.subtotal).replace(/\s*Kz$/, "")}</strong></p>
              <small>{formatQuantity(item.quantity)} {item.unit} × {formatKz(item.unit_price)} · {t("invoicePrint.vat")} {formatRate(item.tax_rate)}{item.tax_exemption_code ? ` (${item.tax_exemption_code})` : ""}</small>
              {Number(item.settlement_amount) > 0 && <small>{t("invoicePrint.discount", { amount: formatKz(item.settlement_amount) })}</small>}
            </li>
          ))}
        </ol>
      </>}
      {mentions.length > 0 && <section className="inv-th__mentions">{mentions.map((item) => <p key={item.code}>({item.code}) {item.mention}</p>)}</section>}
      <hr className="inv-th__dash" />
      <section className="inv-th__sums">
        <p className="inv-th__row"><span>{t("invoicePrint.netTotal")}</span><span>{formatKz(invoice.subtotal)}</span></p>
        {summary.map((row) => (
          <p key={row.key} className="inv-th__row">
            <span>{row.exemptionCode ? `${t("invoicePrint.exempt")} (${row.exemptionCode})` : t("invoicePrint.vatAt", { rate: formatRate(row.rate) })} {t("invoicePrint.onBase", { base: formatKz(row.base) })}</span>
            <span>{formatKz(row.tax)}</span>
          </p>
        ))}
      </section>
      <hr className="inv-th__rule" />
      <p className="inv-th__row inv-th__total"><span>{t("invoicePrint.grossTotal")}</span><span>{formatKz(invoice.amount)}</span></p>
      <p className="inv-th__words"><strong>{t("invoicePrint.inWords")}</strong> {view.amountInWords}</p>
      <hr className="inv-th__dash" />
      <footer className="inv-th__footer">
        <p>{t("invoicePrint.stateLine", { states: view.states.join(" · ") })}</p>
        <p>{view.softwareMention}</p>
        <p className="inv-th__thanks">{t("invoicePrint.thanks")}</p>
      </footer>
    </article>
  );
}
