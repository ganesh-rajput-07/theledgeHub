# Ledger Hub — final product roadmap (invoice-first)

_Source document, saved 1 Dec 2026. Diagrams were converted to Mermaid from the original; the content is otherwise
unchanged. Companion: [02-ledger-hub-document-intelligence.md](02-ledger-hub-document-intelligence.md). Feature-by-
feature status against the code: [FEATURE-MAP.md](FEATURE-MAP.md)._

Your choices point towards a broad product, but there is one important distinction:

**Everyone can be your eventual audience. Everyone should not be your first customer segment.**

Keep invoice processing as the product's central workflow, then expand around it. That lets Ledger Hub serve
distributors, manufacturers, retailers, service businesses and accounting firms without becoming a collection of
unrelated tools.

My recommended product direction:

## Ledger Hub

**The document-to-business-data workspace**

Receive invoices, extract their information, verify it, organise transactions, collaborate with a team and export
reliable business records.

Invoice-first · Multi-business · Human-verified · AI-assisted

The roadmap below separates the foundation you need now from broader capabilities you can add later. The central rule
is that unverified extraction must never silently become approved financial data.

## 1. Product architecture: one platform, multiple workflows

Your existing `theledgeHub` is already a multi-tenant document knowledge platform with organisations, workspaces,
document ingestion, extraction schemas, approval, Excel export and BYOK AI. That is a useful base; don't rebuild those
capabilities. _(Source: ganesh-rajput-07/theledgeHub · GitHub)_

I would structure the product into four layers:

1. **Document intake** — Upload · Bulk upload · Email inbox · API · Integrations
2. **Document intelligence** — OCR · Classification · Extraction · Vendor recognition · Validation
3. **Business operations** — Review · Approval · Duplicate detection · Reconciliation · Audit history
4. **Business intelligence** — Excel · CSV · Reports · AI assistant · Accounting integrations

The same foundation can eventually support different business workflows:

| Customer type | Future workflow |
| --- | --- |
| Retailers | Purchase and sales invoices |
| Distributors | Supplier invoices and purchase tracking |
| Manufacturers | Invoices, purchase orders and goods receipts |
| Service businesses | Invoices, receipts and expense records |
| Accounting firms | Multi-client document processing |
| Individuals | Receipts and expense organisation |

The platform should be configurable by workspace and document type, but don't build six different applications.

## 2. Final feature scope

I would divide features into four release levels.

### Release 1 — Reliable invoice processing (must ship first)

| Module | Features |
| --- | --- |
| Document inbox | Upload, bulk upload, file validation, processing status |
| Extraction | OCR, LLM extraction, field confidence, source references |
| Review center | Side-by-side preview, editable fields, corrections |
| Validation | Required fields, GST format, arithmetic checks |
| Vendor management | Vendor profiles, aliases, GSTIN matching |
| Duplicate detection | File hash, invoice identity and similarity warnings |
| Export | Excel, CSV, configurable column order |
| Audit | Who uploaded, edited, approved and exported |

This release is the product you should sell.

### Release 2 — Business collaboration (after first pilots)

- Team members and role-based permissions.
- Multi-stage approval.
- Assign invoices to reviewers.
- Comments and internal notes.
- Email invoice inbox.
- Saved export templates.
- Vendor history.
- Monthly processing reports.
- Automated reminders for pending reviews.

### Release 3 — Financial operations

- Purchase order matching.
- Goods receipt note matching.
- Credit and debit notes.
- Expense and receipt management.
- Vendor price history.
- Purchase analytics.
- Accounting-system export integrations.
- Recurring vendor and invoice detection.

### Release 4 — Broad document intelligence

- Bank statement extraction.
- Sales invoice processing.
- Contract and agreement extraction.
- Custom document schemas.
- Workflow builder.
- External API and webhooks.
- AI-assisted business queries.
- Custom automation rules.

