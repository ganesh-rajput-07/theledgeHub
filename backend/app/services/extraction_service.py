import logging
import uuid
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.extraction.extractor import extract_detailed
from app.extraction.rules import RuleConfig, check_config, resolve
from app.extraction.schema import SCHEMAS, DocumentSchema, Issue, clean_values, validate
from app.ingestion.extractors import ExtractionError, extract
from app.llm.base import LLMError
from app.llm.factory import build_provider_for_credential
from app.models import (
    Document,
    Extraction,
    ExtractionEvent,
    ExtractionRuleSet,
    ExtractionRun,
    ExtractionStatus,
    ProviderCredential,
    User,
    VendorTemplate,
    Workspace,
)
from app.services import invoice_service

log = logging.getLogger("knowledgehub.extraction")
STALE_AFTER = timedelta(minutes=10)  # a run "processing" longer than this lost its process and may be restarted


class ExtractionBusyError(Exception):
    pass


class ExtractionStateError(Exception):
    """The extraction is not in a state where this action makes sense (still processing, failed...)."""


def get_schema(key: str) -> DocumentSchema | None:
    return SCHEMAS.get(key)


def organization_id(db: Session, document: Document) -> uuid.UUID:
    return db.get(Workspace, document.workspace_id).organization_id


def _sync_invoice(db: Session, extraction: Extraction) -> None:
    """Rewrite the typed invoice row (exact NUMERIC money) from the extraction; call before every commit that
    changes an extraction's values or status."""
    document = db.get(Document, extraction.document_id)
    workspace = db.get(Workspace, document.workspace_id)
    invoice_service.sync(db, extraction, workspace.id, workspace.organization_id)


def start(db: Session, document: Document, schema_key: str) -> Extraction:
    """Create or reset the document's extraction and mark it processing."""
    extraction = db.scalar(select(Extraction).where(Extraction.document_id == document.id))
    if extraction is None:
        extraction = Extraction(document_id=document.id, schema_key=schema_key)
        db.add(extraction)
    elif extraction.status == ExtractionStatus.PROCESSING and (datetime.now(UTC) - extraction.updated_at < STALE_AFTER):
        raise ExtractionBusyError("Extraction is already running for this document")
    extraction.schema_key = schema_key
    extraction.status = ExtractionStatus.PROCESSING
    extraction.values, extraction.issues, extraction.line_items = {}, [], []  # nothing of the last run carries over
    extraction.duplicate_key = extraction.model = extraction.error_message = None
    extraction.reviewed_by = extraction.reviewed_at = None
    _sync_invoice(db, extraction)
    db.commit()
    return extraction


def rule_config(db: Session, workspace_id: uuid.UUID, schema_key: str) -> RuleConfig:
    """The workspace's rules for this document type (defaults when it never changed them)."""
    saved = db.scalar(
        select(ExtractionRuleSet.config).where(
            ExtractionRuleSet.workspace_id == workspace_id, ExtractionRuleSet.schema_key == schema_key
        )
    )
    return resolve(schema_key, saved)


def save_rule_config(db: Session, workspace: Workspace, schema: DocumentSchema, config: RuleConfig, user: User) -> int:
    """Validate and store the rules, then re-check every extraction still awaiting review in the workspace
    (approved ones keep the result they were approved with). Returns how many were re-checked."""
    config = check_config(schema, config)
    row = db.scalar(
        select(ExtractionRuleSet).where(
            ExtractionRuleSet.workspace_id == workspace.id, ExtractionRuleSet.schema_key == schema.key
        )
    )
    if row is None:
        row = ExtractionRuleSet(workspace_id=workspace.id, schema_key=schema.key)
        db.add(row)
    row.config, row.updated_by = config.model_dump(mode="json"), user.id
    db.flush()
    pending = db.scalars(
        select(Extraction)
        .join(Document, Document.id == Extraction.document_id)
        .where(
            Document.workspace_id == workspace.id,
            Extraction.schema_key == schema.key,
            Extraction.status == ExtractionStatus.NEEDS_REVIEW,
        )
    ).all()
    for extraction in pending:
        refresh_issues(db, extraction, schema, workspace.organization_id, config)
    db.commit()
    return len(pending)


