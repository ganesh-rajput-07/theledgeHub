# Ledger Hub — Document Intelligence Platform

_Source document, saved 1 Dec 2026. It extends [01-ledger-hub-invoice-first-roadmap.md](01-ledger-hub-invoice-first-roadmap.md)
from an invoice product to a document-intelligence platform. Diagrams were converted to Mermaid from the original;
the content is otherwise unchanged. Feature-by-feature status against the code: [FEATURE-MAP.md](FEATURE-MAP.md)._

This changes the product direction substantially.

Previously, Ledger Hub was an invoice-processing product. Now you're choosing a broader document-intelligence
platform: invoices are the first use case, but the underlying product should be able to understand different
business documents, extract structured information, validate it, organise it and make that information useful.

I support this direction, with one condition: **build a reusable document-intelligence engine, but launch with a
narrow set of document workflows.**

Don't try to support every document type on day one. A contract, invoice, bank statement and identity document need
different extraction schemas, validation rules, security controls and user experiences.

## Ledger Hub

**Turn documents into usable knowledge and structured business data.**

Upload, understand, extract, verify, organise, search and act on information from documents.

Document intelligence · Multi-tenant · Schema-driven · AI-assisted · Workflow automation

## 1. Final product positioning

**Ledger Hub should become a document intelligence workspace for businesses and professionals.**

Its core promise:

> Upload any supported business document. Ledger Hub extracts its information, identifies important details, allows
> verification, organises it and makes it searchable and actionable.

This gives you five major capabilities:

1. Document understanding — identify what a document contains.
2. Structured extraction — convert unstructured information into fields and tables.
3. Verification — validate the extracted information and correct mistakes.
4. Knowledge — search documents and ask questions across them.
5. Workflow — route documents to people, approvals, exports and integrations.

Your long-term customers could include distributors, manufacturers, retailers, accounting firms, legal professionals
and service businesses.

But your initial commercial focus should remain business documents, not literally every type of document used by
every person.

## 2. Product architecture: one engine, multiple document applications

The key architectural decision is to separate the generic document engine from document-specific business logic.

1. **Document intake** — Upload · Bulk import · Email · API · Cloud storage
2. **Document intelligence engine** — OCR · Layout analysis · Classification · Extraction · Entity recognition
3. **Document-specific processing** — Invoice rules · Receipt rules · Contract rules · Statement rules · Custom
   schemas
4. **Verification and organisation** — Evidence · Validation · Review · Tags · Approval · Audit
5. **Knowledge and business actions** — Search · AI questions · Exports · Reports · Workflows · Integrations

This is more valuable than building separate OCR pipelines for every feature.

Your existing `theledgeHub` documentation already describes reusable document ingestion, extraction schemas,
approvals, exports, workspaces and AI retrieval. Preserve and extend those capabilities instead of rebuilding them.
_(Source: ganesh-rajput-07/theledgeHub · GitHub)_

### Product modules

| Module | Responsibility |
| --- | --- |
| Document Inbox | Receive and manage files |
| Document Intelligence | OCR, classification and extraction |
| Schema Studio | Define fields and output formats |
| Review Center | Verify and correct extracted data |
| Document Library | Search, filter, tag and organise |
| AI Knowledge Assistant | Ask questions across documents |
| Workflow Automation | Assign, approve and route work |
| Data & Exports | Excel, CSV, JSON and integrations |
| Workspace Administration | Users, roles, usage and security |

## 3. Document types and launch scope

Do not make every document type a separate application. Use reusable processing capabilities with different schemas
and validation rules.

1. **Invoices** _(launch document type)_ — Vendor, invoice number, date, GST, amounts, line items, totals and
   duplicate detection.
2. **Receipts and expense documents** _(launch document type)_ — Merchant, date, expense category, tax, amount,
   payment method and currency.
3. **Purchase orders** _(launch document type)_ — Buyer, supplier, order number, items, quantities, unit prices,
   delivery details and totals.
