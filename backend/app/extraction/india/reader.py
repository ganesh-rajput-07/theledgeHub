"""Rule-based reader for Indian GST invoices. No AI: layout + label wordings + arithmetic cross-checks.

How each field is found:
- Labels in many wordings (see labels.py); the value is in the same cell, the next cell to the right, or the
  cell below in the same column (grid layouts such as Tally's "Invoice No. / Dated" boxes).
- Parties come from sections ("Buyer (Bill to)", "Consignee (Ship to)", "Details of Receiver"...), column-aware,
  so side-by-side Bill-to / Ship-to blocks are told apart. GSTINs get their role from the section they sit in.
- The supplier's name is cross-checked with the "for <NAME> ... Authorised Signatory" line most invoices carry.
- Amounts: every labelled amount is a candidate (also column totals of tax summary tables and the amount in
  words); the combination where subtotal + tax (+ round-off) = total wins.
- The signed e-invoice QR, when present, gives exact GSTINs, number, date, total and IRN.
Every value comes with a confidence (0-1) so the merger and the reviewer know what to trust.
"""

import re
from dataclasses import dataclass, field
from itertools import product

from app.extraction.india import labels
from app.extraction.india.layout import Cell, Layout
from app.extraction.india.source import Source
from app.extraction.values import (
    GSTIN_PATTERN,
    find_dates,
    gstin_is_valid,
    normalize,
    parse_date,
    place_label,
    repair_gstin,
    state_code,
    words_to_amount,
)

AMOUNT_FIELDS = ("subtotal", "tax_total", "total", "cgst", "sgst", "igst", "cess", "round_off")


@dataclass
class Candidate:
    value: object
    weight: float
    row: int = -1
    source: str = "rules"


@dataclass
class Reading:
    values: dict = field(default_factory=dict)
    confidence: dict = field(default_factory=dict)
    amounts: dict = field(default_factory=dict)  # field -> [Candidate], kept for re-reconciling with other sources
    items: list = field(default_factory=list)  # line items: description, hsn, qty, rate, gst_rate, amount
    sources: dict = field(default_factory=dict)  # field -> "rules" | "qr" | "memory" (where the value came from)


# ---------------------------------------------------------------- small helpers

_NUMBER = re.compile(
    r"(?<![\w/.,])(\d{1,3}(?:,\d{2})*,\d{3}(?:\.\d{1,3})?|\d{1,3}(?:,\d{3})+(?:\.\d{1,3})?|\d+\.\d{1,3}|\d+)"
    r"(?:\s*/-)?(?![\w/]|\.\d|,\d|\s*%|\s*per\b|\s*(?i:pcs|nos?|kgs?|mtrs?|units?|ltrs?|sets?|bags?|boxes|qty|sqft|sq\.?\s*ft)\b)"
)


def amounts_in(text: str) -> list[float]:
    """Amounts in reading order; percentages, dates and numbers glued to words are skipped."""
    text = re.sub(r"(?i)(\brs\.?|\binr|₹)(?=\d)", r"\1 ", text)  # "Rs.19,98,194.78"
    text = re.sub(r"(\d[.,]\d{2})(?=\d{1,3},\d)", r"\1 ", text)  # OCR glued two amounts: "50,583.451,01,166.90"
    masked = text
    for _iso, start, end in find_dates(text):
        masked = masked[:start] + " " * (end - start) + masked[end:]
    out = []
    for match in _NUMBER.finditer(masked):
        value = float(match.group(1).replace(",", ""))
        before = masked[max(0, match.start() - 4) : match.start()].replace(" ", "")
        if before.endswith("@"):
            continue  # "@ 18" is a rate
        if before.endswith(("-", "(-)", "(")) and not before.endswith("(-)(") and value:
            value = -value
        out.append(round(value, 2))
    return out


