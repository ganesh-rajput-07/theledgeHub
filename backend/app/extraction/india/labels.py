"""Label wordings for every field, matched word by word with tolerance for spelling variants and OCR slips.

Indian invoices use many wordings for the same thing ("Invoice No.", "Inv #", "Bill No", "Voucher No",
"Invoice Number", "Tax Invoice No."...). Wordings are data: add a phrase to a list below, no code changes.

Matching rules:
- case, punctuation and spacing are ignored ("Inv.No:" = "inv no");
- synonyms are folded ("number", "num", "#", "nr" -> "no"; "amt" -> "amount"; "dt" -> "date" ...);
- words of 5+ letters may differ by one character, and OCR digit/letter swaps are undone ("lnvoice", "T0tal").
"""

import re
from dataclasses import dataclass
from functools import lru_cache

# word -> canonical word (applied to label phrases and to document text alike)
_FOLD = {
    "number": "no", "num": "no", "nr": "no", "nos": "nos", "#": "no", "no": "no", "n0": "no", "numb": "no",
    "amt": "amount", "amnt": "amount", "amout": "amount", "val": "value", "tot": "total", "ttl": "total",
    "dt": "date", "dtd": "dated", "dte": "date", "inv": "invoice", "invc": "invoice", "invoce": "invoice",
    "bil": "bill", "sr": "serial", "sl": "serial", "s": "s", "gr": "grand", "g": "grand", "addl": "add",
    "cust": "customer", "custmer": "customer", "recpt": "receipt", "doc": "document", "vch": "voucher",
    "vou": "voucher", "ref": "reference", "pos": "pos", "taxble": "taxable", "taxabl": "taxable",
    "subtotal": "sub total", "grandtotal": "grand total", "roundoff": "round off", "roundingoff": "rounding off",
    "billto": "bill to", "shipto": "ship to", "soldto": "sold to", "invoiceno": "invoice no", "billno": "bill no",
    "gstin": "gstin", "gstn": "gstin", "gstno": "gstin", "gst": "gst", "uin": "uin", "utgst": "sgst",
    "ugst": "sgst", "m": "m", "messrs": "ms", "mss": "ms",
}  # fmt: skip
_OCR_TO_LETTER = str.maketrans({"0": "o", "1": "l", "5": "s", "8": "b", "|": "l", "$": "s"})
_WORD = re.compile(r"[A-Za-z0-9₹$|]+|#|&")
_FILLER = {"rs", "inr", "₹", "the", "of", "in", "rupees", "a", "an"}


_INNER_OCR = re.compile(r"(?<=[a-z])[0158|$](?=[a-z])")


def _canon(word: str) -> str:
    if word in _FOLD:
        return _FOLD[word]
    if len(word) >= 6 and word.isalpha() and word not in _KNOWN:
        # OCR glued two label words together: 'serialno' -> 'serial no', 'placeofsupply' -> 'place of supply'
        for i in range(2, len(word) - 1):
            head, tail = word[:i], word[i:]
            if head in _KNOWN and (tail in _KNOWN or _canon(tail) != tail):
                return f"{_FOLD.get(head, head)} {_canon(tail)}"
    return word


def _words(text: str) -> list[tuple[str, int, int]]:
    """Canonical words with their character spans. A digit inside letters is an OCR slip ('T0TAL' -> 'total');
    letters and digits that merely touch are separate words ('CGST9' -> 'cgst', '9'); dotted initials are one
    word ('C.G.S.T.' -> 'cgst')."""
    raw = []
    for match in _WORD.finditer(text):
        token = _INNER_OCR.sub(lambda m: m.group().translate(_OCR_TO_LETTER), match.group().lower())
        for run in re.finditer(r"[a-z|$]+|\d+|#|&|₹", token):
            raw.append((run.group(), match.start() + run.start(), match.start() + run.end()))
    out = []
    for word, start, end in _join_initials(text, raw):
        for part in _canon(word).split():
            out.append((part, start, end))
    return out