This is where the broader platform ambition belongs. It should grow from real customer demand, not speculation.

## 3. Data model changes

This is the most important engineering decision. Your existing repository documents generic `documents`,
`workspaces`, extraction schemas, approvals and exports. The README does not establish whether you already have
dedicated invoice tables, so treat this as a proposed domain model to compare against your current SQLAlchemy models
and migrations—not a command to duplicate existing tables. _(Source: ganesh-rajput-07/theledgeHub · GitHub)_

### Recommended entity relationships

```mermaid
erDiagram
    ORGANIZATION ||--o{ WORKSPACE : owns
    WORKSPACE ||--o{ DOCUMENT : contains
    DOCUMENT ||--o{ EXTRACTION_RUN : processed_by
    DOCUMENT ||--o| INVOICE : represents
    VENDOR ||--o{ INVOICE : issues
    INVOICE ||--o{ INVOICE_LINE_ITEM : contains
    INVOICE ||--o{ INVOICE_TAX : has
    INVOICE ||--o{ REVIEW_EVENT : records
    INVOICE ||--o{ APPROVAL_EVENT : records
    WORKSPACE ||--o{ VENDOR : manages
    WORKSPACE ||--o{ EXPORT_TEMPLATE : configures
    EXPORT_TEMPLATE ||--o{ EXPORT_JOB : requests
    INVOICE ||--o{ DUPLICATE_MATCH : participates_in
    DOCUMENT ||--o{ DOCUMENT_PAGE : contains
```

### Tables I recommend

| Table | Purpose | Priority |
| --- | --- | --- |
| `vendors` | Supplier master records | P0 |
| `vendor_aliases` | Alternate vendor names and identifiers | P1 |
| `invoices` | Normalised invoice header information | P0 |
| `invoice_line_items` | Product/service rows | P1 |
| `invoice_taxes` | Tax breakdowns | P1 |
| `extraction_runs` | Engine, model, prompt version and raw result | P0 |
| `invoice_field_values` | Field value, confidence and evidence | P0 |
| `invoice_review_events` | Corrections and reviewer actions | P0 |
| `duplicate_matches` | Potential duplicate pairs and scores | P1 |
| `approval_events` | Approval decisions and history | P1 |
| `export_templates` | Saved Excel/CSV configurations | P1 |
| `export_jobs` | Generated exports and status | P1 |
| `inbox_sources` | Email/API intake configuration | P2 |
| `purchase_orders` | Purchase order records | P2 |
| `goods_receipts` | Goods receipt records | P2 |

### Important field design

For the `invoices` table:

| Field | Type | Notes |
| --- | --- | --- |
| `id` | UUID | Primary key |
| `organization_id` | UUID | Tenant boundary |
| `workspace_id` | UUID | Workspace boundary |
| `document_id` | UUID | Original document |
| `vendor_id` | UUID, nullable | Linked supplier |
| `invoice_number` | VARCHAR | Preserve original formatting |
| `invoice_date` | DATE, nullable | Normalised date |
| `due_date` | DATE, nullable | Payment due date |
| `currency` | VARCHAR(3) | ISO currency code |
| `taxable_amount` | NUMERIC(18,2) | Never floating point |
| `tax_amount` | NUMERIC(18,2) | Aggregate tax |
| `grand_total` | NUMERIC(18,2) | Invoice total |
| `status` | ENUM | Workflow state |
| `approved_at` | TIMESTAMPTZ | Approval time |
| `created_at` | TIMESTAMPTZ | Creation |
| `updated_at` | TIMESTAMPTZ | Last update |

Add `invoice_type` for purchase invoice, sales invoice, credit note, debit note and other supported types.

For line items, use `description`, `product_code`, `quantity`, `unit`, `unit_price`, `discount_amount`, `tax_rate`,
`tax_amount` and `line_total`.

Use `NUMERIC`, not floating-point types, for financial amounts. Keep original extracted text as well as normalised
values.