_HEADINGS = re.compile(
    r"^[\W\d_]*(?:tax|gst|retail|cash|credit|debit|proforma|commercial|sales|export|e[\s-]?)?\s*"
    r"(?:invoice|bill|memo|challan|note|receipt|estimate|quotation)(?:\s*(?:cum|-)\s*\w+)?\s*"
    r"(?:\(?\s*(?:original|duplicate|triplicate|extra copy)[\w\s]*\)?)?[\W_]*$|"
    r"^[\W_]*(?:original|duplicate|triplicate)\b.*(?:recipient|transporter|supplier|buyer|copy)[\W_]*$|"
    r"^[\W_]*(?:bill of supply|tax invoice|e-?invoice|gst invoice|invoice)[\W_]*$",
    re.I,
)
_RELIGIOUS = re.compile(
    r"(?:\|\||॥|^\s*(?:shree|shri|sri|om|jai|jay)\b.*\b(?:namah|namaha|ganeshay|ganeshaya|krupa|kripa|"
    r"prasad|ji|devi|mata|bapa|bapu|ram|krishna|mahavir|ambe|swami|sai|kuldevi|laxmi|lakshmi|ganesh)\b\W*$|"
    r"^\W*(?:om|ॐ)\W*$)",
    re.I,
)
_NOT_A_NAME = re.compile(
    r"@|www\.|https?:|\.com\b|\.in\b|\b(?:ph|phone|tel|telephone|mob|mobile|cell|fax|e-?mail|email|website|"
    r"cin|pan|gstin|gst\s*no|state\s*(?:name|code)|code\s*:|pin(?:code)?|contact|irn|ack|e-?way|"
    r"original|duplicate|triplicate|page\s*\d|subject to|jurisdiction|declaration|terms|bank|ifsc|"
    r"a/?c\s*no|account|manufacturers?\s+(?:of|&)|mfg\.?|mfrs|dealers?\s+in|deals?\s+in|suppliers?\s+of|"
    r"traders?\s+of|specialist|stockists?|distributors?\s+of|hsn|sac|description|particulars|quantity|qty|rate|"
    r"amount|total|signature|signatory|seal|stamp|computer generated|thank)\b",
    re.I,
)
_ADDRESS = re.compile(
    r"\b(?:road|rd\.?|street|st\.|marg|nagar|plot|floor|flr|near|opp\.?|opposite|gidc|estate|complex|market|"
    r"dist\.?|district|taluka|tal\.?|village|vill|sector|phase|building|bldg|tower|shop|office|unit|block|"
    r"lane|chowk|bazar|bazaar|society|soc\.?|park|area|colony|highway|cross|main|behind|beside|ward|post|"
    r"city|nr\.?|no\.?\s*\d)\b|\b\d{6}\b|\b\d{3}\s\d{3}\b",
    re.I,
)
_COMPANY = re.compile(
    r"\b(?:pvt|private|ltd|limited|llp|traders?|trading|enterprises?|industries|industry|co\.?|company|"
    r"corporation|corp|agency|agencies|associates|exports?|imports?|impex|mills?|textiles?|fabrics?|steels?|"
    r"chemicals?|pharma|pharmaceuticals|stores?|mart|electricals?|electronics|services|solutions|logistics|"
    r"motors|engineering|engineers|works|brothers|bros|sons|group|international|udyog|prints?|creations|"
    r"garments|tex|silk|synthetics?|polymers?|plastics?|packaging|papers?|foods?|hardware|suppliers?|"
    r"distributors?|marketing|infotech|technologies|tech|systems|consultants?|labs?|centre|center|house|"
    r"emporium|collections?|fashions?|overseas|ventures|projects|constructions?|builders|automobiles|"
    r"medicals?|pharmacy|clinic|hospital|transport|transports|carriers|roadways|cargo|movers)\b|&",
    re.I,
)
_NAME_PREFIX = re.compile(r"^\s*(?:m\s*/\s*s\.?|messrs\.?|m/s|name\s*[:\-]|to\s*[:,\-]?\s+(?=\S))\s*", re.I)
_TABLE_HEADER = re.compile(
    r"^\W*(?:s\.?\s*no|sl\.?\s*no|sr\.?\s*no|#|description|particulars|item|hsn|sac|qty|quantity|rate|"
    r"description of goods|product|goods|services|unit)\b",
    re.I,
)


def _clean_name(text: str) -> str:
    text = _NAME_PREFIX.sub("", text).strip(" ,:;-|")
    return re.sub(r"\s+", " ", text)


def _name_like(text: str) -> bool:
    text = _clean_name(text)
    letters = sum(ch.isalpha() for ch in text)
    if letters < 3 or letters < len(text) * 0.5 or len(text) > 90:
        return False
    if _HEADINGS.match(text) or _RELIGIOUS.search(text) or _NOT_A_NAME.search(text):
        return False
    if ":" in text and not _NAME_PREFIX.match(text):
        return False
    if re.match(r"^\s*(?:[A-Za-z]{1,2}\s*-\s*)?\d+\s*[,/-]", text):  # "72, Gurugram", "D-64, Spaze": address lines
        return False
    if re.search(r"\bcode\b|\bs\.?\s*a\.?\s*c\b|\bh\.?\s*s\.?\s*n\b", text, re.I):  # "S.A.C Code", "HSN"
        return False
    return not labels.is_any_label(text)


# ---------------------------------------------------------------- navigation in the layout


class Page:
    def __init__(self, layout: Layout):
        self.layout = layout
        self.rows = layout.rows

    def right_of(self, r: int, c: int) -> list[Cell]:
        return self.rows[r].cells[c + 1 :]

    def below(self, r: int, cell: Cell, depth: int = 3) -> list[Cell]:
        """Cells under `cell` in the same column, nearest first (same page only)."""
        out = []
        for row in self.rows[r + 1 : r + 1 + depth]:
            if row.page != cell.page:
                break
            out += [c for c in row.cells if c.overlaps_x(cell, 6) and abs(c.x0 - cell.x0) < 120]
        return out

    def value_text(self, r: int, c: int, hit: labels.Hit, accept) -> tuple[str | None, float]:
        """The label's value: same cell, else right, else below. Returns (text, weight penalty)."""
        if hit.rest and accept(hit.rest):
            return hit.rest, 0.0
        for cell in self.right_of(r, c)[:2]:
            if labels.is_any_label(cell.text):
                break
            if accept(cell.text):
                return cell.text, 0.3
        for cell in self.below(r, self.rows[r].cells[c]):
            if labels.is_any_label(cell.text):
                continue
            if accept(cell.text):
                return cell.text, 0.6
        return None, 0.0