def _join_initials(text: str, words: list[tuple[str, int, int]]) -> list[tuple[str, int, int]]:
    out: list[tuple[str, int, int]] = []
    i = 0
    while i < len(words):
        j = i
        while (
            j + 1 < len(words)
            and len(words[j][0]) == 1
            and words[j][0].isalpha()
            and len(words[j + 1][0]) == 1
            and words[j + 1][0].isalpha()
            and re.fullmatch(r"\.\s?", text[words[j][2] : words[j + 1][1]])
        ):
            j += 1
        if j - i >= 2:  # three or more initials
            out.append(("".join(w for w, _, _ in words[i : j + 1]), words[i][1], words[j][2]))
            i = j + 1
        else:
            out.append(words[i])
            i += 1
    return out


def _close(a: str, b: str) -> bool:
    if a == b:
        return True
    if len(b) < 5 or abs(len(a) - len(b)) > 1:
        return False
    # Levenshtein distance <= 1
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) <= 1
    short, long = (a, b) if len(a) < len(b) else (b, a)
    for i in range(len(long)):
        if long[:i] + long[i + 1 :] == short:
            return True
    return False


@dataclass(frozen=True)
class Label:
    words: tuple[str, ...]
    weight: float


@dataclass(frozen=True)
class Hit:
    field: str
    weight: float
    start: int  # character offsets of the label in the cell text
    end: int
    rest: str  # text after the label in the same cell, separators stripped


def _phrases(weight: float, *phrases: str) -> list[Label]:
    return [Label(tuple(w for w, _, _ in _words(phrase)), weight) for phrase in phrases]


_KNOWN: set[str] = set()  # every word used in a label phrase (filled after the vocabulary below)


# ---------------------------------------------------------------- the vocabulary

