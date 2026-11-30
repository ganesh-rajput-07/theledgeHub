"""Parsing and checking of extracted values. Deterministic code, never an LLM judgement."""

import re
from datetime import date

GSTIN_PATTERN = r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]"
_GSTIN = re.compile(GSTIN_PATTERN)
_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

# ---------------------------------------------------------------- amounts


def parse_amount(value) -> float | None:
    """'1,38,095.05', 'Rs. 12.50', '1,05,000/-' or 12.5 -> float; None when there is no number."""
    if isinstance(value, int | float) and not isinstance(value, bool):
        return round(float(value), 2)
    text = str(value)
    match = re.search(r"\d[\d,]*(?:\.\d+)?", text)
    if not match:
        return None
    number = round(float(match.group().replace(",", "")), 2)
    before = text[: match.start()].replace(" ", "")
    negative = before.endswith(("-", "(-)", "(")) or before.endswith("-₹") or before.endswith("-Rs.")
    return -number if negative else number


_ONES = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fourty": 40,
    "fifty": 50, "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip
_SCALES = {"hundred": 100, "thousand": 1_000, "lakh": 100_000, "lakhs": 100_000, "lac": 100_000,
           "lacs": 100_000, "million": 1_000_000, "crore": 10_000_000, "crores": 10_000_000}  # fmt: skip


def _words_to_int(words: list[str]) -> int | None:
    total, current, seen = 0, 0, False
    for word in words:
        if word in _ONES:
            current += _ONES[word]
            seen = True
        elif word == "hundred":
            current = (current or 1) * 100
            seen = True
        elif word in _SCALES:
            total += (current or 1) * _SCALES[word]
            current, seen = 0, True
        elif word in ("and", "only", "rupees", "rupee", "inr", "rs", "indian", "&"):
            continue
        else:
            return None
    return total + current if seen else None


def words_to_amount(text: str) -> float | None:
    """'INR One Lakh Eighteen Thousand One and Fifty paise Only' -> 118001.5 (Indian numbering)."""
    cleaned = re.sub(r"[^a-z& ]", " ", text.lower().replace("-", " "))
    words = cleaned.split()
    if "point" in words:  # "Six Thousand One Hundred Fifty-three Point Six Five only"
        cut = words.index("point")
        digits = [_ONES.get(w) for w in words[cut + 1 :] if w not in ("only", "rupees", "paise")]
        whole = _words_to_int(words[:cut])
        if whole is None or not digits or any(d is None or d > 9 for d in digits):
            return None
        return round(whole + float("0." + "".join(str(d) for d in digits)), 2)
    if "paise" in words or "paisa" in words:
        cut = max((i for i, w in enumerate(words) if w in ("and", "&", "rupees", "rupee")), default=None)
        end = next(i for i, w in enumerate(words) if w in ("paise", "paisa"))
        if cut is None or cut >= end:
            return None
        paise_words = words[cut + 1 : end] or [w for w in words[end + 1 :] if w != "only"]
        rupees, paise = _words_to_int(words[:cut]), _words_to_int(paise_words)
        if rupees is None or paise is None or paise >= 100:
            return None
        return round(rupees + paise / 100, 2)
    value = _words_to_int(words)
    return float(value) if value is not None else None


# ---------------------------------------------------------------- dates

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4, "may": 5,
    "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}  # fmt: skip
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|"
    r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
)
_ORD = r"(?:st|nd|rd|th)?"
_DATE_PATTERNS = (
    ("ymd", re.compile(r"(?<!\d)(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?!\d)")),
    ("dMy", re.compile(rf"(?<!\d)(\d{{1,2}}){_ORD}[\s\-/.,]*{_MONTH}[\s\-/.,']*(\d{{4}}|\d{{2}})(?![\d])", re.I)),
    ("Mdy", re.compile(rf"\b{_MONTH}[\s.\-]*(\d{{1,2}}){_ORD},?\s*(\d{{4}})(?!\d)", re.I)),
    ("dmy", re.compile(r"(?<![\d/.\-])(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?![\d/.\-])")),
)


def _make_date(year: int, month: int, day: int) -> date | None:
    if year < 100:
        year += 2000
    if not 1990 <= year <= 2100:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def find_dates(text: str) -> list[tuple[str, int, int]]:
    """Every date in `text` as (ISO date, start, end), in reading order. Indian convention: day before month."""
    found: list[tuple[str, int, int]] = []
    taken: list[tuple[int, int]] = []
    for kind, pattern in _DATE_PATTERNS:
        for match in pattern.finditer(text):
            if any(match.start() < end and start < match.end() for start, end in taken):
                continue
            a, b, c = match.groups()
            if kind == "ymd":
                parsed = _make_date(int(a), int(b), int(c))
            elif kind == "dMy":
                parsed = _make_date(int(c), _MONTHS[b.lower()], int(a))
            elif kind == "Mdy":
                parsed = _make_date(int(c), _MONTHS[a.lower()], int(b))
            else:
                parsed = _make_date(int(c), int(b), int(a))
                if parsed is None and int(b) > 12 and int(a) <= 12:
                    parsed = _make_date(int(c), int(a), int(b))  # "8/29/2021": only a US month-first reading works
            if parsed:
                found.append((parsed.isoformat(), match.start(), match.end()))
                taken.append((match.start(), match.end()))
    return sorted(found, key=lambda item: item[1])