# ---------------------------------------------------------------- invoice number and date

_NUMBER_STOP = re.compile(r"\s+(?:dt\.?|dated|date|&|and)\b.*$|\s{2,}.*$", re.I)


def _clean_invoice_number(text: str) -> str | None:
    # "Invoice No. & Date: SG/12 dt. 12-04-2024": the label continues with "& Date"
    text = re.sub(r"^\s*(?:&|and|/)\s*(?:date|dt|dated)\.?\s*[:\-]?\s*", "", text.strip(), flags=re.I)
    text = _NUMBER_STOP.sub("", text)
    text = re.sub(r"\s*([/\-_.])\s*", r"\1", text).strip(" :#.,;|")
    text = text.split()[0] if text.split() else ""
    text = text.strip(" :#.,;|()")
    if not text or len(text) > 30 or not re.search(r"\d", text):
        return None
    if not re.fullmatch(r"[A-Za-z0-9/\-_.]+", text):
        return None
    if parse_date(text) or gstin_is_valid(text) or re.fullmatch(r"\d{1,3}(?:,\d{2,3})+\.\d{2}", text):
        return None
    if re.fullmatch(r"\d+\.\d+", text):  # "1.1": a decimal number, not an invoice number
        return None
    return text


def _invoice_number(page: Page) -> list[Candidate]:
    found = []
    for r, row in enumerate(page.rows):
        for c, cell in enumerate(row.cells):
            hit = labels.find("invoice_number", cell.text)
            if hit is None:
                continue
            if hit.weight < 5 and not hit.rest:
                continue  # a bare 'No.' (a table's 'S. No.' heading) names no invoice number
            text, penalty = page.value_text(r, c, hit, lambda t: _clean_invoice_number(t) is not None)
            if text:
                top = 0.5 if row.page == 0 and page.layout.relative_y(row) < 0.5 else 0.0
                found.append(Candidate(_clean_invoice_number(text), hit.weight - penalty + top, r))
    return found


def _invoice_date(page: Page) -> list[Candidate]:
    found = []
    for r, row in enumerate(page.rows):
        for c, cell in enumerate(row.cells):
            hit = labels.find("invoice_date", cell.text)
            number_hit = labels.find("invoice_number", cell.text)
            if hit is None and number_hit is not None and find_dates(number_hit.rest):
                # "Invoice No. & Date: SG/12 dt. 12-04-2024"
                found.append(Candidate(find_dates(number_hit.rest)[0][0], 9.0, r))
                continue
            if hit is None:
                continue
            text, penalty = page.value_text(r, c, hit, lambda t: bool(find_dates(t)))
            if text:
                found.append(Candidate(find_dates(text)[0][0], hit.weight - penalty, r))
    if not found:  # no label at all: the first date near the top of the first page
        for r, row in enumerate(page.rows):
            if row.page == 0 and page.layout.relative_y(row) < 0.4:
                for cell in row.cells:
                    if (dates := find_dates(cell.text)) and not re.search(r"ack|due|order|e-?way", cell.text, re.I):
                        return [Candidate(dates[0][0], 3.0, r)]
    return found


# ---------------------------------------------------------------- parties and GSTINs


@dataclass
class Section:
    role: str  # buyer | consignee | seller
    row: int
    cell: Cell
    rest: str
    cells: list[Cell] = field(default_factory=list)
    rows: list[int] = field(default_factory=list)


_HEADER_REJECT = re.compile(
    r"^(?:'?s\b|\u2019s\b)|\border\b|\bref|\bno\b|\bdate|\bgstin|\bpan\b|\bcontact|\bmobile|"
    r"\bphone|\bcode\b|\bid\b|\bsignature|\bcopy\b|\bseal",
    re.I,
)


def _sections(page: Page) -> list[Section]:
    sections = []
    for r, row in enumerate(page.rows):
        for cell in row.cells:
            for role in ("consignee", "buyer", "seller"):
                hit = labels.find(role, cell.text, anywhere=False)
                if hit is None or hit.weight < 8:
                    continue
                rest = hit.rest
                if rest and (_HEADER_REJECT.search(rest) or not re.search(r"[A-Za-z]", rest)):
                    continue
                if role == "buyer" and hit.weight < 10 and len(cell.text) > 40:
                    continue  # a sentence that happens to start with "Customer ..."
                sections.append(Section(role, r, cell, rest))
                break
    for section in sections:
        others = [s for s in sections if s is not section and s.cell.page == section.cell.page]
        right = min(
            (s.cell.x0 for s in others if abs(s.row - section.row) <= 2 and s.cell.x0 > section.cell.x0 + 20),
            default=10_000,
        )
        left = section.cell.x0 - 15
        for r in range(section.row + 1, min(len(page.rows), section.row + 14)):
            row = page.rows[r]
            if row.page != section.cell.page:
                break
            in_column = [c for c in row.cells if left <= c.x0 < right]
            if any(s.row == r and left <= s.cell.x0 < right for s in others):
                break
            if any(_TABLE_HEADER.match(c.text) for c in in_column) or any(
                labels.find(f, c.text) for c in in_column for f in ("total", "subtotal", "words")
            ):
                break
            section.cells += in_column
            section.rows += [r] * len(in_column)
    return sections