4. **Bank statements** _(later release)_ — Account metadata, opening and closing balances, transactions, debit and
   credit amounts.
5. **Contracts and agreements** _(later release)_ — Parties, dates, clauses, obligations, renewal dates and key
   terms. Sensitive access controls will be important.

**Launch scope:** invoices, receipts and purchase orders, with custom document schemas available in a controlled
beta. Add bank statements and contracts only after the first three types work reliably.

A generic upload should also be able to store and search an unsupported document without pretending that full
structured extraction is available.

## 4. Product roadmap and feature scope

### Release 1 — Core document intelligence (commercial foundation)

| Feature | Scope |
| --- | --- |
| Multi-format intake | PDF, JPG, JPEG, PNG |
| Bulk upload | Multiple documents in one batch |
| Document classification | Suggest invoice, receipt, purchase order or unknown |
| OCR | Text extraction with page information |
| Layout extraction | Tables, key-value pairs and page regions |
| Schema-based extraction | Structured JSON against a versioned schema |
| Evidence tracking | Source page and bounding box for extracted fields |
| Review interface | Original document alongside extracted information |
| Validation | Type-specific rules and consistency checks |
| Document library | Search, tags, folders and filters |
| Export | Excel, CSV and JSON |
| Audit history | Preserve uploads, corrections and approvals |

The most important part is the combination of extraction, evidence and review. Do not launch a product that simply
returns plausible-looking JSON.

### Release 2 — Knowledge workspace

- Semantic and keyword search.
- Ask questions across a selected group of documents.
- Page-level citations and source previews.
- Document summaries.
- Cross-document comparisons.
- Entity and vendor recognition.
- Saved searches.
- Custom tags and metadata.
- AI-generated reports grounded in source documents.

AI responses must distinguish between information actually present in the documents and information that is missing
or inferred.

### Release 3 — Business workflow automation

- Review assignments.
- Approval workflows.
- Custom statuses.
- Comments and mentions.
- Notifications and reminders.
- Rule-based routing.
- Email document inbox.
- Webhooks.
- Scheduled exports.
- External API integrations.

### Release 4 — Advanced intelligence

- Contract obligation and renewal tracking.
- Bank statement reconciliation.
- Purchase order versus invoice matching.
- Cross-document entity resolution.
- Custom extraction model/provider selection.
- Configurable workflow builder.
- Advanced analytics.
- Multi-workspace enterprise administration.

This is the broad platform vision. It should not all be part of the first commercial release.

## 5. Data model changes

The database should be document-centric, not invoice-centric.

The principle is:

- Every uploaded file is a `document`.
- Every document has a type, or an `unknown` classification.
- A document can have multiple extraction attempts.
- Each extraction uses a versioned schema.
- Each extracted value has evidence and verification status.
- Document-specific information lives in typed records.
- Workflow and AI services operate on the same underlying document.

### Proposed entity relationships

```mermaid
erDiagram
    ORGANIZATION ||--o{ WORKSPACE : owns
    WORKSPACE ||--o{ DOCUMENT : contains
    DOCUMENT ||--o{ DOCUMENT_PAGE : has
    DOCUMENT ||--o{ CLASSIFICATION_RUN : classified_by
    DOCUMENT ||--o{ EXTRACTION_RUN : extracted_by
    DOCUMENT_TYPE ||--o{ EXTRACTION_SCHEMA : defines
    EXTRACTION_SCHEMA ||--o{ EXTRACTION_RUN : used_by
    EXTRACTION_RUN ||--o{ EXTRACTED_RECORD : creates
    EXTRACTED_RECORD ||--o{ EXTRACTED_FIELD : contains
    EXTRACTED_FIELD ||--o{ FIELD_EVIDENCE : supported_by
    DOCUMENT ||--o{ DOCUMENT_TAG : tagged_with
    DOCUMENT ||--o{ DOCUMENT_CHUNK : indexed_as
    EXTRACTED_RECORD ||--o{ REVIEW_EVENT : reviewed_by
    DOCUMENT ||--o{ WORKFLOW_RUN : enters
    WORKFLOW_DEFINITION ||--o{ WORKFLOW_RUN : starts
    WORKSPACE ||--o{ VENDOR : manages
    EXTRACTED_RECORD ||--o| INVOICE : typed_as
    EXTRACTED_RECORD ||--o| RECEIPT : typed_as
    EXTRACTED_RECORD ||--o| PURCHASE_ORDER : typed_as
```