def refresh_issues(
    db: Session,
    extraction: Extraction,
    schema: DocumentSchema,
    org_id: uuid.UUID,
    config: RuleConfig | None = None,
) -> None:
    """Re-run validation and the duplicate check with the workspace's rules; call after every change to `values`."""
    document = db.get(Document, extraction.document_id)
    if config is None:
        config = rule_config(db, document.workspace_id, schema.key)
    issues = validate(schema, extraction.values, config, items=extraction.line_items)
    extraction.duplicate_key = schema.duplicate_key(extraction.values)
    duplicate_rule = config.builtin.get("duplicate")
    if duplicate_rule is not None and not duplicate_rule.enabled:
        extraction.issues = [asdict(issue) for issue in issues]
        return
    severity = duplicate_rule.severity if duplicate_rule else "error"
    # Compared with the organization's other extractions: the same vendor GSTIN + invoice number, or else exactly
    # the same file uploaded again (caught even when the invoice number could not be read).
    others = (
        select(Document.filename)
        .select_from(Extraction)
        .join(Document, Document.id == Extraction.document_id)
        .join(Workspace, Workspace.id == Document.workspace_id)
        .where(
            Workspace.organization_id == org_id,
            Extraction.schema_key == extraction.schema_key,
            Extraction.id != extraction.id,
        )
        .order_by(Document.created_at)
        .limit(1)
    )
    if extraction.duplicate_key and (
        twin := db.scalar(others.where(Extraction.duplicate_key == extraction.duplicate_key))
    ):
        issues.append(Issue("duplicate", f"Looks like a duplicate of {twin}", None, severity))
    elif document.checksum and (
        # Only an earlier upload makes this one "uploaded again" (the original is never flagged), and a copy whose
        # extraction failed doesn't count.
        twin := db.scalar(
            others.where(
                Document.checksum == document.checksum,
                Document.id != document.id,
                Extraction.status != ExtractionStatus.FAILED,
                or_(
                    Document.created_at < document.created_at,
                    and_(Document.created_at == document.created_at, Document.id < document.id),
                ),
            )
        )
    ):
        issues.append(Issue("duplicate", f"Same file as {twin}, uploaded again", None, severity))
    extraction.issues = [asdict(issue) for issue in issues]


def _read_source(db: Session, document: Document, schema: DocumentSchema):
    """Positioned text (and the e-invoice QR) for PDFs; plain text for other files. The client's GSTIN from the
    workspace rules tells the reader which party is the buyer."""
    from app.extraction.india.source import Source, from_pdf

    hints = {}
    setting = rule_config(db, document.workspace_id, schema.key).builtin.get("buyer_is_client")
    if setting is not None and setting.params.get("client_gstin"):
        hints["client_gstin"] = str(setting.params["client_gstin"]).strip().upper()
    data = Path(document.storage_path).read_bytes()
    if (document.mime_type or "") == "application/pdf" or data[:5] == b"%PDF-":
        try:
            return from_pdf(data, hints)
        except Exception as exc:
            raise ExtractionError(f"Could not read PDF: {exc}") from exc
    pages = extract(data, document.mime_type or "")
    return Source.from_text("\n".join(page.text for page in pages), hints)