### The most important table: `invoice_field_values`

Don't just save the final extracted JSON. Save the evidence behind each value.

| Field | Example |
| --- | --- |
| `field_name` | `grand_total` |
| `raw_value` | `"₹ 1,18,000.00"` |
| `normalised_value` | `118000.00` |
| `confidence` | `0.91` |
| `page_number` | `1` |
| `evidence` | Text snippet or bounding box |
| `source_type` | OCR / vision / manual |
| `is_verified` | `true` |
| `verified_by` | User ID |
| `verified_at` | Timestamp |

This makes it possible to answer the important question: *Why did Ledger Hub extract this value?*

**Do not overwrite extraction history when a user corrects a value.** Save the original extraction, correction and
approval as separate events. That is essential for debugging and customer trust.

### Design rules

1. Put `organization_id` on every tenant-owned business entity.
2. Use foreign keys and tenant-aware constraints.
3. Keep original documents immutable.
4. Version extraction results and schemas.
5. Never treat confidence as proof of correctness.
6. Don't enforce invoice-number uniqueness globally; duplicate detection must be scoped to the organisation and
   vendor, and should allow legitimate cases.
7. Make approval an explicit transition, not simply a boolean field.
8. Preserve the source document and evidence for every important extracted value.

## 4. Extraction and validation architecture

This deserves its own service boundary because you already know extraction quality is not consistently good.

```mermaid
flowchart TD
    A[Upload invoice] --> B[File validation]
    B --> C[PDF and image preprocessing]
    C --> D[Document classification]
    D --> E[OCR and layout extraction]
    E --> F[Extraction engine]
    F --> G[Normalise fields]
    G --> H[Deterministic validation]
    H --> I{Validation outcome}
    I -- Pass --> J[Review queue]
    I -- Warning or failure --> K[Exception queue]
    J --> L[Human verification]
    K --> L
    L --> M[Approved invoice]
    M --> N[Exports and reports]
    M --> O[AI assistant]
```

### Extraction engine interface

Create a common interface so providers can be changed without changing the invoice workflow.

```python
from typing import Protocol


class ExtractionProvider(Protocol):
    async def extract(
        self,
        document_id: str,
        schema: dict,
    ) -> dict:
        ...
```

Possible implementations:

- `OcrLlmProvider`
- `VisionProvider`
- `HybridProvider`
- `MockProvider`

Each result should include:

```json
{
  "provider": "hybrid",
  "model": "configured-model",
  "schema_version": "invoice-v1",
  "fields": {},
  "line_items": [],
  "warnings": [],
  "processing_metadata": {}
}
```

The provider should not approve invoices or decide that financial data is correct. Its job is to extract. Your
deterministic validation service checks calculations and formatting; the human reviewer decides whether the invoice
is approved.

### Critical validation rules

- Grand total should reconcile with taxable amount, taxes, discounts and other charges, allowing a defined rounding
  tolerance.
- GSTIN should be format-checked, not treated as proof of registration validity.
- CGST/SGST/IGST combinations should be checked for inconsistencies.
- Invoice date should be plausible.
- Quantity multiplied by unit price should be checked against line amount.
- Missing values should remain missing, not be invented.
- A low-confidence value should be sent to review.

Do not let a passing arithmetic check imply that the extracted vendor, date or invoice number is correct.

## 5. API changes

