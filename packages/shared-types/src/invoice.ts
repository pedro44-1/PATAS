export type InvoiceStatus = "draft" | "sent" | "paid" | "cancelled";
export type PaymentMethod = "cash" | "bank-transfer" | "tpa" | "other";
/** "RC" only exists on receipts issued before AGT schema 2; new receipts are "RG". */
export type InvoiceDocumentType = "FT" | "FR" | "NC" | "RG" | "RC";
export type IssuableDocumentType = Exclude<InvoiceDocumentType, "RC">;
export type InvoiceLineKind = "SERVICE" | "PRODUCT";
export type VatTaxCode = "NOR" | "INT" | "RED" | "ISE";
export type AgtDocumentStatus = "N" | "A" | "C";
export type AgtCancelReason = "I" | "N";
export type AgtStatus = "draft" | "pending" | "submitted" | "valid" | "invalid";

export interface AgtError {
  idError: string;
  descriptionError: string;
  documentNo?: string;
}

export interface InvoiceLineCreate {
  description: string;
  code?: string;
  kind: InvoiceLineKind;
  unit: string;
  quantity: number;
  unit_price: number;
  settlement_amount?: number;
  tax_code?: VatTaxCode;
  tax_exemption_code?: string;
}

export interface InvoiceLineResponse {
  id: number;
  line_number: number;
  description: string;
  code: string | null;
  kind: InvoiceLineKind;
  unit: string;
  quantity: string;
  unit_price: string;
  unit_price_base: string;
  settlement_amount: string;
  tax_type: string;
  tax_code: string;
  tax_rate: string;
  tax_exemption_code: string | null;
  tax_exemption_mention: string | null;
  subtotal: string;
  tax_amount: string;
  total: string;
  reference_line_id: number | null;
}

export interface InvoiceCreate {
  owner_id: number;
  appointment_id?: number;
  description?: string;
  items: InvoiceLineCreate[];
  document_type?: "FT" | "FR";
  payment_method?: PaymentMethod;
  due_at?: string;
}

export interface InvoiceUpdate {
  status?: "cancelled";
  description?: string;
  reason?: string;
  payment_method?: PaymentMethod;
  due_at?: string;
  items?: InvoiceLineCreate[];
}

export interface InvoiceCancelRequest {
  reason_code: AgtCancelReason;
  reason: string;
}

export interface CreditNoteCreate {
  reason: string;
  lines: { source_line_id: number; quantity: number }[];
}

export interface ReceiptCreate {
  payment_method: PaymentMethod;
}

export interface InvoiceResponse {
  id: number;
  clinic_id: number;
  owner_id: number;
  appointment_id: number | null;
  amount: string;
  subtotal: string;
  tax_total: string;
  status: InvoiceStatus;
  currency: string;
  description: string | null;
  document_type: InvoiceDocumentType;
  series: string | null;
  sequence_number: number | null;
  document_number: string | null;
  document_status: AgtDocumentStatus;
  cancel_reason: AgtCancelReason | null;
  rejected_document_no: string | null;
  reference_invoice_id: number | null;
  system_entry_date: string | null;
  eac_code: string | null;
  agt_status: AgtStatus;
  agt_errors: AgtError[] | null;
  agt_submitted_at: string | null;
  agt_validated_at: string | null;
  payment_method: PaymentMethod | null;
  issued_at: string | null;
  due_at: string | null;
  paid_at: string | null;
  issuer_name: string | null;
  issuer_nif: string | null;
  issuer_address: string | null;
  issuer_phone: string | null;
  customer_name: string | null;
  customer_nif: string | null;
  customer_country: string;
  customer_address: string | null;
  customer_phone: string | null;
  customer_email: string | null;
  reason: string | null;
  created_at: string;
  items: InvoiceLineResponse[];
}

export interface AgtStatusResponse {
  invoice_id: number;
  document_number: string | null;
  agt_status: AgtStatus;
  agt_errors: AgtError[] | null;
  agt_submitted_at: string | null;
  agt_validated_at: string | null;
  request_id: string | null;
  result_code: string | null;
}
