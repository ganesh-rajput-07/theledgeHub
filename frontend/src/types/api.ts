// Mirrors the FastAPI response schemas (backend/app/schemas).

export type Role = "owner" | "admin" | "member";

export interface Me {
  id: string;
  email: string;
  full_name: string | null;
  created_at: string;
  organizations: { organization_id: string; organization_name: string; role: Role }[];
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  role: Role;
  created_at: string;
}

export interface Workspace {
  id: string;
  organization_id: string;
  name: string;
  description: string | null;
  created_at: string;
}

export interface Member {
  user_id: string;
  email: string;
  full_name: string | null;
  role: Role;
  created_at: string;
}

export type DocumentStatus = "pending" | "processing" | "completed" | "failed";

export interface DocumentItem {
  id: string;
  filename: string;
  mime_type: string | null;
  file_size: number | null;
  checksum: string | null;
  status: DocumentStatus;
  page_count: number | null;
  embedding_model: string | null;
  origin: DocumentOrigin | null;
  created_at: string;
}

export interface DocumentOrigin {
  operation: "photo" | "merge" | "split" | "extract_pages" | "rotate";
  converted_from?: string;
  sources?: { id: string; filename: string }[];
  pages?: string;
  degrees?: number;
}

export interface CreatedDocument {
  document_id: string;
  filename: string;
  status: DocumentStatus;
  message: string;
}

export interface DocumentStatusInfo {
  document_id: string;
  status: DocumentStatus;
  error_message: string | null;
  chunk_count: number;
}

export type ProviderName = "openai" | "anthropic" | "gemini" | "ollama" | "mock";

export interface Provider {
  id: string;
  provider: ProviderName;
  label: string;
  key_hint: string | null;
  base_url: string | null;
  default_model: string;
  is_active: boolean;
  last_validated_at: string | null;
  created_at: string;
}

export interface Conversation {
  id: string;
  title: string | null;
  provider_credential_id: string | null;
  model: string;
  document_ids: string[];
  created_at: string;
}

export interface Citation {
  citation_id: number;
  chunk_id: string;
  document_id: string;
  filename: string;
  page_number: number | null;
  quoted_text: string;
  score: number | null;
}

export interface ChatMessage {
  message_id: string;
  role: "user" | "assistant";
  content: string;
  status: "completed" | "not_found" | null;
  grounded: boolean | null;
  citations: Citation[];
  model: string | null;
  usage: { input_tokens: number | null; output_tokens: number | null } | null;
  latency_ms: number | null;
  search_query: string | null;
  created_at: string;
}

export interface Answer {
  message_id: string;
  answer: string;
  status: "completed" | "not_found";
  grounded: boolean;
  citations: Citation[];
  model: string | null;
  usage: { input_tokens: number | null; output_tokens: number | null };
  latency_ms: number;
  truncated: boolean;
  search_query: string;
}

export interface AuditEntry {
  id: string;
  action: string;
  user_id: string | null;
  actor_email: string | null;
  target_type: string | null;
  target_id: string | null;
  ip_address: string | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface ExtractionField {
  key: string;
  label: string;
  type: "text" | "date" | "amount" | "gstin";
  required: boolean;
}

export interface ExportColumn {
  key: string;
  label: string;
  type: string;
  level: "document" | "item";
}

export interface ExtractionSchema {
  key: string;
  name: string;
  fields: ExtractionField[];
  export_columns: ExportColumn[];
}

export interface ExportTemplate {
  id: string;
  name: string;
  schema_key: string;
  columns: { key: string; header: string }[];
  created_at: string;
  updated_at: string;
}

export interface ExtractionIssue {
  code: string;
  message: string;
  field: string | null;
  severity: "error" | "warning";
}

export interface LineItem {
  description: string;
  hsn: string | null;
  qty: number | null;
  rate: number | null;
  gst_rate: number | null;
  amount: number;
  discount?: number;
  discount_pct?: number;
}

export interface DocumentUploadResult {
  document_id: string;
  filename: string;
  status: string;
  message: string;
  duplicate_of: { document_id: string; filename: string; workspace_id: string; created_at: string } | null;
}

export interface ExtractionHistory {
  runs: {
    id: string;
    engine: string;
    model: string | null;
    schema_version: string;
    status: string;
    values: Record<string, string | number | null>;
    note: string | null;
    created_at: string;
  }[];
  events: {
    action: "extracted" | "corrected" | "approved" | "rejected";
    user_email: string | null;
    changes: Record<string, { from: string | number | null; to: string | number | null }>;
    note: string | null;
    created_at: string;
  }[];
}

export interface FieldEvidence {
  confidence: number;
  source: "rules" | "qr" | "memory" | "llm" | "manual";
  page?: number;
  box?: [number, number, number, number];
  snippet?: string;
}

export interface Extraction {
  id: string;
  document_id: string;
  filename: string;
  schema_key: string;
  status: "processing" | "needs_review" | "approved" | "rejected" | "failed";
  values: Record<string, string | number | null>;
  line_items?: LineItem[];
  vendor_memory?: number | null;
  evidence?: Record<string, FieldEvidence>;
  issues: ExtractionIssue[];
  model: string | null;
  error_message: string | null;
  reviewed_at: string | null;
  updated_at: string;
}

export type Severity = "error" | "warning";

export interface BuiltinSetting {
  enabled: boolean;
  severity: Severity;
  params: Record<string, number | string | null>;
}

export interface CustomRule {
  id?: string;
  enabled: boolean;
  field: string;
  operator: string;
  value: string | null;
  severity: Severity;
  message: string;
}

export interface RuleConfig {
  builtin: Record<string, BuiltinSetting>;
  custom: CustomRule[];
}

export interface RuleEditor {
  schema_key: string;
  fields: { key: string; label: string; type: "text" | "date" | "amount" | "gstin" }[];
  operators: Record<string, string[]>;
  predefined: {
    key: string;
    label: string;
    description: string;
    params: { key: string; label: string; type: "number" | "gstin" | "date" | "text"; required: boolean }[];
    default_enabled: boolean;
    default_severity: Severity;
  }[];
  config: RuleConfig;
  rechecked: number | null;
}
