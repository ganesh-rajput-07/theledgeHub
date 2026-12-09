# Feature map: product vision vs. what is built

_1 Dec 2026. Every feature from [01-ledger-hub-invoice-first-roadmap.md](01-ledger-hub-invoice-first-roadmap.md) and
[02-ledger-hub-document-intelligence.md](02-ledger-hub-document-intelligence.md), checked against the code. Update the
Status column as features ship. Related: [../ROADMAP.md](../ROADMAP.md) (CA-specific plan: Tally, GSTR-2B, installer)._

Status: ✅ built · ◐ partly built · ☐ not built

## Where the vision and our earlier decisions differ (decide before building)

| Topic | Vision documents | What we decided / built | Recommendation |
| --- | --- | --- | --- |
| Extraction engine | "OCR + LLM extraction" as the core | Rules-first, no AI needed; an LLM (BYOK) only fills gaps | Keep rules-first; it matches the "no AI dependence" goal and costs nothing per page. Keep the LLM as one provider behind the provider interface |
| Money storage | `NUMERIC(18,2)`, never floats | Done: typed `invoices` table with `NUMERIC(18,2)`; JSONB `values` stays the reviewer's working copy | ✅ Built (item 7) |
| Pricing | ₹499 / ₹1,499 / ₹2,999 | Research suggested ₹999 / ₹2,499 / ₹4,499 per computer (CA firms, desktop) | Different audiences: test both with real customers |
| Product shape | Web SaaS document platform | Offline desktop app + licence server for CA firms | Same engine serves both; choose the first sales channel from customer interviews |

## Release 1 — reliable invoice processing / core document intelligence

| Feature | Status | Where / note |
| --- | --- | --- |
| Upload PDF, JPG, PNG (+ DOCX, TXT) | ✅ | Documents page; photos become upright PDFs |
| Bulk upload (many files at once) | ✅ | Drag-and-drop of many files |
| File validation | ✅ | Type checked by content, size limit |
| Processing status | ✅ | Queued → Processing → Ready / Failed |
| OCR with page information | ✅ | RapidOCR, positioned lines, skew correction |
| Layout extraction (key-value, tables, regions) | ✅ | `extraction/india/layout.py`, items table reader |
| Document classification (invoice / receipt / PO / unknown) | ☐ | Only the invoice schema exists; the user starts extraction |
| Schema-based extraction | ✅ | `DocumentSchema` (fields as data) |
| Versioned schemas | ◐ | Schema version stored with every extraction run; schemas still defined in code |
| LLM extraction | ◐ | Optional BYOK, fills fields the rules miss |
| Field confidence | ✅ | Stored per field; unsure fields (< 0.8) outlined “Please check” on the review screen |
| Evidence / source references (page, box, snippet) | ✅ | Per field: page, box, printed text and source (page / e-invoice QR / vendor memory / AI / reviewer); click to open the page |
| Side-by-side review | ✅ | PDF left, fields right |
| Editable fields, corrections | ✅ | Every correction in the audit log (old → new) |
| Highlight uncertain values | ✅ | Amber outline + “Please check” |
| Validation: required, GSTIN, arithmetic | ✅ | Plus round-off, GST type/split, item rates, items vs taxable value, date, client GSTIN, large amount, custom rules |
| Quantity × unit price = line amount | ✅ | Every line: qty × rate, less a discount (₹ or %), tax-inclusive amounts accepted. Caught 221/221 one-digit misreads worth ₹2 or more; 0 false alarms on 147 invoices (100 generated, 47 real) |
| Vendor profiles / GSTIN matching | ✅ | Vendors page: every supplier by GSTIN with invoice count, approved total, last invoice and its invoices; vendor memory learns each layout from approvals (real repeat-vendor invoices 86% → 89%); managers can forget a vendor's memory |
| Vendor aliases | ✅ | Every printed name a GSTIN appeared under is listed; a manager can set the name used on future invoices |
| Duplicate detection: invoice identity | ✅ | Vendor GSTIN + invoice number, per organization |
| Duplicate detection: file hash, similarity | ◐ | Same file (SHA-256 of the uploaded bytes, photos included) reported at upload and flagged on extraction, per organization; no similarity matching |
| Export: Excel | ✅ | Approved only, typed cells, line-items sheet, formula-injection safe |
| Export: CSV, JSON, column order, saved templates | ✅ | Export page: Excel, CSV (UTF-8, formula-safe) or JSON; saved column templates per organization (columns, order, own headings; a line-item column gives one row per line) |
| Audit: upload, edit, approve, export | ✅ | Settings → Activity |
| Approve | ✅ | Explicit status transition, blocked by errors |
| Reject | ✅ | With a reason; never exported; editing reopens it |
| Exception queue (failed / suspicious / incomplete) | ✅ | Review filters: All · Needs review · Exceptions (failed, rejected, blocked by an error) · Approved · Rejected |
| Document library: search | ✅ | Hybrid semantic + keyword search |
| Document library: tags, folders, filters, bulk actions | ◐ | Merge/split/rotate tools; no tags or folders |
| Tenant isolation | ✅ | Tested on every route |

