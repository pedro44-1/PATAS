import type {
  FiscalKeyImport,
  FiscalKeyResponse,
  FiscalSeries,
  FiscalSeriesRequest,
  FiscalSettings,
  FiscalSettingsUpdate,
  VatRegime,
} from "@patas/shared-types";

import api from "./client";

export type { FiscalKeyImport, FiscalKeyResponse, FiscalSeries, FiscalSeriesRequest, FiscalSettings, FiscalSettingsUpdate, VatRegime };

export interface VatExemption {
  code: string;
  mention: string;
}

export const fiscalApi = {
  getSettings: () => api.get<FiscalSettings>("/fiscal/settings"),
  updateSettings: (data: FiscalSettingsUpdate) => api.put<FiscalSettings>("/fiscal/settings", data),
  generateKeys: (rotate = false) =>
    api.post<FiscalKeyResponse>("/fiscal/keys/generate", undefined, rotate ? { params: { rotate: true } } : undefined),
  importKey: (data: FiscalKeyImport) => api.post<FiscalKeyResponse>("/fiscal/keys/import", data),
  listSeries: () => api.get<FiscalSeries[]>("/fiscal/series"),
  syncSeries: () => api.post<FiscalSeries[]>("/fiscal/series/sync"),
  requestSeries: (data: FiscalSeriesRequest) => api.post<FiscalSeries>("/fiscal/series/request", data),
  vatExemptions: () => api.get<VatExemption[]>("/fiscal/vat-exemptions"),
};
