import type { IssuableDocumentType } from "./invoice.js";

export type VatRegime = "GERAL" | "SIMPLIFICADO" | "EXCLUSAO";
export type FiscalKeySource = "generated" | "imported";
export type FiscalSeriesStatus = "A" | "U" | "F";

export interface FiscalSettings {
  enabled: boolean;
  agt_username: string | null;
  has_agt_password: boolean;
  has_private_key: boolean;
  public_key_pem: string | null;
  key_generated_at: string | null;
  key_source: FiscalKeySource | null;
  vat_regime: VatRegime;
  eac_code: string;
  establishment_number: string;
  agt_mode: string;
  agt_environment: "mock" | "homologation" | "production";
  software_validation_number: string | null;
}

export interface FiscalSettingsUpdate {
  enabled?: boolean;
  agt_username?: string;
  agt_password?: string;
  vat_regime?: VatRegime;
  eac_code?: string;
  establishment_number?: string;
}

export interface FiscalKeyImport {
  private_key_pem: string;
}

export interface FiscalKeyResponse {
  public_key_pem: string;
  key_generated_at: string;
}

export interface FiscalSeries {
  id: number;
  document_type: string;
  series_code: string;
  series_year: number;
  contingency: boolean;
  establishment_number: string | null;
  first_number: number;
  last_number: number | null;
  next_number: number;
  status: FiscalSeriesStatus;
  created_at: string | null;
}

export interface FiscalSeriesRequest {
  document_type: IssuableDocumentType;
  series_year: number;
  contingency?: boolean;
}