def parse_date(value) -> str | None:
    """Any common Indian date format -> ISO 'YYYY-MM-DD'; None when unreadable or when there is other text."""
    text = str(value).strip().strip(".,;:")
    dates = find_dates(text)
    if len(dates) != 1:
        return None
    iso, start, end = dates[0]
    rest = (text[:start] + text[end:]).strip(" .,:-")
    return iso if not rest or rest.lower() in ("dated", "dt", "date") else None


# ---------------------------------------------------------------- GSTIN


# Foreign suppliers of online services (OIDAR, e.g. LinkedIn Singapore: 9917SGP29002OSR) and UN bodies have their
# own 15-character format with the same check character.
_GSTIN_SPECIAL = re.compile(r"\d{4}[A-Z]{3}\d{5}[A-Z0-9]{3}")


def gstin_is_valid(value) -> bool:
    """Format plus the check character, so an OCR slip (O for 0, S for 5) is caught."""
    text = str(value).strip().upper()
    if not (_GSTIN.fullmatch(text) or _GSTIN_SPECIAL.fullmatch(text)):
        return False
    total = 0
    for i, char in enumerate(text[:14]):
        product = _GSTIN_CHARS.index(char) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return text[14] == _GSTIN_CHARS[(36 - total % 36) % 36]


# Position classes of a GSTIN: state code (digits), PAN (5 letters, 4 digits, letter), entity number, Z, check.
_GSTIN_SHAPE = "DDLLLLLDDDDLAZA"
_TO_DIGIT = {"O": "0", "D": "0", "Q": "0", "I": "1", "L": "1", "|": "1", "S": "5", "B": "8", "Z": "2", "G": "6"}
_TO_LETTER = {"0": "O", "1": "I", "5": "S", "8": "B", "2": "Z", "6": "G"}


def repair_gstin(raw: str) -> str | None:
    """A valid GSTIN from an OCR reading with common character slips (0/O, 1/I, 5/S, 8/B, 2/Z), or None.
    A repair is accepted only when the check character then matches, so a wrong guess can't slip through."""
    text = re.sub(r"[\s\-.]", "", str(raw)).upper()
    if len(text) != 15:
        return None
    if gstin_is_valid(text):
        return text
    fixed = []
    for char, kind in zip(text, _GSTIN_SHAPE, strict=True):
        if kind == "D":
            char = _TO_DIGIT.get(char, char)
        elif kind == "L":
            char = _TO_LETTER.get(char, char)
        elif kind == "Z":
            char = "Z" if char in "27Z" else char  # this position is always Z; OCR reads it as 2 or 7
        fixed.append(char)
    candidate = "".join(fixed)
    return candidate if gstin_is_valid(candidate) else None


STATES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh",
    "23": "Madhya Pradesh", "24": "Gujarat", "25": "Daman and Diu", "26": "Dadra and Nagar Haveli and Daman and Diu",
    "27": "Maharashtra", "28": "Andhra Pradesh (old)", "29": "Karnataka", "30": "Goa", "31": "Lakshadweep",
    "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry", "35": "Andaman and Nicobar Islands", "36": "Telangana",
    "37": "Andhra Pradesh", "38": "Ladakh", "97": "Other Territory",
}  # fmt: skip
_STATE_ALIASES = {"orissa": "21", "pondicherry": "34", "j&k": "01", "new delhi": "07", "uttaranchal": "05",
                  "jammu & kashmir": "01", "andaman & nicobar islands": "35"}  # fmt: skip


def state_code(text) -> str | None:
    """'Gujarat (24)', '24-Gujarat', 'Code : 24' or 'Maharashtra' -> '24' / '27'."""
    value = str(text or "").strip()
    if digits := re.search(r"(?<!\d)(\d{2})(?!\d)", value):
        if digits.group(1) in STATES:
            return digits.group(1)
    lowered = re.sub(r"[^a-z& ]", " ", value.lower())
    lowered = re.sub(r"\s+", " ", lowered).strip()
    for alias, code in _STATE_ALIASES.items():
        if alias in lowered:
            return code
    for code, name in sorted(STATES.items(), key=lambda item: -len(item[1])):
        if name.lower() in lowered:
            return code
    return None


def place_label(code: str | None) -> str | None:
    return f"{STATES[code]} ({code})" if code in STATES else None


def normalize(value) -> str:
    """Case, spacing and punctuation-insensitive form, for duplicate keys and name comparison."""
    return re.sub(r"[^a-z0-9]", "", str(value).casefold())