### Recommended database tables

| Table | Purpose | Priority |
| --- | --- | --- |
| `documents` | Common document metadata and status | Existing / audit |
| `document_pages` | Page count, dimensions and OCR metadata | P0 |
| `document_types` | Invoice, receipt, purchase order, etc. | P0 |
| `extraction_schemas` | Versioned field definitions | P0 |
| `classification_runs` | Document type predictions | P0 |
| `extraction_runs` | Provider, model, prompt and output history | P0 |
| `extracted_records` | A structured result from an extraction | P0 |
| `extracted_fields` | Individual field values and status | P0 |
| `field_evidence` | Page, text snippet and bounding box | P0 |
| `validation_results` | Type-specific validation findings | P0 |
| `review_events` | Corrections, approvals and rejection history | P0 |
| `document_tags` | Tags applied to documents | P1 |
| `document_chunks` | Text chunks for retrieval | Existing / audit |
| `document_entities` | Recognised vendors, people, organisations, products | P1 |
| `workflow_definitions` | Configurable workflow rules | P2 |
| `workflow_runs` | Workflow execution history | P2 |
| `export_jobs` | Export requests and generated files | P1 |
| `usage_events` | Processing, storage and AI usage | P1 |

### How to store extracted information

Use a hybrid approach: generic extraction data plus typed business records.

For example:

`extracted_records`

| Column | Example |
| --- | --- |
| `id` | UUID |
| `document_id` | UUID |
| `extraction_run_id` | UUID |
| `schema_id` | UUID |
| `record_type` | `invoice` |
| `payload` | JSONB |
| `status` | `needs_review` |

`extracted_fields`

| Column | Example |
| --- | --- |
| `record_id` | UUID |
| `field_key` | `grand_total` |
| `raw_value` | `"₹ 1,18,000"` |
| `normalised_value` | `118000.00` |
| `data_type` | `decimal` |
| `confidence` | `0.91` |
| `verification_status` | `pending` |

`field_evidence`

| Column | Example |
| --- | --- |
| `field_id` | UUID |
| `page_number` | 1 |
| `source_text` | `"Grand Total 118000.00"` |
| `bounding_box` | JSONB |
| `source_method` | `ocr` |

For invoices, add a dedicated `invoices` table for frequently queried financial data, linked to the generic extracted
record. Later, add `receipts` and `purchase_orders` when those workflows are ready.

This avoids two mistakes:

1. Making every document type fit into a giant invoice-shaped table.
2. Trying to build the whole product using one giant, untyped JSONB column.

### Important schema rules

- Every tenant-owned row must be scoped to its organisation.
- Preserve the original uploaded file and its checksum.
- Keep extraction attempts immutable.
- Version schemas and prompts.
- Store both raw and normalised values.
- Use `NUMERIC` for monetary values.
- Use UTC timestamps.
- Keep document deletion and retention rules explicit.
- Never expose document chunks or evidence across organisations.
- Keep user corrections separate from model-generated values.

For PostgreSQL, use JSONB for flexible payloads, ordinary relational columns for frequently filtered data, and
pgvector for semantic retrieval where appropriate.

## 6. Extraction engine: design for multiple providers

Your extraction service should become an independent subsystem.