def run(db: Session, extraction_id: uuid.UUID, credential_id: uuid.UUID | None, model: str | None) -> None:
    """Background job: read the document, extract, validate, and hand over for review."""
    extraction = db.get(Extraction, extraction_id)
    document = db.get(Document, extraction.document_id) if extraction else None
    schema = get_schema(extraction.schema_key) if extraction else None
    if extraction is None or document is None or schema is None:
        return
    org_id = organization_id(db, document)
    try:
        source = _read_source(db, document, schema)
        llm, note = None, None
        credential = db.get(ProviderCredential, credential_id) if credential_id else None
        if credential is not None and credential.organization_id == org_id and model:
            llm = build_provider_for_credential(credential)
        try:
            template, samples = _vendor_template(db, org_id, schema, source)
            result = extract_detailed(schema, source, llm, model or "", template=template)
            extraction.vendor_memory = samples
            extraction.model = model if llm else None
        except LLMError as exc:
            note = f"The model could not be used ({exc}); only the rule-based reader ran"
            result = extract_detailed(schema, source, template=template)
        extraction.values, extraction.line_items, extraction.evidence = result.values, result.items, result.evidence
        if schema.key == "invoice":
            from app.extraction.india.memory import snapshot

            extraction.layout = snapshot(source.layout)
        refresh_issues(db, extraction, schema, org_id)
        extraction.status, extraction.error_message = ExtractionStatus.NEEDS_REVIEW, note
    except (ExtractionError, OSError) as exc:
        extraction.status, extraction.error_message = ExtractionStatus.FAILED, str(exc)[:2000]
    except Exception:
        log.exception("Extraction %s crashed", extraction_id)
        db.rollback()
        extraction = db.get(Extraction, extraction_id)
        if extraction is None:
            return
        extraction.status, extraction.error_message = ExtractionStatus.FAILED, "Extraction crashed unexpectedly"
    try:
        _record_run(db, extraction, schema, org_id)
        _sync_invoice(db, extraction)
        db.commit()
    except (StaleDataError, IntegrityError):  # the document was deleted while this ran
        db.rollback()
    except Exception:
        # Never leave the extraction "processing" because saving its result failed: record the failure instead.
        log.exception("Saving extraction %s failed", extraction_id)
        db.rollback()
        extraction = db.get(Extraction, extraction_id)
        if extraction is not None:
            extraction.status, extraction.error_message = ExtractionStatus.FAILED, "The result could not be saved"
            try:
                db.commit()
            except (StaleDataError, IntegrityError):
                db.rollback()


def _record_run(db: Session, extraction: Extraction, schema: DocumentSchema, org_id: uuid.UUID) -> None:
    """Keep this attempt exactly as it came out; later runs and corrections never change it."""
    engine = "rules"
    if extraction.vendor_memory:
        engine += "+memory"
    if extraction.model:
        engine += "+llm"
    db.add(
        ExtractionRun(
            extraction_id=extraction.id,
            organization_id=org_id,
            engine=engine,
            model=extraction.model,
            schema_key=schema.key,
            schema_version=schema.version,
            status=extraction.status,
            values=dict(extraction.values or {}),
            line_items=list(extraction.line_items or []),
            evidence=dict(extraction.evidence or {}),
            issues=list(extraction.issues or []),
            note=extraction.error_message,
        )
    )
    db.add(
        ExtractionEvent(
            extraction_id=extraction.id,
            organization_id=org_id,
            action="extracted",
            note=f"{engine} ({schema.key} v{schema.version})",
        )
    )


def record_event(
    db: Session,
    extraction: Extraction,
    action: str,
    user: User | None,
    *,
    changes: dict | None = None,
    note: str | None = None,
) -> None:
    document = db.get(Document, extraction.document_id)
    db.add(
        ExtractionEvent(
            extraction_id=extraction.id,
            organization_id=organization_id(db, document),
            user_id=user.id if user else None,
            action=action,
            changes=changes or {},
            note=note,
        )
    )


def history(db: Session, extraction: Extraction) -> tuple[list[ExtractionRun], list[ExtractionEvent]]:
    runs = db.scalars(
        select(ExtractionRun)
        .where(ExtractionRun.extraction_id == extraction.id)
        .order_by(ExtractionRun.created_at.desc())
    ).all()
    events = db.scalars(
        select(ExtractionEvent)
        .where(ExtractionEvent.extraction_id == extraction.id)
        .order_by(ExtractionEvent.created_at.desc(), ExtractionEvent.id)
    ).all()
    return list(runs), list(events)


def update_values(
    db: Session, extraction: Extraction, document: Document, patch: dict, user: User | None = None
) -> None:
    """Reviewer corrections. An approved or rejected extraction goes back to review once edited."""
    _require_reviewable(extraction)
    schema = get_schema(extraction.schema_key)
    before = dict(extraction.values)
    extraction.values = clean_values(schema, {**extraction.values, **patch})
    evidence = dict(extraction.evidence or {})
    for key, value in extraction.values.items():
        if value != before.get(key):  # a reviewer's value is certain; the page location no longer applies
            evidence[key] = {"confidence": 1.0, "source": "manual"}
    extraction.evidence = evidence
    changes = {k: {"from": before.get(k), "to": v} for k, v in extraction.values.items() if v != before.get(k)}
    if changes:
        record_event(db, extraction, "corrected", user, changes=changes)
    extraction.status = ExtractionStatus.NEEDS_REVIEW
    extraction.reviewed_by = extraction.reviewed_at = None
    refresh_issues(db, extraction, schema, organization_id(db, document))
    _sync_invoice(db, extraction)
    db.commit()


