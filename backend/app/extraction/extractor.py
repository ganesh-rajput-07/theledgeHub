"""Schema-driven extraction. The rule-based reader does the work; an LLM, when one is connected, only fills in
fields the rules could not find or are unsure about. Without an LLM everything still works."""

import json
import re
from dataclasses import dataclass

from app.extraction.schema import DocumentSchema, Field, clean_values
from app.extraction.values import gstin_is_valid, parse_amount, parse_date
from app.llm.base import ChatMessage, LLMProvider

MAX_TEXT_CHARS = 12000
TRUST = 0.7  # rule values at or above this confidence are kept even when an LLM says otherwise
_TYPE_HINTS = {
    "date": "as YYYY-MM-DD",
    "amount": "a plain number, no currency symbol or thousands separators",
    "gstin": "the 15-character GSTIN, copied exactly",
}


def build_prompt(schema: DocumentSchema) -> str:
    def describe(spec: Field) -> str:
        notes = ", ".join(n for n in (spec.hint, _TYPE_HINTS.get(spec.type, "")) if n)
        return f"- {spec.key}: {spec.label}" + (f" ({notes})" if notes else "")

    return (
        f"You extract data from an Indian GST {schema.name.lower()}. The text keeps the page layout: cells of a "
        "row are separated by ' | '. Reply with one JSON object and nothing else, with exactly these keys:\n"
        + "\n".join(describe(spec) for spec in schema.fields)
        + "\nUse null for anything not present. Copy values exactly as written; never invent or guess any."
    )


def _clip(text: str) -> str:
    if len(text) <= MAX_TEXT_CHARS:
        return text
    head = int(MAX_TEXT_CHARS * 0.7)
    return text[:head] + "\n...\n" + text[-(MAX_TEXT_CHARS - head) :]  # header at the top, totals at the end


