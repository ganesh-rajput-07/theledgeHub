"""The page as rows of cells with positions, so the reader can find a value to the right of or below its label.

Digital PDFs give text with exact positions; scans give OCR boxes; plain text (DOCX/TXT) gets synthetic positions
from column spacing. All three become the same `Cell` / `Row` model.
"""

import re
import unicodedata
from dataclasses import dataclass, field

import pymupdf


@dataclass(frozen=True)
class Cell:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    page: int = 0
    size: float = 0.0  # font size when known (bigger = more prominent, e.g. the supplier's name)
    bold: bool = False

    @property
    def height(self) -> float:
        return max(1.0, self.y1 - self.y0)

    def overlaps_x(self, other: "Cell", slack: float = 4.0) -> bool:
        return self.x0 - slack < other.x1 and other.x0 < self.x1 + slack


@dataclass
class Row:
    cells: list[Cell] = field(default_factory=list)

    @property
    def page(self) -> int:
        return self.cells[0].page

    @property
    def y0(self) -> float:
        return min(c.y0 for c in self.cells)

    @property
    def y1(self) -> float:
        return max(c.y1 for c in self.cells)

    @property
    def text(self) -> str:
        return " | ".join(c.text for c in self.cells)


@dataclass
class Layout:
    rows: list[Row]
    page_heights: dict[int, float] = field(default_factory=dict)

    @property
    def text(self) -> str:
        return "\n".join(row.text for row in self.rows)

    def page_count(self) -> int:
        return max((row.page for row in self.rows), default=0) + 1

    def relative_y(self, row: Row) -> float:
        """0 at the top of the row's page, 1 at the bottom."""
        height = self.page_heights.get(row.page) or max((r.y1 for r in self.rows if r.page == row.page), default=1)
        return row.y0 / max(1.0, height)


def clean(text: str) -> str:
    """Ligatures (ﬁ ﬂ ﬀ), full-width digits and odd spaces as plain text; the rupee sign is kept."""
    text = unicodedata.normalize("NFKC", text).replace("\u00a0", " ").replace("\u200b", "")
    if any(ord(ch) > 127 for ch in text):  # OCR accents on Latin letters ('Logístícs'); Indic scripts untouched
        text = "".join(
            unicodedata.normalize("NFKD", ch)[0] if "LATIN" in unicodedata.name(ch, "") else ch for ch in text
        )
    return re.sub(r"\s+", " ", text).strip()


def _group_rows(cells: list[Cell]) -> list[Row]:
    """Cells whose vertical centres are within half a line height of a row's centre share that row. The row's
    centre is the mean of its cells' centres, so a row never grows to swallow the next line (skewed scans)."""
    rows: list[Row] = []
    centres: list[tuple[float, float]] = []  # (mean centre, mean height) per row
    for cell in sorted(cells, key=lambda c: (c.page, (c.y0 + c.y1) / 2, c.x0)):
        centre = (cell.y0 + cell.y1) / 2
        best, best_distance = None, None
        for index in range(max(0, len(rows) - 6), len(rows)):
            row = rows[index]
            if row.page != cell.page:
                continue
            row_centre, row_height = centres[index]
            distance = abs(centre - row_centre)
            if distance <= 0.45 * min(cell.height, row_height) and (best_distance is None or distance < best_distance):
                best, best_distance = index, distance
        if best is None:
            rows.append(Row([cell]))
            centres.append((centre, cell.height))
        else:
            row = rows[best]
            row.cells.append(cell)
            n = len(row.cells)
            centres[best] = ((centres[best][0] * (n - 1) + centre) / n, (centres[best][1] * (n - 1) + cell.height) / n)
    for row in rows:
        row.cells.sort(key=lambda c: c.x0)
    rows.sort(key=lambda r: (r.page, r.y0))
    return rows


def from_pdf_page(page: pymupdf.Page, index: int) -> list[Cell]:
    """Each PDF text line is a cell, split where a wide gap separates its spans (tab-aligned columns)."""
    cells: list[Cell] = []
    for block in page.get_text("dict", sort=True)["blocks"]:
        for line in block.get("lines", ()):
            if line.get("dir", (1, 0))[0] < 0.9:  # vertical or rotated text: watermarks, side notes
                continue
            group: list[dict] = []

            def flush(group: list[dict]) -> None:
                text = clean("".join(s["text"] for s in group))
                if text:
                    cells.append(
                        Cell(
                            text,
                            min(s["bbox"][0] for s in group),
                            min(s["bbox"][1] for s in group),
                            max(s["bbox"][2] for s in group),
                            max(s["bbox"][3] for s in group),
                            index,
                            max(s["size"] for s in group),
                            any(s["flags"] & 16 or "bold" in s["font"].lower() for s in group),
                        )
                    )

            for span in line["spans"]:
                if group and span["bbox"][0] - group[-1]["bbox"][2] > 1.5 * span["size"]:
                    flush(group)
                    group = []
                group.append(span)
            if group:
                flush(group)
    return _split_wide_gaps(cells)


def _split_wide_gaps(cells: list[Cell]) -> list[Cell]:
    """Text aligned with runs of spaces ('Invoice No: 12      Date: 1/4/24') becomes separate cells."""
    out: list[Cell] = []
    for cell in cells:
        parts = [p for p in re.split(r"\s{3,}|\t+", cell.text) if p.strip()]
        if len(parts) < 2:
            out.append(cell)
            continue
        width = (cell.x1 - cell.x0) / max(1, len(cell.text))
        position = 0
        for part in parts:
            start = cell.text.index(part, position)
            position = start + len(part)
            out.append(
                Cell(
                    part.strip(),
                    cell.x0 + start * width,
                    cell.y0,
                    cell.x0 + position * width,
                    cell.y1,
                    cell.page,
                    cell.size,
                    cell.bold,
                )
            )
    return out


def from_ocr(items: list[tuple[str, tuple[float, float, float, float]]], index: int) -> list[Cell]:
    """OCR lines with their boxes (in page points) as cells."""
    return _split_wide_gaps(
        [Cell(clean(text), *box, index, size=box[3] - box[1]) for text, box in items if clean(text)]
    )


def from_text(text: str) -> Layout:
    """Plain text: one row per line, cells split at runs of spaces/tabs or '|', positions from character columns."""
    rows: list[Row] = []
    for number, line in enumerate(text.splitlines()):
        cells = []
        for match in re.finditer(r"[^|\t]+?(?=\s{3,}|\t|\||$)", line):
            part = clean(match.group())
            if part:
                start = match.start() + (len(match.group()) - len(match.group().lstrip()))
                cells.append(Cell(part, start * 6.0, number * 14.0, (start + len(part)) * 6.0, number * 14.0 + 10))
        if cells:
            rows.append(Row(cells))
    return Layout(rows, {0: max(1.0, len(text.splitlines()) * 14.0)})


def build(pages: list[list[Cell]], heights: dict[int, float]) -> Layout:
    return Layout(_group_rows([cell for page in pages for cell in page]), heights)