Keep your existing `/api/v1` convention. Add invoice-specific endpoints instead of forcing invoice workflows into
generic document endpoints.

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/workspaces/{id}/invoices` | Upload invoice |
| GET | `/workspaces/{id}/invoices` | List invoices with filters |
| GET | `/invoices/{id}` | Invoice details |
| GET | `/invoices/{id}/preview` | Original document preview |
| POST | `/invoices/{id}/extract` | Start extraction |
| GET | `/invoices/{id}/extractions` | Extraction history |
| PATCH | `/invoices/{id}/fields` | Correct extracted fields |
| POST | `/invoices/{id}/validate` | Run validation |
| POST | `/invoices/{id}/approve` | Approve verified invoice |
| POST | `/invoices/{id}/reject` | Reject invoice |
| GET | `/invoices/{id}/history` | Review and audit history |
| GET | `/workspaces/{id}/review-queue` | Pending review |
| GET | `/workspaces/{id}/exceptions` | Failed or suspicious invoices |
| GET | `/workspaces/{id}/vendors` | Vendor directory |
| POST | `/workspaces/{id}/exports` | Create export job |
| GET | `/exports/{id}` | Export status and download |

Use background jobs for OCR, extraction and export generation. Your existing README describes document ingestion and
extraction endpoints, so extend those capabilities rather than introducing a second unrelated document-processing
system. _(Source: ganesh-rajput-07/theledgeHub · GitHub)_

## 6. Implementation order

I would use a 90-day roadmap. You can develop it alongside customer discovery and pilots.

### 90-day development roadmap

1. **Days 1–14: Invoice domain foundation** _(release blocker work)_
   - Audit existing SQLAlchemy models and migrations.
   - Define invoice and vendor schemas.
   - Implement invoice creation linked to existing documents.
   - Store extraction versions and field evidence.
   - Build deterministic financial validation.
   - Write tenant-isolation tests.
2. **Days 15–30: Review and correction experience** _(first customer-ready milestone)_
   - Side-by-side invoice viewer and extracted data.
   - Editable field table.
   - Highlight uncertain values.
   - Add approval and rejection workflows.
   - Add exception queue.
   - Build benchmark evaluation report.
3. **Days 31–45: Vendor and duplicate management** _(second milestone)_
   - Vendor master data.
   - Vendor alias matching.
   - Duplicate detection.
   - Invoice history.
   - Better Excel and CSV exports.
   - Saved export templates.
4. **Days 46–60: Team workflow** _(third milestone)_
   - Reviewer assignments.
   - Role-based permissions.
   - Approval history.
   - Comments and notes.
   - Email notifications.
   - Customer usage reports.
5. **Days 61–75: Business insights** _(expansion)_
   - Vendor-wise purchases.
   - Monthly purchase reports.
   - Tax breakdowns.
   - Product and item price history.
   - AI questions grounded in approved invoices.
6. **Days 76–90: Integration foundation** _(expansion)_
   - Email intake.
   - Webhooks.
   - Public API documentation.
   - Accounting export templates.
   - Purchase order matching prototype.
   - Production security and performance audit.

Don't wait until day 90 to get customers. Begin demonstrations in the first two weeks. If a customer needs a
particular feature, use that evidence to adjust the sequence.

## 7. What to do with DocUMud

I would keep DocUMud as a separate product and repository for now.

Its current documented scope includes PDF OCR, accessibility tagging, reusable templates, bulk document generation,
signing workflows and webhooks. Those are distinct capabilities from Ledger Hub's invoice-processing workflow.
_(Source: ganesh-rajput-07/docUmud · GitHub)_

Eventually, you could offer a shared account and document infrastructure across both products. But don't merge their
databases, workers or user interfaces prematurely.

In particular, don't market DocUMud's current signatures as legally equivalent to certificate-backed digital
signatures or its accessibility output as PDF/UA-compliant. Its own README identifies those limitations.
_(Source: ganesh-rajput-07/docUmud · GitHub)_

## 8. Product quality metrics

These should become part of your dashboard and release criteria.

| Metric | Initial target |
| --- | --- |
| Critical header-field accuracy | ≥95% |
| Grand total and tax accuracy after validation | ≥98% |
| Documents silently approved with errors | 0 |
| Successful processing rate | ≥98% |
| Duplicate detection precision | ≥95% |
| Median review time | Under 60 seconds for straightforward invoices |
| Tenant data leakage | 0 |
| Export correctness | 100% of approved records represented correctly |

These are engineering targets to work towards, not claims about current performance. Measure each metric on a
held-out set of real invoices, not just generated examples.

Also measure:

- Average processing cost per invoice.
- Average time to process an invoice.
- Percentage requiring manual review.
- Percentage requiring corrections.
- Percentage of users who return the following week.
- Number of approved invoices exported per customer.

A product with 85–90% automatic extraction can still be useful if the remaining errors are clearly flagged and
corrections are fast. But you must measure how much work the human review actually saves.

## 9. What the commercial product should eventually sell

Don't price it by the number of AI features. Price it around the business workflow.

| Plan | Intended customer | Proposed price |
| --- | --- | --- |
| Starter | Individual or small business | ₹499/month |
| Business | Small accounts team | ₹1,499/month |
| Professional | Larger team or multiple workflows | ₹2,999/month |
| Enterprise | Multiple workspaces, integrations, custom workflows | Custom |

Treat these as experiments. Set processing limits and account for hosting, storage, OCR, support and provider costs.

## 10. Your immediate development backlog

This is the order I would actually give to Codex. Don't give it a request to build the entire platform in one go.

**Implementation checklist (0/10)**

1. **Audit current models and migrations** — Identify existing document, extraction, approval and export models.
   Produce a gap report; do not change code.
2. **Design invoice domain schema** — Add only missing vendor, invoice, line-item, extraction-run and field-evidence
   entities.
3. **Implement extraction history** — Preserve raw output, provider/model metadata, schema version and processing
   warnings.
4. **Implement validation service** — Add deterministic financial, date, GSTIN and line-item checks.
5. **Implement review workflow** — Create editable field review with source evidence and immutable correction
   history.
6. **Implement exception queue** — Separate failed, suspicious, incomplete and pending-review documents.
7. **Implement duplicate detection** — Use file hash and invoice identity matching with reviewable duplicate
   candidates.
8. **Implement export templates** — Support approved invoice data in configurable Excel and CSV formats.
9. **Add tenant isolation tests** — Test every new endpoint and relationship across organisations.
10. **Run real invoice benchmark** — Compare the new pipeline with the baseline and report field-level metrics.

### One important instruction for Codex

Use this as the opening instruction for the first task:

> You are working on the existing Ledger Hub repository.
>
> Before implementing any feature, inspect the complete existing backend architecture, SQLAlchemy models, Alembic
> migrations, API routes, services, background processing, frontend and tests.
>
> The existing application already supports multi-tenancy, workspaces, document ingestion, extraction schemas,
> extraction approval, Excel export and BYOK AI integration.
>
> Do not rebuild existing functionality.
>
> First produce an implementation audit that identifies:
>
> 1. Existing capabilities that can be reused.
> 2. Missing invoice-specific domain entities.
> 3. Existing models that should be extended.
> 4. Potential data migration risks.
> 5. Tenant isolation and security risks.
> 6. Proposed implementation sequence.
>
> The target product is an invoice-processing workspace with document intake, extraction, evidence-backed review,
> deterministic validation, approval, vendor management and export.
>
> Preserve the original documents and extraction history. Never overwrite verified financial values silently. All new
> tenant-owned records must enforce organisation-level isolation.
>
> Do not modify files until the audit and proposed database migration plan are presented for review.

## My final recommendation

Your broad ambition is reasonable, but the product needs a clear centre of gravity.

**Ledger Hub should own the journey from an incoming business document to a verified, usable business record.**

That is broad enough to grow into a serious platform, but focused enough to build and sell incrementally.

For now, I would make the next milestone very specific: **a business can upload 50 different invoices, quickly
identify the inaccurate extractions, correct them, approve them, and export a reliable spreadsheet.**

If you can make that experience genuinely good, you have something worth taking to customers. Everything else can
grow from there.