```mermaid
flowchart TD
    A[Uploaded document] --> B[File validation]
    B --> C[Preprocessing]
    C --> D[Document classification]
    D --> E[Page and layout analysis]
    E --> F[Extraction provider interface]
    F --> G[Schema normalisation]
    G --> H[Validation engine]
    H --> I[Evidence generation]
    I --> J[Review queue]
    J --> K[Approved structured record]
    K --> L[Search and AI indexing]
    K --> M[Export and workflows]
```

### Provider interface

Keep your current OCR and LLM integrations behind a common interface.

```python
from typing import Protocol


class DocumentProcessor(Protocol):
    async def process(
        self,
        document_id: str,
        schema_version: str,
    ) -> dict:
        ...
```

Implement providers separately:

- `OcrProcessor`
- `VisionProcessor`
- `HybridProcessor`
- `MockProcessor`

The processor should return extraction results and evidence, not decide whether a document is approved.

### Classification and extraction must be separate

For example, an uploaded document might be classified as a purchase invoice with 90% confidence, but the invoice
number could still be wrong.

Store separate confidence and outcomes for:

- Document type.
- Field extraction.
- Table extraction.
- Validation.
- Human verification.

Do not treat one overall confidence score as proof that the whole document is correct.

### Important capability: custom schemas

This is one of the strongest long-term features.

A business could define a document type such as `supplier_onboarding_form` with fields like:

```json
{
  "schema_name": "supplier_onboarding_form",
  "version": 1,
  "fields": [
    {"key": "company_name", "type": "string", "required": true},
    {"key": "gstin", "type": "string", "required": false},
    {"key": "contact_email", "type": "email", "required": false}
  ]
}
```

Ledger Hub should extract according to the schema and provide a review interface automatically.

Do not start with a drag-and-drop schema builder. Start with predefined templates and an admin-managed schema editor.

## 7. API structure

Keep your existing FastAPI backend and versioned API convention.

Organise endpoints by responsibility:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| POST | `/workspaces/{id}/documents` | Upload documents |
| POST | `/workspaces/{id}/documents/bulk` | Bulk upload |
| GET | `/workspaces/{id}/documents` | List and filter documents |
| GET | `/documents/{id}` | Document details |
| GET | `/documents/{id}/preview` | Original file preview |
| POST | `/documents/{id}/classify` | Classify document |
| POST | `/documents/{id}/extract` | Run extraction |
| GET | `/documents/{id}/extractions` | Extraction history |
| GET | `/documents/{id}/records` | Extracted records |
| PATCH | `/records/{id}/fields` | Correct extracted values |
| POST | `/records/{id}/validate` | Run validation |
| POST | `/records/{id}/approve` | Approve record |
| GET | `/documents/{id}/history` | Audit history |
| GET | `/workspaces/{id}/schemas` | List extraction schemas |
| POST | `/workspaces/{id}/schemas` | Create custom schema |
| GET | `/workspaces/{id}/search` | Search documents |
| POST | `/workspaces/{id}/ask` | Ask questions about documents |
| POST | `/workspaces/{id}/exports` | Create export |
| GET | `/exports/{id}` | Get export status |

Use asynchronous background workers for document processing. Don't make a user wait for OCR, LLM extraction and
indexing to finish inside a single HTTP request.

## 8. Implementation roadmap — 90 days

I would not build every feature at once. This is the order I would follow in your existing codebase.

1. **Days 1–14: Architecture and document foundation** _(foundation)_
   - Audit existing database models and APIs.
   - Identify reusable extraction and RAG components.
   - Introduce or improve document types.
   - Introduce versioned extraction schemas.
   - Store classification and extraction runs.
   - Store field-level evidence.
   - Test organisation-level isolation.
2. **Days 15–30: Document intelligence** _(first release milestone)_
   - Improve OCR and preprocessing.
   - Add document classification.
   - Add schema-based extraction.
   - Implement deterministic validation.
   - Build field-level confidence handling.
   - Build side-by-side document review.
   - Create extraction benchmark reports.