def _gstins_in(text: str) -> list[str]:
    """GSTINs in a cell, OCR slips repaired. A GSTIN-shaped value that fails its check digit is kept as printed,
    so the reviewer sees it flagged instead of a blank."""
    out = []
    hit = labels.find("gstin", text)
    if hit and hit.rest:
        compact = re.sub(r"[\s\-.]", "", hit.rest)[:15].upper()
        fixed = repair_gstin(compact) or (compact if re.fullmatch(GSTIN_PATTERN, compact) else None)
        if fixed is None and len(compact) == 15 and re.fullmatch(r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]", compact[:12]):
            fixed = compact  # one character unreadable: shown as read, flagged by the GSTIN check for the reviewer
        if fixed:
            out.append(fixed)
    for token in re.findall(r"(?<![A-Za-z0-9])[0-9A-Za-z|]{15}(?![A-Za-z0-9])", text):
        if sum(ch.isdigit() for ch in token) < 4:
            continue
        fixed = repair_gstin(token) or (token.upper() if re.fullmatch(GSTIN_PATTERN, token.upper()) else None)
        if fixed and fixed not in out:
            out.append(fixed)
    return out


_ROLE_WORDS = {
    "buyer": re.compile(r"buyer|recipient|receiver|customer|bill(?:ed)?\s*to|purchaser|party|client", re.I),
    "consignee": re.compile(r"consignee|ship(?:ped)?\s*to|deliver", re.I),
    "vendor": re.compile(r"supplier|seller|vendor|our\s+gst|sold\s*by|consignor", re.I),
}


def _parties(page: Page, hints: dict) -> tuple[dict, dict]:
    sections = _sections(page)
    first_party_row = min((s.row for s in sections if s.role in ("buyer", "consignee")), default=len(page.rows))
    client = str(hints.get("client_gstin") or "").upper()

    occurrences = []  # (gstin, role, row)
    for r, row in enumerate(page.rows):
        for c, cell in enumerate(row.cells):
            for gstin in _gstins_in(cell.text):
                context = " ".join(x.text for x in row.cells[: c + 1])
                role = None
                if client and gstin == client:
                    role = "buyer"
                for name, pattern in _ROLE_WORDS.items():
                    if role is None and pattern.search(context.split(gstin)[0] if gstin in context else context):
                        role = name
                if role is None:
                    holders = [s for s in sections if any(x is cell for x in s.cells)]
                    if holders:
                        role = {"seller": "vendor"}.get(holders[-1].role, holders[-1].role)
                if role is None and r < first_party_row:
                    role = "vendor"
                occurrences.append((gstin, role, r))

    values, confidence = {}, {}
    by_role = {role: [g for g, rr, _ in occurrences if rr == role] for role in ("vendor", "buyer", "consignee", None)}
    vendor = (by_role["vendor"] or [g for g, rr, _ in occurrences if rr is None and g != client] or [None])[0]
    buyer_pool = by_role["buyer"] or by_role["consignee"] or [g for g, rr, _ in occurrences if rr is None]
    buyer = next((g for g in buyer_pool if g != vendor), None)
    if vendor is None and buyer is None and occurrences:
        vendor = occurrences[0][0]
    if vendor:
        values["vendor_gstin"] = vendor
        confidence["vendor_gstin"] = (0.85 if by_role["vendor"] else 0.6) if gstin_is_valid(vendor) else 0.5
    if buyer:
        values["buyer_gstin"] = buyer
        confidence["buyer_gstin"] = (
            (0.85 if by_role["buyer"] or (client and buyer == client) else 0.6) if gstin_is_valid(buyer) else 0.5
        )

    # buyer name: the first name-like line of the buyer section (else the consignee's)
    for role in ("buyer", "consignee"):
        for section in [s for s in sections if s.role == role]:
            name = (
                section.rest
                if section.rest and _name_like(section.rest)
                else next((c.text for c in section.cells if _name_like(c.text)), None)
            )
            if name:
                values["buyer_name"] = _clean_name(name)
                confidence["buyer_name"] = 0.85 if role == "buyer" else 0.6
                break
        if "buyer_name" in values:
            break

    vendor_name, score = _vendor_name(page, sections, first_party_row, values.get("vendor_gstin"))
    if vendor_name:
        values["vendor_name"] = vendor_name
        confidence["vendor_name"] = min(0.95, score / 12)
    return values, confidence


