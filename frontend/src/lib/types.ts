// Shapes returned by the API (backend/app/api/schemas.py). Money arrives as strings.

export type Status =
  | "uploaded"
  | "queued"
  | "ingesting"
  | "extracting"
  | "validating"
  | "indexing"
  | "done"
  | "needs_review"
  | "failed";

export interface InvoiceSummary {
  invoice_index: number;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  total: string | null;
  currency: string | null;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  file_type: string;
  status: Status;
  progress: number;
  error_code: string | null;
  error: string | null;
  page_count: number | null;
  batch_id: string | null;
  uploaded_at: string;
  updated_at: string;
  invoice_count: number;
  error_count: number;
  warning_count: number;
  invoice: InvoiceSummary | null;
}

export interface DocumentList {
  items: DocumentSummary[];
  total: number;
  page: number;
  size: number;
}

export interface HistoryEntry {
  stage: string;
  status: string;
  duration_ms: number | null;
  error: string | null;
  created_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  mime: string | null;
  size_bytes: number | null;
  sha256: string;
  history: HistoryEntry[];
}

export interface Field {
  value: string | null;
  confidence: number;
  evidence: string | null;
  page: number | null;
  note: string | null;
  flags: string[];
  rejected_value: string | null;
}

export interface LineItem {
  line_no: number;
  description: string | null;
  quantity: string | null;
  unit_price: string | null;
  amount: string | null;
}

export interface Issue {
  rule: string;
  severity: "error" | "warning";
  field: string | null;
  message: string;
}

export interface CrossCheck {
  other_document_id: string | null;
  other_filename: string | null;
  result: "match" | "mismatch" | "no_counterpart";
  differences: { field: string; this: string; other: string }[];
}

export interface Invoice {
  extraction_id: number;
  invoice_index: number;
  version: number;
  page_start: number | null;
  page_end: number | null;
  model: string | null;
  needs_review: boolean;
  is_invoice: boolean;
  fields: Record<string, Field>;
  line_items: LineItem[];
  validation_errors: Issue[];
  cross_checks: CrossCheck[];
}

export interface ResultResponse {
  document_id: string;
  status: Status;
  invoice_count: number;
  review_count: number;
  total: number;
  page: number;
  size: number;
  invoices: Invoice[];
}

export interface TextResponse {
  pages: {
    page_no: number;
    sheet_name: string | null;
    method: string;
    ocr_confidence: number | null;
    text: string;
  }[];
  total: number;
}

export interface UploadResponse {
  batch_id: string;
  documents: { id: string; filename: string; status: Status }[];
}

export interface Batch {
  batch_id: string;
  total: number;
  finished: number;
  progress: number;
  done: boolean;
  documents: {
    id: string;
    filename: string;
    status: Status;
    progress: number;
    error_code: string | null;
    error: string | null;
  }[];
}

export interface SearchResponse {
  query: string;
  mode: string;
  results: {
    document_id: string;
    filename: string;
    status: Status;
    page_no: number;
    snippet: string;
    score: number;
    matched: string[];
    invoices: InvoiceSummary[];
  }[];
}