def llm_extract(
    llm: LLMProvider, model: str, schema: DocumentSchema, text: str, max_tokens: int | None = None
) -> dict | None:
    """The model's JSON, or None when the reply isn't a JSON object (a small model's most common failure)."""
    if max_tokens is None:
        from app.core.config import get_settings

        max_tokens = min(get_settings().llm_max_tokens, 4000)  # reasoning models need room to think
    reply = llm.generate(build_prompt(schema), [ChatMessage("user", _clip(text))], model, max_tokens)
    match = re.search(r"\{.*\}", reply.text, re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _usable(spec: Field, value) -> bool:
    if value in (None, ""):
        return False
    if spec.type == "gstin":
        return gstin_is_valid(value)
    if spec.type == "amount":
        return parse_amount(value) is not None
    if spec.type == "date":
        return parse_date(value) is not None
    return True


def merge(schema: DocumentSchema, heuristic: dict, llm: dict | None) -> dict:
    """Simple merge (used by the benchmark): typed fields from the rules when valid, names from the model."""
    llm = llm or {}
    out = {}
    for spec in schema.fields:
        order = (llm, heuristic) if spec.type == "text" else (heuristic, llm)
        out[spec.key] = next((src[spec.key] for src in order if _usable(spec, src.get(spec.key))), None)
        if out[spec.key] is None:  # keep something for the reviewer to correct rather than a blank
            out[spec.key] = next((src[spec.key] for src in order if src.get(spec.key) not in (None, "")), None)
    return out


def needs_help(schema: DocumentSchema, values: dict, confidence: dict) -> bool:
    """True when some field is missing or uncertain, the only case worth an LLM call."""
    return any(
        (spec.required and not _usable(spec, values.get(spec.key)))
        or (values.get(spec.key) not in (None, "") and confidence.get(spec.key, 0) < TRUST)
        for spec in schema.fields
    )


def combine(schema: DocumentSchema, reading, answer: dict | None) -> dict:
    """Confident rule values win; the model fills gaps and replaces unsure values; amounts are re-checked so the
    chosen subtotal, tax and total still add up."""
    values = dict(reading.values) if reading else {}
    confidence = reading.confidence if reading else {}
    answer = answer or {}
    if reading is not None and reading.amounts and answer:
        from app.extraction.india.reader import Candidate, reconcile

        pool = {key: list(cands) for key, cands in reading.amounts.items()}
        for key in pool:
            if (amount := parse_amount(answer.get(key))) is not None:
                pool[key].append(Candidate(abs(amount) if key != "round_off" else amount, 8.0, -1, "llm"))
        rechosen, rechosen_conf = reconcile(pool)
        for key, value in rechosen.items():
            if confidence.get(key, 0) < 0.9 and rechosen_conf[key] >= confidence.get(key, 0):
                values[key], confidence = value, {**confidence, key: rechosen_conf[key]}
    out = {}
    for spec in schema.fields:
        mine, theirs = values.get(spec.key), answer.get(spec.key)
        if _usable(spec, mine) and confidence.get(spec.key, 0) >= TRUST:
            out[spec.key] = mine
        elif _usable(spec, theirs):
            out[spec.key] = theirs
        elif mine not in (None, ""):
            out[spec.key] = mine  # unsure, but better shown to the reviewer than blank
        else:
            out[spec.key] = theirs if theirs not in (None, "") else None
    return out


@dataclass
class Extracted:
    values: dict
    items: list
    evidence: dict  # field -> {confidence, source, page, box, snippet}


def extract_detailed(
    schema: DocumentSchema,
    source,
    llm: LLMProvider | None = None,
    model: str = "",
    hints: dict | None = None,
    template: dict | None = None,
) -> Extracted:
    """Values, line items and per-field evidence (confidence, where it came from, where it is on the page)."""
    from app.extraction.india.evidence import build
    from app.extraction.india.source import Source

    if isinstance(source, str):
        source = Source.from_text(source, hints)
    reading = schema.reader(source) if schema.reader else None
    if reading is not None and template:
        apply_memory(reading, source, template)
    answer = None
    if llm is not None and (reading is None or needs_help(schema, reading.values, reading.confidence)):
        answer = llm_extract(llm, model, schema, source.text)
    values = clean_values(schema, combine(schema, reading, answer))
    ours = clean_values(schema, reading.values) if reading else {}
    theirs = clean_values(schema, answer) if answer else {}
    confidence, sources = {}, {}
    for key, value in values.items():
        if value is None:
            continue
        if reading is not None and ours.get(key) == value:
            confidence[key], sources[key] = reading.confidence.get(key, 0.5), reading.sources.get(key, "rules")
        elif theirs.get(key) == value:
            confidence[key], sources[key] = LLM_TRUST, "llm"
        else:
            confidence[key], sources[key] = 0.5, "rules"
    evidence = build(getattr(source, "layout", None), values, confidence, sources)
    return Extracted(values, list(getattr(reading, "items", []) or []), evidence)


LLM_TRUST = 0.6  # a model's answer that the rules could not confirm: always worth a look


def extract(
    schema: DocumentSchema,
    source,
    llm: LLMProvider | None = None,
    model: str = "",
    hints: dict | None = None,
    template: dict | None = None,
) -> tuple[dict, list]:
    """(values, line items). `source` is a Source (layout + e-invoice QR) or plain text. `template` is this vendor's
    learned memory (from approved invoices); it is applied on top of the rule-based reading."""
    result = extract_detailed(schema, source, llm, model, hints, template)
    return result.values, result.items


MEMORY_TRUST = 0.97  # a value found where this vendor always prints it, confirmed by earlier approvals
MEMORY_WEIGHT = 10.5  # amounts from memory: like a well-labelled amount, still checked by subtotal + tax = total


def apply_memory(reading, source, template: dict) -> None:
    from app.extraction.india import memory
    from app.extraction.india.reader import Candidate, reconcile

    remembered = memory.apply(template, source.layout)
    qr = source.qr or {}
    for field, value in remembered.items():
        if field in memory.AMOUNTS or field in qr:  # the signed QR stays exact; amounts are reconciled below
            continue
        reading.values[field] = memory.coerce(field, value)
        reading.confidence[field] = MEMORY_TRUST
        reading.sources[field] = "memory"
    amounts = {f: v for f, v in remembered.items() if f in memory.AMOUNTS and v is not None}
    if amounts:
        pool = {key: list(cands) for key, cands in reading.amounts.items()}
        for field, value in amounts.items():
            pool.setdefault(field, []).append(Candidate(float(value), MEMORY_WEIGHT, -1, "memory"))
        values, confidence = reconcile(pool)
        for field, value in values.items():
            reading.values[field] = value
            remembered_here = field in amounts and abs(float(amounts[field]) - float(value)) <= 0.01
            reading.confidence[field] = max(confidence[field], MEMORY_TRUST if remembered_here else 0)
            if remembered_here:
                reading.sources[field] = "memory"


def extract_values(
    schema: DocumentSchema, source, llm: LLMProvider | None = None, model: str = "", hints: dict | None = None
) -> dict:
    return extract(schema, source, llm, model, hints)[0]