def _vendor_name(page: Page, sections: list[Section], first_party_row: int, vendor_gstin) -> tuple[str | None, float]:
    candidates: list[tuple[str, float]] = []
    rows = page.rows

    # 1. "for SHREE GANESH TEXTILES" next to "Authorised Signatory"
    for r, row in enumerate(rows):
        for cell in row.cells:
            match = re.match(r"^\s*(?:for|for and on behalf of)\s*[:\-,]?\s+(.{3,80}?)\s*[:.,]?\s*$", cell.text, re.I)
            if not match or not _name_like(match.group(1)) or re.search(r"\bonly\b", cell.text, re.I):
                continue
            near = [c for rr in rows[max(0, r - 4) : r + 6] for c in rr.cells if c.page == cell.page]
            if any(labels.find("signature", c.text) for c in near):
                candidates.append((_clean_name(match.group(1)), 10.0))
            elif page.layout.relative_y(row) > 0.6 and _COMPANY.search(match.group(1)):
                candidates.append((_clean_name(match.group(1)), 7.0))

    # 2. the seller section
    for section in [s for s in sections if s.role == "seller"]:
        name = (
            section.rest
            if section.rest and _name_like(section.rest)
            else next((c.text for c in section.cells if _name_like(c.text)), None)
        )
        if name:
            candidates.append((_clean_name(name), 8.5))

    # 3. the top of the first page, before the parties: prominent, company-like lines
    top = [
        (r, cell)
        for r, row in enumerate(rows[: max(1, first_party_row)])
        if row.page == 0 and page.layout.relative_y(row) < 0.4
        for cell in row.cells
        if _name_like(cell.text)
    ]
    if top:
        sizes = sorted((cell.size for _, cell in top if cell.size), reverse=True)
        biggest = sizes[0] if sizes else 0
        for rank, (_r, cell) in enumerate(top[:8]):
            score = 5.0 - 0.4 * rank
            if biggest and cell.size >= biggest - 0.5:
                score += 3.0
            if cell.bold:
                score += 0.7
            if _COMPANY.search(cell.text):
                score += 1.5
            if _ADDRESS.search(cell.text):
                score -= 3.0
            candidates.append((_clean_name(cell.text), score))

    if not candidates:
        return None, 0.0
    # Agreement between sources (signature line and page header) is the strongest evidence.
    scored = []
    for name, score in candidates:
        key = normalize(name)
        agree = sum(
            1
            for other, _ in candidates
            if other is not name and key and (key in normalize(other) or normalize(other) in key)
        )
        scored.append((score + 2.5 * min(agree, 2), name))
    best_score, best = max(scored, key=lambda item: item[0])
    return best, best_score


# ---------------------------------------------------------------- amounts


_TOTAL_ROW = re.compile(r"^\W*(?:(?:grand|sub)\s*-?\s*)?total\b", re.I)


def _column_totals(page: Page, r: int) -> list[tuple[str, Candidate]]:
    """Column totals of a table: 'Total | 1,00,000.00 | 9,000.00 | ...' under 'Taxable Value | Central Tax ...'."""
    row = page.rows[r]
    if not row.cells or not _TOTAL_ROW.match(row.cells[0].text):
        return []
    first = row.cells[0]
    cells = list(row.cells[1:])
    label = _TOTAL_ROW.match(first.text).group()
    if amounts_in(first.text[len(label) :]):
        # OCR glued the label to the first value ("Total3,15,600.00"): its number sits in the next column
        share = len(label) / max(1, len(first.text))
        x0 = first.x0 + share * (first.x1 - first.x0)
        cells.insert(0, Cell(first.text[len(label) :].strip(" :"), x0, first.y0, first.x1, first.y1, first.page))
    if sum(1 for cell in cells if amounts_in(cell.text)) < 2:
        return []  # one figure: a labelled amount ('Total Tax Amount | 15678'), read by its label
    out = []
    for cell in cells:
        values = amounts_in(cell.text)
        if values and (header := _column_header(page, r, cell)) is not None:
            out.append((header.field, Candidate(values[-1], header.weight + 0.5, r)))
    return out