VOCABULARY: dict[str, list[Label]] = {
    "invoice_number": [
        *_phrases(
            10,
            "invoice no",
            "tax invoice no",
            "invoice serial no",
            "serial no of invoice",
            "invoice id",
            "gst invoice no",
            "invoice reference no",
            "invoice ref no",
            "inv ref no",
            "bill of supply no",
            "retail invoice no",
            "commercial invoice no",
            "sales invoice no",
            "invoice cum challan no",
        ),
        *_phrases(
            9,
            "bill no",
            "voucher no",
            "document no",
            "doc no",
            "memo no",
            "cash memo no",
            "credit memo no",
            "debit note no",
            "credit note no",
            "bill ref no",
            "invoice ref",
            "bill id",
        ),
        *_phrases(5, "receipt no", "transaction no"),
        *_phrases(4, "no"),
    ],
    "invoice_date": [
        *_phrases(
            10,
            "invoice date",
            "date of invoice",
            "tax invoice date",
            "bill date",
            "date of bill",
            "invoice issue date",
            "date of issue of invoice",
            "billing date",
            "voucher date",
            "document date",
            "memo date",
            "date of issue",
            "issue date",
            "invoice dated",
            "bill dated",
            "inv date",
        ),
        *_phrases(8, "dated"),
        *_phrases(5, "date"),
    ],
    "buyer": [
        *_phrases(
            10,
            "buyer bill to",
            "bill to",
            "billed to",
            "billing to",
            "bill to party",
            "sold to",
            "invoice to",
            "details of receiver",
            "details of receiver billed to",
            "receiver details",
            "buyer details",
            "customer details",
            "name of buyer",
            "buyer name",
            "customer name",
            "name of customer",
            "name and address of buyer",
            "name address of buyer",
            "purchaser",
            "name of recipient",
            "recipient details",
            "details of buyer",
            "billing address",
            "bill to address",
            "client details",
            "party details",
            "party name",
            "buyer s name",
            "buyers name",
            "m s",
            "ms",
            "messrs",
        ),
        *_phrases(8, "buyer", "customer", "client", "recipient", "receiver", "party", "to"),
    ],
    "consignee": [
        *_phrases(
            10,
            "consignee ship to",
            "ship to",
            "shipped to",
            "shipping to",
            "deliver to",
            "delivery to",
            "delivery address",
            "shipping address",
            "details of consignee",
            "details of consignee shipped to",
            "consignee details",
            "place of delivery",
            "delivered to",
            "ship to party",
            "consignee name",
        ),
        *_phrases(8, "consignee"),
    ],
    "seller": [
        *_phrases(
            10,
            "details of supplier",
            "supplier details",
            "seller details",
            "sold by",
            "billed by",
            "bill from",
            "issued by",
            "name of supplier",
            "supplier name",
            "seller name",
            "consignor",
            "details of seller",
            "bill from ship from",
            "ship from",
            "dispatch from",
            "despatch from",
        ),
        *_phrases(8, "seller", "supplier", "vendor", "from"),
    ],
    "total": [
        *_phrases(
            10,
            "grand total",
            "total invoice value",
            "total invoice amount",
            "invoice total",
            "invoice value",
            "invoice amount",
            "total amount payable",
            "amount payable",
            "net payable",
            "net amount payable",
            "total payable",
            "net amount",
            "total amount after tax",
            "amount after tax",
            "total after tax",
            "total invoice value in figures",
            "bill amount",
            "bill total",
            "final amount",
            "net total",
            "grand total amount",
            "net bill amount",
            "total value after tax",
            "total amount incl gst",
            "total incl gst",
            "total including gst",
            "total including tax",
            "amount chargeable",
            "total bill value",
            "total charges",
            "total amount due",
            "net invoice value",
        ),
        *_phrases(
            8,
            "total amount",
            "total value",
            "amount due",
            "total due",
            "balance due",
            "payable amount",
            "total rs",
            "total inr",
            "gross total",
        ),
        *_phrases(6, "total"),
    ],
    "subtotal": [
        *_phrases(
            10,
            "taxable value",
            "total taxable value",
            "taxable amount",
            "total taxable amount",
            "sub total",
            "total before tax",
            "amount before tax",
            "total amount before tax",
            "assessable value",
            "total assessable value",
            "taxable total",
            "value of supply",
            "total value of supply",
            "net taxable value",
            "total taxable",
            "basic amount",
            "basic value",
            "total basic amount",
            "value before tax",
            "taxable val",
        ),
        *_phrases(
            7,
            "gross amount",
            "total value of goods",
            "goods value",
            "item total",
            "net value",
            "total amount of goods",
            "charges",
            "total net amount",
        ),
        *_phrases(4, "amount"),
    ],
    "tax_total": [
        *_phrases(
            10,
            "total tax",
            "total gst",
            "total tax amount",
            "total gst amount",
            "tax amount",
            "gst amount",
            "total tax value",
            "gst total",
            "total taxes",
            "tax total",
            "total gst value",
            "cgst sgst",
            "cgst and sgst",
            "cgst sgst amount",
            "add gst",
            "gst payable",
            "tax payable",
        ),
        *_phrases(7, "gst", "tax", "taxes", "add tax"),
    ],
    "cgst": _phrases(
        10,
        "cgst",
        "c gst",
        "central tax",
        "central gst",
        "central goods and services tax",
        "output cgst",
        "input cgst",
        "cgst amount",
        "total cgst",
        "cgst amt",
        "add cgst",
    ),
    "sgst": _phrases(
        10,
        "sgst",
        "s gst",
        "state tax",
        "state gst",
        "state goods and services tax",
        "ut tax",
        "union territory tax",
        "output sgst",
        "input sgst",
        "sgst amount",
        "total sgst",
        "add sgst",
        "sgst ut gst",
        "sgst utgst",
    ),
    "igst": _phrases(
        10,
        "igst",
        "i gst",
        "integrated tax",
        "integrated gst",
        "integrated goods and services tax",
        "output igst",
        "input igst",
        "igst amount",
        "total igst",
        "add igst",
    ),
    "cess": _phrases(9, "cess", "gst cess", "compensation cess", "cess amount", "total cess"),
    "round_off": _phrases(
        10,
        "round off",
        "rounding off",
        "rounded off",
        "rounding",
        "round off amount",
        "r off",
        "round",
        "rounding adjustment",
        "round up",
        "less round off",
        "add round off",
    ),
    "words": _phrases(
        10,
        "amount in words",
        "amount chargeable in words",
        "total in words",
        "in words",
        "rupees in words",
        "total invoice value in words",
        "invoice value in words",
        "amount in word",
        "total amount in words",
        "bill amount in words",
    ),
    "tax_words": _phrases(10, "tax amount in words", "tax in words", "gst amount in words"),
    "place_of_supply": _phrases(
        10, "place of supply", "pos", "state of supply", "place of supply state", "supply state", "supply place"
    ),
    "irn": _phrases(10, "irn", "irn no", "invoice reference number", "e invoice irn"),
    "gstin": _phrases(
        10, "gstin", "gstin uin", "gst no", "gst number", "gstin no", "gst reg no", "gst registration no", "gstn"
    ),
    "signature": _phrases(
        10,
        "authorised signatory",
        "authorized signatory",
        "authorised signature",
        "authorized signature",
        "signature",
        "proprietor",
        "partner",
        "director",
        "for and on behalf of",
        "auth signatory",
        "authorised sign",
    ),
}