## Data model

| Proposed table | Status | Note |
| --- | --- | --- |
| `documents`, `document_chunks` | ✅ | Existing |
| `document_pages` | ◐ | Page count only; layout snapshot on the extraction |
| `document_types`, `extraction_schemas` (versioned) | ☐ | Schemas are code |
| `classification_runs` | ☐ | |
| `extraction_runs` (engine, model, raw output) | ✅ | Every run kept as it came out (engine, model, schema version, values, items, evidence, issues) |
| `extracted_fields` / `invoice_field_values` (raw, normalised, confidence, evidence) | ◐ | `extractions.evidence` JSONB per field (confidence, source, page, box, snippet) |
| `field_evidence` | ◐ | In `extractions.evidence` |
| `review_events` / `approval_events` | ✅ | `extraction_events`: extracted, corrected (old → new), approved, rejected (reason); History panel on the review screen |
| `validation_results` | ◐ | Issues stored as JSON on the extraction |
| `vendors`, `vendor_aliases` | ◐ | Derived from extractions + `vendor_templates` (memory and chosen name) per vendor GSTIN; no separate table |
| `invoices` (typed, NUMERIC money) | ✅ | One row per invoice extraction, rewritten on every run, correction, approval and reject; existing extractions backfilled; vendor totals summed in SQL |
| `invoice_line_items` | ✅ | Typed lines: qty NUMERIC(18,3), rate (18,4), GST % and discount % (5,2), amounts (18,2); HSN indexed |
| `invoice_taxes` | ◐ | CGST/SGST/IGST as NUMERIC columns on `invoices`; no separate table |
| `duplicate_matches` | ◐ | Duplicate key on the extraction + indexed file checksum on the document |
| `export_templates`, `export_jobs` | ◐ | `export_templates` per organization; export is synchronous (no jobs) |
| `document_tags`, `document_entities` | ☐ | |
| `workflow_definitions`, `workflow_runs` | ☐ | |
| `usage_events` | ☐ | |
| `inbox_sources`, `purchase_orders`, `goods_receipts` | ☐ | |

## Release 2 — collaboration / knowledge

| Feature | Status | Note |
| --- | --- | --- |
| Team members, roles | ✅ | Owner / admin / member |
| Multi-stage approval, reviewer assignment | ☐ | |
| Comments, notes, mentions | ☐ | |
| Email inbox | ☐ | |
| Saved export templates | ✅ | Export page; owners/admins edit, everyone uses |
| Vendor history | ✅ | Vendors page lists each supplier's invoices with date, status and total |
| Monthly processing reports, reminders | ☐ | |
| Questions across documents with page citations | ✅ | Research page |
| Summaries, cross-document comparisons, saved searches | ☐ | |
| Entity and vendor recognition | ◐ | Vendor from GSTIN + memory |