def _amount_candidates(page: Page) -> dict[str, list[Candidate]]:
    found: dict[str, list[Candidate]] = {key: [] for key in AMOUNT_FIELDS}
    rows = page.rows
    for r, row in enumerate(rows):
        by_column = _column_totals(page, r)
        for key, cand in by_column:
            found[key].append(cand)
        for c, cell in enumerate(row.cells):
            if c == 0 and len(by_column) >= 2:
                continue  # 'Sub-Total | 51 | 32898 | 5127.84 | 38025.84': each figure belongs to its column
            # the strongest amount label in this cell ("Total Taxable Value" is a subtotal, not a total)
            hits = [h for f in AMOUNT_FIELDS if (h := labels.find(f, cell.text))]
            # Weak, generic labels ("Tax", "Total", "Amount") must start the cell: "(tax included)" in a sentence
            # is not a label.
            hits = [h for h in hits if h.weight >= 8 or not re.search(r"[A-Za-z]", cell.text[: h.start])]
            if not hits:
                continue
            hit = max(hits, key=lambda h: h.weight)
            several = len({h.field for h in hits}) > 1
            if hit.field == "round_off" and labels.find("total", cell.text, anywhere=False):
                continue
            segment = [hit.rest]
            for other in row.cells[c + 1 :]:
                if any(labels.find(f, other.text) for f in AMOUNT_FIELDS) and not amounts_in(other.text):
                    break
                if (
                    any(labels.find(f, other.text) for f in AMOUNT_FIELDS)
                    and amounts_in(other.text)
                    and re.match(r"^\W*[A-Za-z]", other.text)
                ):
                    break
                segment.append(other.text)
            values = amounts_in(" ".join(segment))
            penalty = 0.0
            if not values and not several:  # a cell holding several labels can't say which value below is its own
                below = [x for x in page.below(r, cell, 2) if not labels.is_any_label(x.text)]
                values = amounts_in(below[0].text) if below else []
                penalty = 1.0
            if not values:
                continue
            value = values[-1]
            if hit.field == "round_off" and re.search(r"\bless\b|\(-\)|-\s*$", cell.text + " " + hit.rest, re.I):
                value = -abs(value)
            if hit.field != "round_off" and value < 0:
                value = abs(value)
            if hit.field == "round_off" and abs(value) >= 100:
                continue
            found[hit.field].append(Candidate(value, hit.weight - penalty, r))
            if hit.field == "total" and hit.weight < 7:
                # A bare "Total" row above the tax lines is the taxable value on many small bills.
                found["subtotal"].append(Candidate(value, 5.5 - penalty, r))

    # amount in words
    for r, row in enumerate(rows):
        joined = " ".join(c.text for c in row.cells)
        hit_tax = labels.find("tax_words", joined)
        hit = hit_tax or labels.find("words", joined)
        texts = []
        if hit is not None:
            # the words often wrap onto the next line(s): read on until "Only"
            text = hit.rest
            for nxt in rows[r + 1 : r + 3]:
                if re.search(r"\bonly\b", text, re.I):
                    break
                text += " " + " ".join(c.text for c in nxt.cells)
            texts.append(text)
        if not hit:
            texts += re.findall(r"(?:rupees|inr|rs\.?|indian rupees?)\s+[a-z\s,&-]{6,}?\s+only", joined, re.I)
        for text in texts:
            match = re.search(r"(?:(?:indian\s+)?rupees?|inr|rs\.?)?\s*([a-z][a-z\s,&-]+?)\s*(?:only\b|$)", text, re.I)
            if match and (value := words_to_amount(match.group(0))) is not None and value > 0:
                found["tax_total" if hit_tax else "total"].append(Candidate(value, 11.0, r, "words"))
                break
    return found


_TABLE_FIELDS = ("subtotal", "tax_total", "cgst", "sgst", "igst", "cess", "total")


def _heading_hits(page: Page, k: int, heading: Cell, r: int) -> list[labels.Hit]:
    """Labels a column heading gives, also read together with the line below it ('Taxable' / 'Value')."""
    texts = [heading.text]
    if k + 1 < r:
        for below in page.rows[k + 1].cells:
            if below.overlaps_x(heading, 2):
                texts += [f"{heading.text} {below.text}", heading.text + below.text]
    hits = [h for text in texts for f in _TABLE_FIELDS if (h := labels.find(f, text)) and not h.rest]
    if re.fullmatch(r"\W*taxable\W*", heading.text, re.I):  # a bare 'Taxable' heading: the taxable value
        hits.append(labels.Hit("subtotal", 9.0, 0, len(heading.text), ""))
    return hits


def _column_header(page: Page, r: int, cell: Cell) -> labels.Hit | None:
    """The label heading the column a table-total value sits in. Overlap first; else (numbers right-aligned under
    wide, centred headers) the header cell that starts left of the value, in the nearest header row above.
    Only the table's own heading block counts: the search stops at the first row of figures above it, so a
    'SGST' line inside the items table is never taken for the heading of a summary table below."""
    best = None
    in_headings = False
    for k in range(r - 1, max(-1, r - 31), -1):
        row = page.rows[k]
        if row.page != cell.page or (in_headings and amounts_in(row.text)):
            break
        for other in row.cells:
            if not other.overlaps_x(cell, 2):
                continue
            for hit in _heading_hits(page, k, other, r):
                if best is None or hit.weight > best.weight:
                    best = hit
        in_headings = in_headings or any(labels.is_any_label(c.text) for c in row.cells)
    if best is not None:
        return best
    for row in reversed(page.rows[max(0, r - 30) : r]):
        if row.page != cell.page:
            break
        if amounts_in(row.text):
            continue  # a row of figures ('SGST | 315.00') is not a heading row
        headers = []
        for other in row.cells:
            hits = [h for f in _TABLE_FIELDS if (h := labels.find(f, other.text)) and not h.rest]
            if hits:
                headers.append((other, max(hits, key=lambda h: h.weight)))
        if len(headers) >= 1 and len(row.cells) >= 2:
            left_of = [(c, h) for c, h in headers if c.x0 < cell.x1 - 2]
            if left_of:
                column, hit = max(left_of, key=lambda item: item[0].x0)
                # only if no other header cell (labelled or not) starts between it and the value
                if not any(column.x0 < c.x0 < cell.x0 for c in row.cells):
                    return hit
            return None
    return None