3. **Days 31–45: Document library** _(second milestone)_
   - Search and filter.
   - Tags and custom metadata.
   - Document categories.
   - Bulk actions.
   - Excel, CSV and JSON exports.
   - Vendor and entity recognition.
4. **Days 46–60: Knowledge intelligence** _(third milestone)_
   - Improve hybrid retrieval.
   - Page-level citations.
   - AI questions across multiple documents.
   - Source-grounded summaries.
   - Cross-document comparisons.
   - Saved queries and reports.
5. **Days 61–75: Business workflows** _(expansion)_
   - Review assignments.
   - Approval states.
   - Comments and notes.
   - Notifications.
   - Rule-based routing.
   - Workflow execution history.
6. **Days 76–90: Platform capabilities** _(platform milestone)_
   - Email intake.
   - Public API documentation.
   - Webhooks.
   - Custom schema editor.
   - Usage tracking and quotas.
   - Security and performance audit.

## 9. What the first user experience should look like

I would keep the navigation simple and task-oriented.

**Ledger Hub — proposed navigation (workspace)**

| Section | Purpose |
| --- | --- |
| Overview | Recent activity and pending work |
| Documents | Upload, browse and manage |
| Extraction | Processing and extracted fields |
| Review Center | Verify and approve records |
| Knowledge | Search and ask questions |
| Workflows | Assignments and automation |
| Exports | Structured data and reports |
| Settings | Schemas, members and providers |

The primary user journey should be:

1. Upload documents.
2. See their processing status.
3. See automatically suggested document types.
4. Review extracted data.
5. Correct errors and approve.
6. Search, export or ask questions.

Don't make the user understand OCR, RAG, embeddings or LLM providers to use the product.

## 10. Commercialisation strategy for this direction

There is one business risk I want to make clear.

A generic document-intelligence platform is harder to sell than an invoice-processing solution. Businesses don't
normally wake up wanting document intelligence. They want less manual work, better document organisation, faster
data entry or easier access to information.

So keep the underlying platform broad, but sell specific solutions.

| Solution page | Target audience | Customer problem |
| --- | --- | --- |
| Invoice Intelligence | Distributors, retailers, accountants | Manual invoice entry |
| Receipt Intelligence | Small businesses | Expense organisation |
| Purchase Order Intelligence | Manufacturers and distributors | Purchase data processing |
| Contract Intelligence | Service businesses | Finding dates, obligations and terms |
| Document Knowledge Assistant | Professional teams | Finding information across files |

Start by selling Invoice Intelligence and Receipt Intelligence. Use customer interviews to decide which solution
comes next.

### Pricing hypothesis

| Plan | Intended use | Initial price |
| --- | --- | --- |
| Free trial | Test a small number of documents | Free, limited |
| Starter | Individual or small business | ₹499/month |
| Business | Small team and regular processing | ₹1,499/month |
| Professional | Multiple workflows and team members | ₹2,999/month |
| Enterprise | Custom integrations, controls and volume | Custom |

Keep document limits, storage, AI usage and support allowances explicit. BYOK can reduce your model costs, but it
does not remove OCR, storage, processing or support expenses.

## 11. Quality and security requirements

A broad document platform needs stronger safeguards than a simple PDF extractor.

| Area | Requirement |
| --- | --- |
| Accuracy | Separate classification, extraction and validation metrics |
| Evidence | Trace extracted fields to original pages |
| Privacy | Tenant-isolated documents, chunks and search results |
| Security | Encrypt stored files and sensitive API keys |
| Access | Role-based permissions and audit trails |
| Reliability | Persistent job queue, retries and failure handling |
| Retention | Document deletion and retention controls |
| AI safety | Treat document contents as untrusted data, not instructions |
| Costs | Track processing and model cost per document |
| Compliance | Avoid claims of legal, tax or regulatory compliance without verification |

One important addition: documents can contain malicious instructions intended to manipulate an AI assistant. Your AI
must treat uploaded document text as untrusted content and never execute instructions found inside it.

### Release targets