_KNOWN.update(w for labels_ in VOCABULARY.values() for label in labels_ for w in label.words if len(w) >= 2)
_KNOWN.update(k for k in _FOLD if len(k) >= 2)


# Words that, right before a label, mean it belongs to another document or number ("E-Way Bill No", "Order No").
NOT_BEFORE = {
    "invoice_number": {
        "way",
        "eway",
        "ewb",
        "e",
        "ack",
        "acknowledgement",
        "order",
        "po",
        "purchase",
        "challan",
        "delivery",
        "dispatch",
        "despatch",
        "lr",
        "gr",
        "rr",
        "vehicle",
        "buyer",
        "buyers",
        "supplier",
        "suppliers",
        "irn",
        "pan",
        "cin",
        "mobile",
        "phone",
        "contact",
        "account",
        "ac",
        "a",
        "c",
        "bank",
        "ifsc",
        "hsn",
        "sac",
        "pin",
        "tin",
        "vat",
        "cst",
        "fssai",
        "udyam",
        "msme",
        "iec",
        "lut",
        "arn",
        "booking",
        "docket",
        "awb",
        "consignment",
        "note",
        "item",
        "batch",
        "lot",
        "serial",
        "boe",
        "shipping",
        "transport",
        "route",
        "gate",
        "pass",
        "job",
        "s",
        "quotation",
        "quote",
        "estimate",
        "proforma",
        "receipt",
        "ticket",
        "cheque",
        "trans",
        "gstin",
        "gst",
        "uin",
        "reg",
        "registration",
        "state",
        "code",
        "tel",
        "fax",
        "email",
        "whatsapp",
        "aadhar",
        "aadhaar",
        "licence",
        "license",
        "dl",
        "drug",
        "folio",
        "page",
        "sheet",
        "copy",
        "room",
        "flat",
        "plot",
        "shop",
        "office",
        "survey",
        "block",
        "door",
        "shed",
        "house",
        "h",
        "building",
        "gala",
        "unit",
        "floor",
        "ward",
    },
    "invoice_date": {
        "due",
        "ack",
        "acknowledgement",
        "order",
        "po",
        "delivery",
        "dispatch",
        "despatch",
        "challan",
        "lr",
        "gr",
        "way",
        "eway",
        "ewb",
        "payment",
        "irn",
        "valid",
        "validity",
        "print",
        "printed",
        "expiry",
        "removal",
        "supply",
        "receipt",
        "shipping",
        "transport",
        "quotation",
        "proforma",
        "cheque",
        "booking",
        "manufacturing",
        "mfg",
        "exp",
        "reference",
        "boe",
        "lut",
        "birth",
        "joining",
        "entry",
        "issue",
    },
    "total": {
        "sub",
        "taxable",
        "tax",
        "gst",
        "cgst",
        "sgst",
        "igst",
        "cess",
        "quantity",
        "qty",
        "items",
        "item",
        "discount",
        "nos",
        "pcs",
        "weight",
        "units",
        "boxes",
        "bags",
        "assessable",
        "before",
    },
    "subtotal": {
        "tax",
        "gst",
        "cgst",
        "sgst",
        "igst",
        "cess",
        "discount",
        "advance",
        "paid",
        "received",
        "balance",
        "round",
    },
    "tax_total": {"taxable", "before", "assessable"},
}