## Release 3 — financial operations / workflow automation

| Feature | Status | Note |
| --- | --- | --- |
| Purchase order and goods receipt matching | ☐ | |
| Credit and debit notes | ☐ | |
| Expenses and receipts | ☐ | |
| Vendor price history, purchase analytics | ◐ | Line items stored; no reports |
| Accounting export (Tally) | ☐ | Planned (ROADMAP step C) |
| Recurring vendor / invoice detection | ◐ | Vendor memory recognises repeat vendors |
| Rule-based routing, custom statuses, notifications | ◐ | Custom validation rules only |
| Webhooks, scheduled exports, external API | ◐ | REST API exists; no public docs, API keys or webhooks |

## Release 4 — broad document intelligence

| Feature | Status |
| --- | --- |
| Bank statements, sales invoices, contracts | ☐ |
| Custom document schemas (admin-managed) | ◐ — schemas are data in code; no editor |
| Workflow builder, advanced analytics, enterprise admin | ☐ |
| Provider selection (OCR / LLM / vision behind one interface) | ◐ — rules + optional LLM; no formal provider interface |

## Quality, security and metrics

| Requirement | Status | Note |
| --- | --- | --- |
| Separate classification / extraction / validation metrics | ◐ | Extraction benchmarks: 100% on 100 generated, 78% on 47 real invoices |
| Evidence traceable to source pages | ✅ | Page, box and printed text per field |
| Encrypted API keys | ✅ | |
| Encrypted stored files, retention controls | ☐ | |
| Persistent job queue, retries | ✅ | `INGESTION_MODE=queue` workers |
| Treat document text as untrusted in AI prompts | ◐ | Q&A answers only from sources; needs an explicit prompt-injection review |
| Cost and latency per document | ☐ | |
| Median review time, % corrected, weekly return | ☐ | |

## Recommended order (optimal for the next customers)

Each step builds on the one before and improves accuracy, speed of review or trust. The vision's own milestone:
*"upload 50 invoices, quickly find the wrong extractions, correct, approve and export a reliable spreadsheet."*

| # | Build | Why now | Covers |
| --- | --- | --- | --- |
| 1 | **Field confidence + evidence stored and shown** (page, box, source snippet; uncertain fields highlighted; click a field to see where it came from on the page) | Reviewers check only what's unsure; the single biggest saving in review time; data mostly exists (reader confidence, layout snapshot) | Release 1 confidence, evidence, highlight; `extracted_fields`, `field_evidence` |
| 2 | **Extraction runs + immutable correction history** (re-runs never overwrite; original, correction, approval as events) | Trust and debugging; needed before anything else writes to values | `extraction_runs`, `review_events` |
| 3 | **Reject + exception queue** | Completes the review workflow | Release 1 |
| 4 | **Vendor directory** (from vendor memory: name, GSTIN, invoices, aliases; forget memory) | Makes vendor memory visible and correctable | `vendors`, `vendor_aliases`, vendor history |
| 5 | **Duplicate by file hash** + line check qty × rate = amount | Cheap, catches re-uploads and item misreads | Duplicate detection, validation |
| 6 | **CSV / JSON export + column templates** | Customers' own sheet formats | Export templates |
| 7 | **Typed `invoices` table with NUMERIC money** (keep JSONB for flexible fields) | Correct money storage, fast reports | `invoices`, `invoice_line_items`, `invoice_taxes` |
| 8 | **Classification + receipt and PO schemas** | Second and third document types | Classification, launch scope |
| 9 | Tally export, GSTR-2B (CA path, see ROADMAP) or PO matching (business path) | Decided by the first paying segment | Release 3 |
| 10 | Assignments, comments, email inbox, webhooks | After pilots ask for them | Release 2–3 |

Not before real demand: contracts, bank statements, workflow builder, custom schema editor, rename.