- Critical-field extraction accuracy measured on real documents.
- Zero silent approvals of failed validations.
- Zero cross-tenant data leakage.
- All approved extracted values traceable to source evidence.
- Successful export of approved records.
- Processing cost and latency measured by document type.

## 12. Immediate implementation order

This is the exact order I would give to Codex.

**Implementation tracker (0/10)**

1. **Repository audit** — Inspect existing routes, models, services, migrations, background jobs, RAG and tests.
   Report reusable functionality and gaps. No code changes.
2. **Document type registry** — Create reusable document type and versioned extraction schema support.
3. **Extraction history** — Persist classification runs, extraction runs, raw results, provider metadata and schema
   versions.
4. **Evidence model** — Persist field-level evidence, page numbers, source snippets and bounding boxes.
5. **Generic extracted records** — Introduce typed extraction records and fields, preserving compatibility with
   existing invoice data.
6. **Validation framework** — Create pluggable document-specific validation rules and results.
7. **Review center** — Build editable fields, evidence preview, correction history and explicit approval.
8. **Document library** — Add tags, categories, filters, bulk operations and metadata search.
9. **Knowledge retrieval** — Improve hybrid search and source-grounded multi-document questions.
10. **Export and workflows** — Add reusable export templates, assignments and approval workflow support.

### First Codex instruction

> Work on the existing Ledger Hub repository.
>
> The target product is a multi-tenant document intelligence platform. It should support document ingestion,
> classification, OCR, schema-driven extraction, evidence-backed review, validation, document search, AI knowledge
> retrieval, exports and configurable workflows.
>
> Before changing code:
>
> 1. Inspect the complete existing repository.
> 2. Review all SQLAlchemy models and Alembic migrations.
> 3. Review document ingestion, extraction, OCR and RAG implementations.
> 4. Review API routes, services, background workers and tests.
> 5. Identify existing capabilities that should be reused.
> 6. Identify schema and architecture gaps.
> 7. Prepare a proposed database migration plan.
> 8. Identify backward-compatibility and tenant-isolation risks.
>
> Architecture requirements:
>
> - Preserve the original uploaded document.
> - Support multiple document types through versioned schemas.
> - Keep classification and extraction runs separately versioned.
> - Store raw model output and normalised extracted fields.
> - Store field-level evidence, including page and bounding-box references when available.
> - Maintain immutable correction and approval history.
> - Keep document-specific business data in typed domain models.
> - Use background workers for expensive processing.
> - Enforce organisation-level data isolation.
> - Keep extraction providers replaceable.
> - Treat document content as untrusted input in AI workflows.
>
> Initial supported document types:
>
> - Invoices
> - Receipts
> - Purchase orders
>
> Do not implement contracts, bank statements, generic workflow builders or unrelated features yet.
>
> Do not rebuild existing functionality. First return a clear audit report and implementation plan. Wait for
> approval before modifying the codebase.

## 13. One strategic concern: the name

A broad document-intelligence platform and the name Ledger Hub are not a perfect match.

"Ledger" suggests finance, accounting and bookkeeping. If you intend to serve legal teams, HR, operations, procurement
and other document-heavy businesses, the name could constrain how people perceive the product.

You have two sensible options:

- Keep Ledger Hub and position it as a business document intelligence platform, initially specialising in financial
  and operational documents.
- Choose a broader brand before spending money on marketing, domains and customer acquisition.

I wouldn't rename it today. First validate the product and the market.

## My final verdict

**Build the engine broadly. Sell the solution narrowly.**

Your strongest long-term asset should not be an OCR model or a chatbot. It should be a reusable system that turns
different documents into structured, verified and searchable information.

**The immediate target:** a reliable platform that handles invoices, receipts and purchase orders, with source
evidence and a human-review workflow.

One final point: don't spend 90 days building a platform without users. Start customer demonstrations while building
the first release. Your product roadmap should be influenced by the documents customers actually process, the errors
they encounter and the workflows they are willing to pay to improve.