# Words right after a generic label that make it something else ("Date of Removal", "Total Qty").
NOT_AFTER = {
    "invoice_date": (
        "of removal",
        "of supply",
        "of dispatch",
        "of despatch",
        "of delivery",
        "of payment",
        "of order",
        "of receipt",
        "of birth",
        "of expiry",
        "of manufacture",
        "of challan",
        "of lr",
    ),
    "total": (
        "qty",
        "quantity",
        "nos",
        "pcs",
        "items",
        "weight",
        "units",
        "discount",
        "tax",
        "gst",
        "cgst",
        "sgst",
        "igst",
        "cess",
        "taxable",
    ),
}


@lru_cache(maxsize=4096)
def _cell_words(text: str) -> tuple[tuple[str, int, int], ...]:
    return tuple(_words(text))


def find(field: str, text: str, *, anywhere: bool = True) -> Hit | None:
    """The best-weighted label of `field` in `text`, or None. `anywhere=False` requires it at the start."""
    words = _cell_words(text)
    best: Hit | None = None
    for label in VOCABULARY[field]:
        n = len(label.words)
        starts = range(len(words)) if anywhere else range(min(1, len(words)))
        for i in starts:
            j, k = i, 0
            while k < n and j < len(words):
                if _close(words[j][0], label.words[k]):
                    j, k = j + 1, k + 1
                elif k > 0 and words[j][0] in _FILLER:
                    j += 1
                else:
                    break
            if k < n:
                continue
            before = {w for w, _, _ in words[max(0, i - 3) : i]}
            if before & NOT_BEFORE.get(field, set()):
                continue
            after = " ".join(w for w, _, _ in words[j : j + 2])
            if any(after.startswith(x) for x in NOT_AFTER.get(field, ())):
                continue
            # A longer phrase beats a shorter one of equal weight ("invoice date" over "date").
            weight = label.weight + 0.01 * n
            if best is None or weight > best.weight:
                end = words[j - 1][2]
                rest = re.sub(r"^[\s:;.,\-#)\]>=|/]+", "", text[end:]).strip()
                best = Hit(field, weight, words[i][1], end, rest)
            break
    return best


def is_any_label(text: str) -> bool:
    """True when the cell is (mostly) a label of some field, so it is not taken as another label's value."""
    words = _cell_words(text)
    if not words:
        return False
    for field in (
        "invoice_number",
        "invoice_date",
        "buyer",
        "consignee",
        "total",
        "subtotal",
        "tax_total",
        "cgst",
        "sgst",
        "igst",
        "round_off",
        "place_of_supply",
        "irn",
        "gstin",
        "words",
    ):
        hit = find(field, text)
        if hit is not None and hit.weight >= 6 and not hit.rest:
            return True
    for field in ("seller", "buyer", "consignee"):  # "Bill From / Ship From", "Sold By :"
        hit = find(field, text, anywhere=False)
        if hit is not None and hit.weight >= 8:
            if not hit.rest or any(find(f, hit.rest, anywhere=False) for f in ("seller", "buyer", "consignee")):
                return True
    lowered = text.lower()
    return bool(
        re.fullmatch(
            r"[\W_]*(?:e[\s-]?way\s*bill|ack(?:nowledgement)?|buyer'?s?\s*order|order|"
            r"dispatch(?:ed)?|despatch|delivery\s*note|mode|terms|destination|reference|"
            r"other\s*references?|vehicle|lr|motor|transport|due\s*date|address|billing\s*period|"
            r"payment|statement|place|state|city|country|pin\s*code|phone|e-?mail|website)"
            r"[\w\s.:/#'()&,-]*",
            lowered,
        )
    ) and not re.search(r"\d", lowered)