def _top(cands: list[Candidate], n: int = 6) -> list[Candidate]:
    best: dict[float, Candidate] = {}
    for cand in cands:
        key = round(float(cand.value), 2)
        known = best.get(key)
        if known is None or (cand.weight, cand.row) > (known.weight, known.row):
            best[key] = cand
    return sorted(best.values(), key=lambda c: (-c.weight, -c.row))[:n]


def reconcile(found: dict[str, list[Candidate]]) -> tuple[dict, dict]:
    """Choose subtotal, tax, total and round-off so that they add up, preferring well-labelled values."""
    values, confidence = {}, {}
    components = {}
    for key in ("cgst", "sgst", "igst", "cess"):
        top = _top(found.get(key, []), 1)
        if top:
            components[key] = top[0]
    tax_cands = list(found.get("tax_total", []))
    if components:
        total_tax = round(sum(float(c.value) for c in components.values()), 2)
        bonus = (
            1.0
            if "cgst" in components
            and "sgst" in components
            and abs(float(components["cgst"].value) - float(components["sgst"].value)) <= 0.02
            else 0.0
        )
        tax_cands.append(Candidate(total_tax, 9.0 + bonus, -1, "components"))

    if not any(c.weight >= 8 for c in found.get("subtotal", [])):
        # No clearly labelled taxable value (e.g. hidden by OCR): total minus tax is one more candidate. Never
        # used when a labelled subtotal exists, so a wrong total is still flagged instead of explained away.
        for g in _top(found.get("total", []), 2):
            for t in _top(tax_cands, 2):
                derived = round(float(g.value) - float(t.value), 2)
                if derived > 0:
                    found.setdefault("subtotal", []).append(Candidate(derived, 4.0, -1, "derived"))
    subs = [*_top(found.get("subtotal", [])), None]
    taxes = [*_top(tax_cands), None]
    totals = [*_top(found.get("total", [])), None]
    rounds = [float(c.value) for c in _top(found.get("round_off", []), 3)]

    best, best_score, best_round = (None, None, None), float("-inf"), None
    for s, t, g in product(subs, taxes, totals):
        score = sum(c.weight for c in (s, t, g) if c is not None)
        used_round = None
        if s is not None and t is not None and g is not None:
            sv, tv, gv = float(s.value), float(t.value), float(g.value)
            difference = round(gv - sv - tv, 2)
            exact = [r for r in [0.0, *rounds] if abs(difference - r) <= 0.05]
            if exact:
                score += 25
                used_round = exact[0] if exact[0] else None
            elif abs(difference) <= 1.0 and abs(gv - round(gv)) < 0.005:
                score += 15
            else:
                score -= 5
        if s is not None and t is not None and float(s.value) > 0:
            ratio = float(t.value) / float(s.value)
            score += -30 if ratio < 0 or ratio > 0.3 else 0  # GST is at most 28% (+ cess) of the taxable value
        if s is not None and g is not None and float(s.value) > float(g.value) + 1:
            score -= 20
        if t is not None and g is not None and float(t.value) >= float(g.value):
            score -= 20
        if t is not None and s is not None and t is s:
            score -= 30
        if score > best_score:
            best, best_score, best_round = (s, t, g), score, used_round

    consistent = best_score >= 25 and all(best)
    for key, cand in zip(("subtotal", "tax_total", "total"), best, strict=True):
        if cand is not None:
            values[key] = float(cand.value)
            confidence[key] = 0.92 if consistent else min(0.8, cand.weight / 13)
    if best_round is not None:
        values["round_off"], confidence["round_off"] = best_round, 0.9
    elif rounds:
        values["round_off"], confidence["round_off"] = rounds[0], 0.6
    tax = values.get("tax_total")
    for key, cand in components.items():
        values[key] = float(cand.value)
        part_of_total = tax is not None and abs(sum(float(c.value) for c in components.values()) - tax) <= 0.05
        confidence[key] = 0.9 if part_of_total else 0.6
    return values, confidence


# ---------------------------------------------------------------- place of supply and IRN


