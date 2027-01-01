import type {
  AgtCancelReason,
  AgtStatus,
  AgtStatusResponse,
  CreditNoteCreate,
  InvoiceCancelRequest,
  InvoiceCreate,
  InvoiceDocumentType,
  InvoiceResponse,
  InvoiceStatus,
  InvoiceUpdate,
  PaymentMethod,
  ReceiptCreate,
} from "@patas/shared-types";

import api from "./client";
import type { PageParams } from "./pagination";

export type Invoice = InvoiceResponse;
export type {
  AgtCancelReason,
  AgtStatus,
  AgtStatusResponse,
  CreditNoteCreate,
  InvoiceCancelRequest,
  InvoiceCreate,
  InvoiceDocumentType,
  InvoiceStatus,
  InvoiceUpdate,
  PaymentMethod,
  ReceiptCreate,
};

export interface InvoiceListParams extends PageParams {
  owner_id?: number;
  pet_id?: number;
  appointment_id?: number;
  status?: string;
  document_type?: InvoiceDocumentType;
  agt_status?: AgtStatus;
}

export const invoicesApi = {
  list: (params: InvoiceListParams = {}) => api.get<Invoice[]>("/invoices/", { params }),
  get: (id: number) => api.get<Invoice>(`/invoices/${id}`),
  create: (data: InvoiceCreate) => api.post<Invoice>("/invoices/", data),
  update: (id: number, data: InvoiceUpdate) => api.patch<Invoice>(`/invoices/${id}`, data),
  issue: (id: number) => api.post<Invoice>(`/invoices/${id}/issue`),
  cancel: (id: number, data: InvoiceCancelRequest) => api.post<Invoice>(`/invoices/${id}/cancel`, data),
  creditNote: (id: number, data: CreditNoteCreate) => api.post<Invoice>(`/invoices/${id}/credit-note`, data),
  receipt: (id: number, data: ReceiptCreate) => api.post<Invoice>(`/invoices/${id}/receipt`, data),
  correct: (id: number) => api.post<Invoice>(`/invoices/${id}/correct`),
  agtStatus: (id: number) => api.get<AgtStatusResponse>(`/invoices/${id}/agt-status`),
  agtRefresh: (id: number) => api.post<AgtStatusResponse>(`/invoices/${id}/agt-refresh`),
};