def approve(db: Session, extraction: Extraction, user: User) -> None:
    _require_reviewable(extraction)
    errors = [i for i in extraction.issues if i["severity"] == "error"]
    if errors:
        raise ExtractionStateError(f"Fix {len(errors)} problem(s) before approving: {errors[0]['message']}")
    extraction.status = ExtractionStatus.APPROVED
    extraction.reviewed_by, extraction.reviewed_at = user.id, datetime.now(UTC)
    learn_vendor(db, extraction)
    record_event(db, extraction, "approved", user)
    _sync_invoice(db, extraction)
    db.commit()


def reject(db: Session, extraction: Extraction, user: User, reason: str) -> None:
    """Not a usable record (wrong document, illegible, not this client's): kept, never exported. Editing reopens it."""
    _require_reviewable(extraction)
    if not reason.strip():
        raise ExtractionStateError("Give a reason for rejecting (it is kept in the history)")
    extraction.status = ExtractionStatus.REJECTED
    extraction.reviewed_by, extraction.reviewed_at = user.id, datetime.now(UTC)
    record_event(db, extraction, "rejected", user, note=reason.strip()[:500])
    _sync_invoice(db, extraction)
    db.commit()


def is_exception(extraction: Extraction) -> bool:
    """Needs attention beyond a normal check: failed, rejected, or blocked by an error."""
    return extraction.status in (ExtractionStatus.FAILED, ExtractionStatus.REJECTED) or (
        extraction.status == ExtractionStatus.NEEDS_REVIEW
        and any(i.get("severity") == "error" for i in extraction.issues or [])
    )


def _vendor_template(db: Session, org_id: uuid.UUID, schema: DocumentSchema, source) -> tuple[dict | None, int | None]:
    """This organization's learned template for the vendor of this document, found by any GSTIN printed on it
    (the client's own GSTIN, which appears on every bill, is skipped)."""
    if schema.key != "invoice":
        return None, None
    from app.extraction.india.memory import gstins_in

    gstins = gstins_in(source.layout) | (
        {source.qr["vendor_gstin"]} if (source.qr or {}).get("vendor_gstin") else set()
    )
    gstins.discard(str(source.hints.get("client_gstin") or ""))
    if not gstins:
        return None, None
    rows = db.scalars(
        select(VendorTemplate).where(
            VendorTemplate.organization_id == org_id,
            VendorTemplate.schema_key == schema.key,
            VendorTemplate.vendor_gstin.in_(gstins),
        )
    ).all()
    if not rows:
        return None, None
    best = max(rows, key=lambda row: int(row.template.get("samples", 1)))
    return best.template, int(best.template.get("samples", 1))


def learn_vendor(db: Session, extraction: Extraction) -> None:
    """Approval teaches vendor memory: where this vendor prints each confirmed value."""
    from app.extraction.india.memory import learn, merge, restore
    from app.extraction.values import gstin_is_valid

    gstin = str(extraction.values.get("vendor_gstin") or "").upper()
    if extraction.schema_key != "invoice" or not extraction.layout or not gstin_is_valid(gstin):
        return
    document = db.get(Document, extraction.document_id)
    org_id = organization_id(db, document)
    row = db.scalar(
        select(VendorTemplate).where(
            VendorTemplate.organization_id == org_id,
            VendorTemplate.schema_key == extraction.schema_key,
            VendorTemplate.vendor_gstin == gstin,
        )
    )
    learned = learn(restore(extraction.layout), extraction.values)
    if row is None:
        db.add(
            VendorTemplate(
                organization_id=org_id,
                schema_key=extraction.schema_key,
                vendor_gstin=gstin,
                template=merge(None, learned),
            )
        )
    else:
        row.template = merge(row.template, learned)


def _require_reviewable(extraction: Extraction) -> None:
    if extraction.status not in (ExtractionStatus.NEEDS_REVIEW, ExtractionStatus.APPROVED, ExtractionStatus.REJECTED):
        raise ExtractionStateError(f"Extraction is {extraction.status}; wait for it to finish or run it again")