def _place_of_supply(page: Page) -> tuple[str | None, float]:
    for r, row in enumerate(page.rows):
        for c, cell in enumerate(row.cells):
            hit = labels.find("place_of_supply", cell.text)
            if hit is None:
                continue
            text, _ = page.value_text(r, c, hit, lambda t: state_code(t) is not None)
            if text and (code := state_code(text)):
                return place_label(code), 0.85
    # No 'Place of Supply' printed: the state in the consignee's block (goods are supplied where they are
    # delivered), else the buyer's ('State Name : Karnataka, Code : 29'): the lines under the block's heading,
    # in its column, up to the next heading.
    sections = _sections(page)
    for role in ("consignee", "buyer"):
        for section in [x for x in sections if x.role == role]:
            heading = section.cell
            for r in range(section.row + 1, min(len(page.rows), section.row + 9)):
                row = page.rows[r]
                if row.page != heading.page or any(x.row == r for x in sections):
                    break
                for cell in [c for c in row.cells if heading.x0 - 15 <= c.x0 < heading.x0 + 150]:
                    if not re.match(r"^\W*state\b(?!\s*code\s*$)", cell.text, re.I):
                        continue
                    rest = re.sub(r"(?i)^\W*state(?:\s*name)?\s*[:\-]?", "", cell.text)
                    following = [c.text for c in row.cells if c.x0 > cell.x0][:1]
                    for text in (rest, *following):
                        if text.strip() and (code := state_code(text)) is not None:
                            return place_label(code), 0.7
    return None, 0.0


def _irn(page: Page) -> str | None:
    joined = re.sub(r"(?<=[0-9a-f])-\s*\n\s*(?=[0-9a-f])", "", page.layout.text)  # wrapped at a hyphen
    compact = re.sub(r"[\s|]", "", joined)
    match = re.search(r"(?<![0-9a-f])[0-9a-f]{64}(?![0-9a-f])", compact)
    return match.group() if match else None


def _split_tax(reading: Reading) -> None:
    """Only a combined GST amount printed: split it by the rule of GST. Same state for supplier and place of supply
    (or buyer) means CGST + SGST in equal halves; different states mean IGST."""
    values = reading.values
    tax = values.get("tax_total")
    if tax is None or any(values.get(k) is not None for k in ("cgst", "sgst", "igst")):
        return
    supplier = str(values.get("vendor_gstin") or "")[:2]
    destination = state_code(values.get("place_of_supply")) or str(values.get("buyer_gstin") or "")[:2]
    if not (supplier.isdigit() and destination and destination.isdigit()):
        return
    if supplier == destination:
        half = round(tax / 2, 2)
        values["cgst"], values["sgst"] = half, round(tax - half, 2)
        reading.confidence["cgst"] = reading.confidence["sgst"] = 0.65
    else:
        values["igst"], reading.confidence["igst"] = tax, 0.65


# ---------------------------------------------------------------- entry point


def read(source: Source) -> Reading:
    page = Page(source.layout)
    reading = Reading()

    def put(key, value, conf):
        if value not in (None, "") and conf > reading.confidence.get(key, -1):
            reading.values[key], reading.confidence[key] = value, conf

    numbers = sorted(_invoice_number(page), key=lambda c: (-c.weight, c.row))
    if numbers:
        put("invoice_number", numbers[0].value, min(0.9, numbers[0].weight / 11))
    dates = sorted(_invoice_date(page), key=lambda c: (-c.weight, c.row))
    if dates:
        put("invoice_date", dates[0].value, min(0.9, dates[0].weight / 11))

    party_values, party_conf = _parties(page, source.hints)
    for key, value in party_values.items():
        put(key, value, party_conf[key])

    found = _amount_candidates(page)
    if source.qr and source.qr.get("total") is not None:
        found["total"].append(Candidate(source.qr["total"], 20.0, -1, "qr"))
    reading.amounts = found
    amount_values, amount_conf = reconcile(found)
    for key, value in amount_values.items():
        put(key, value, amount_conf[key])

    put("place_of_supply", *_place_of_supply(page))
    _split_tax(reading)
    put("irn", _irn(page), 0.8)

    from app.extraction.india.items import hsn_rates, read_items, with_rates

    reading.items = with_rates(read_items(page.rows), hsn_rates(page.rows))
    if len(reading.items) >= 1 and "subtotal" in reading.amounts:
        # The items' sum is the taxable value when the totals block is missing (a 'continued...' first page).
        items_total = round(sum(float(i["amount"]) for i in reading.items), 2)
        if not any(abs(float(c.value) - items_total) <= 0.01 for c in found["subtotal"]):
            found["subtotal"].append(Candidate(items_total, 6.5, -1, "items"))
            amount_values, amount_conf = reconcile(found)
            for key, value in amount_values.items():
                if reading.confidence.get(key, 0) < 0.9 or key == "subtotal":
                    reading.values[key], reading.confidence[key] = value, amount_conf[key]

    for key, value in (source.qr or {}).items():  # the signed e-invoice QR is exact
        if key in ("vendor_gstin", "buyer_gstin", "invoice_number", "invoice_date", "irn"):
            reading.values[key], reading.confidence[key] = value, 1.0
            reading.sources[key] = "qr"
    for key in reading.values:
        reading.sources.setdefault(key, "rules")
    return reading
