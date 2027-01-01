import { useTranslation } from "react-i18next";

import { PawMark } from "@/components/PawMark";
import { formatClinicDateTime, formatDateOnly } from "@/lib/format";
import { PrescriptionData, prescriptionNumber, treatmentDays } from "./usePrescriptionData";

export default function PrescriptionThermal({ data }: { data: PrescriptionData }) {
  const { t } = useTranslation();
  const { clinic, appointment, pet, owner, medications } = data;
  const weight = appointment.weight ?? pet.weight;

  return (
    <article className="rx-sheet rx-thermal" data-testid="prescription-thermal">
      <header className="rx-thermal__header">
        {clinic.logo_data_uri ? <img className="rx-thermal__logo" src={clinic.logo_data_uri} alt="" /> : <PawMark className="rx-thermal__mark" />}
        <h1>{clinic.name}</h1>
        {clinic.address && <p>{clinic.address}</p>}
        {clinic.phone && <p>{t("prescription.phoneShort", { phone: clinic.phone })}</p>}
        {clinic.nif && <p>{t("prescription.nif", { nif: clinic.nif })}</p>}
      </header>

      <hr />
      <section className="rx-thermal__title">
        <h2>{t("prescription.title")}</h2>
        <p>{t("prescription.number", { number: prescriptionNumber(appointment.id) })}</p>
        <p>{formatClinicDateTime(appointment.scheduled_at)}</p>
      </section>
      <hr />

      <section>
        <h3>{t("prescription.patient")}</h3>
        <dl>
          <dt>{t("prescription.name")}</dt><dd>{pet.name}</dd>
          <dt>{t("prescription.species")}</dt><dd>{[t(`pets.species.${pet.species}`, { defaultValue: pet.species }), pet.breed].filter(Boolean).join(" · ")}</dd>
          {weight ? <><dt>{t("prescription.weight")}</dt><dd>{t("prescription.kg", { value: String(weight).replace(".", ",") })}</dd></> : null}
          {pet.birth_date ? <><dt>{t("prescription.birth")}</dt><dd>{formatDateOnly(pet.birth_date)}</dd></> : null}
        </dl>
      </section>
      <section>
        <h3>{t("prescription.owner")}</h3>
        <dl>
          <dt>{t("prescription.name")}</dt><dd>{owner.name}</dd>
          {owner.phone ? <><dt>{t("prescription.phone")}</dt><dd>{owner.phone}</dd></> : null}
          <dt>{t("prescription.vet")}</dt><dd>{appointment.vet_name ?? "—"}</dd>
        </dl>
      </section>

      {data.diagnosis && (
        <>
          <hr />
          <section>
            <h3>{t("prescription.diagnosis")}</h3>
            <p className="rx-thermal__text">{data.diagnosis}</p>
          </section>
        </>
      )}

      {medications.length > 0 && (
        <>
          <hr />
          <section>
            <h3>{t("prescription.medications")}</h3>
            <ol className="rx-thermal__meds">
              {medications.map((medication, index) => {
                const days = treatmentDays(medication.startDate, medication.endDate);
                const posology = [medication.dosage, medication.frequency, medication.route].filter(Boolean).join(" · ");
                return (
                  <li key={medication.id ?? index}>
                    <strong>{index + 1}. {medication.name}</strong>
                    <span>{posology}</span>
                    {days ? <span>{t("prescription.duration")}: {t("prescription.days", { count: days })}</span> : null}
                    {medication.instructions && <em>{medication.instructions}</em>}
                  </li>
                );
              })}
            </ol>
          </section>
        </>
      )}

      {data.freeText && (
        <>
          <hr />
          <section>
            <h3>{t("prescription.generalInstructions")}</h3>
            <p className="rx-thermal__text">{data.freeText}</p>
          </section>
        </>
      )}

      <hr />
      <footer className="rx-thermal__footer">
        <div className="rx-thermal__line" />
        <strong>{appointment.vet_name ?? "—"}</strong>
        <span>{t("prescription.vetRole")}</span>
        <small>{t("prescription.issuedAt", { date: formatClinicDateTime(new Date()) })}</small>
        <small>{t("prescription.brand")}</small>
      </footer>
    </article>
  );
}
