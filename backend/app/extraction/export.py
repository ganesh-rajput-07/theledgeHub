"""Approved records out as Excel, CSV or JSON: the standard layout, or a saved template (the customer's own
columns, order and headings). A template with any line-item column gives one row per invoice line."""

import csv
import io
import json
import math
from dataclasses import dataclass
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.extraction.schema import DocumentSchema

ITEM_PREFIX = "item."


class ExportError(Exception):
    """The export can't be made as asked (e.g. a saved template names a column that no longer exists)."""


@dataclass(frozen=True)
class Column:
    key: str
    label: str
    type: str  # text, amount, date, number, percent, gstin
    level: str = "document"  # or "item": one row per line item


ITEM_COLUMN_SPECS = (
    Column("item.description", "Item description", "text", "item"),
    Column("item.hsn", "HSN/SAC", "text", "item"),
    Column("item.qty", "Qty", "number", "item"),
    Column("item.rate", "Rate", "amount", "item"),
    Column("item.discount", "Discount", "amount", "item"),
    Column("item.discount_pct", "Discount %", "percent", "item"),
    Column("item.gst_rate", "GST %", "percent", "item"),
    Column("item.amount", "Item amount", "amount", "item"),
)


def columns_for(schema: DocumentSchema) -> list[Column]:
    """Every column a template may use for this document type."""
    return [
        *(Column(f.key, f.label, f.type) for f in schema.fields),
        Column("source_file", "Source file", "text"),
        Column("approved_on", "Approved on", "date"),
        *ITEM_COLUMN_SPECS,
    ]


def default_columns(schema: DocumentSchema) -> list[tuple[str, str]]:
    return [(c.key, c.label) for c in columns_for(schema) if c.level == "document"]


def _cell(column: Column, value):
    """The typed value: real numbers and dates, so spreadsheets can sum and sort them."""
    if value is None or value == "":
        return None
    if column.type == "date" and isinstance(value, str):
        try:
            return date.fromisoformat(value)
        except ValueError:
            return value
    if column.type in ("amount", "number", "percent") and isinstance(value, str):
        try:
            number = float(value.replace(",", ""))
        except ValueError:
            return value
        # float() also accepts "nan", "inf" and "1_000": keep such text as text rather than an invalid number.
        return number if math.isfinite(number) and "_" not in value else value
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def table(
    schema: DocumentSchema, rows: list[tuple], items: list[list[dict]], chosen: list[tuple[str, str]]
) -> tuple[list[Column], list[list]]:
    """(columns, records) for the chosen (key, heading) pairs. `rows` are (source filename, values, approval date)."""
    catalog = {c.key: c for c in columns_for(schema)}
    if missing := [key for key, _ in chosen if key not in catalog]:
        raise ExportError(
            f"This template uses column(s) that no longer exist ({', '.join(missing)}). Edit the template and save it."
        )
    columns = [Column(key, heading, catalog[key].type, catalog[key].level) for key, heading in chosen]
    per_line = any(c.level == "item" for c in columns)
    records = []
    for (filename, values, approved), lines in zip(rows, items, strict=True):
        document = {**values, "source_file": filename, "approved_on": approved}
        for line in (lines or [{}]) if per_line else [{}]:
            records.append(
                [
                    _cell(c, line.get(c.key.removeprefix(ITEM_PREFIX)) if c.level == "item" else document.get(c.key))
                    for c in columns
                ]
            )
    return columns, records


def _csv_safe(value):
    """A text cell starting with = + - @ (or a tab / carriage return) would run as a formula when the CSV is
    opened in Excel; values come from uploaded documents, so such text is prefixed with an apostrophe."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    if isinstance(value, float):
        return f"{value:.6f}".rstrip("0").rstrip(".")  # plain digits: no exponent, no thousands separators
    if isinstance(value, date):
        return value.isoformat()
    return value


def to_csv(columns: list[Column], records: list[list]) -> bytes:
    """UTF-8 with a byte-order mark, so Excel shows ₹ and Indian-language names correctly."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([_csv_safe(c.label) for c in columns])
    writer.writerows([[_csv_safe(v) for v in record] for record in records])
    return buffer.getvalue().encode("utf-8-sig")


def _json_value(value):
    return value.isoformat() if isinstance(value, date) else value


def to_json(
    schema: DocumentSchema, rows: list[tuple], items: list[list[dict]], chosen: list[tuple[str, str]] | None
) -> bytes:
    """Standard layout: one object per document, keyed by field, with its line items nested. With a template:
    one object per row, keyed by the template's headings."""
    if chosen is None:
        out = [
            {
                **{f.key: _json_value(_cell(Column(f.key, f.label, f.type), values.get(f.key))) for f in schema.fields},
                "source_file": filename,
                "approved_on": _json_value(approved),
                "line_items": lines,
            }
            for (filename, values, approved), lines in zip(rows, items, strict=True)
        ]
    else:
        columns, records = table(schema, rows, items, chosen)
        out = [{c.label: _json_value(v) for c, v in zip(columns, record, strict=True)} for record in records]
    return json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False).encode()


def templated_xlsx(schema: DocumentSchema, rows: list[tuple], items: list[list[dict]], chosen) -> bytes:
    columns, records = table(schema, rows, items, chosen)
    book = Workbook()
    sheet = book.active
    sheet.title = schema.name[:31]
    sheet.append([c.label for c in columns])
    _plain(sheet)  # headings are typed by admins but opened by everyone: "=..." must never become a formula
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for record in records:
        sheet.append(record)
        _plain(sheet)
    for index, column in enumerate(columns, 1):
        letter = get_column_letter(index)
        for cell in sheet[letter][1:]:
            if column.type == "amount":
                cell.number_format = "#,##0.00"
            elif column.type == "date":
                cell.number_format = "dd-mmm-yyyy"
        sheet.column_dimensions[letter].width = min(max(len(column.label) + 2, 14), 40)
    sheet.freeze_panes = "A2"
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _plain(sheet) -> None:
    for cell in sheet[sheet.max_row]:
        if isinstance(cell.value, str):
            cell.data_type = "s"


def to_xlsx(schema: DocumentSchema, rows: list[tuple], items: list[list[dict]] | None = None) -> bytes:
    """One sheet of approved records: typed cells (real numbers and dates) so Excel can sum and sort them.
    `rows` are (source filename, values, approval date)."""
    book = Workbook()
    sheet = book.active
    sheet.title = schema.name[:31]
    sheet.append([spec.label for spec in schema.fields] + ["Source file", "Approved on"])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for filename, values, approved in rows:
        record = []
        for spec in schema.fields:
            value = values.get(spec.key)
            if spec.type == "date" and isinstance(value, str):
                try:
                    value = date.fromisoformat(value)
                except ValueError:
                    pass
            record.append(value)
        sheet.append([*record, filename, approved])
        # Values come from uploaded documents (and the filename from the uploader), so they are untrusted.
        # openpyxl stores any string starting with "=" as a formula, which would let a crafted invoice put a
        # live formula (e.g. a HYPERLINK that leaks neighbouring cells) into the accountant's workbook.
        # Forcing the string type keeps every such value as plain text.
        for cell in sheet[sheet.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"
    for index, spec in enumerate(schema.fields, 1):
        letter = get_column_letter(index)
        for cell in sheet[letter][1:]:
            if spec.type == "amount":
                cell.number_format = "#,##0.00"
            elif spec.type == "date":
                cell.number_format = "dd-mmm-yyyy"
        sheet.column_dimensions[letter].width = max(len(spec.label), 18)
    sheet.column_dimensions[get_column_letter(len(schema.fields) + 1)].width = 28
    sheet.freeze_panes = "A2"
    if items and any(items):
        _items_sheet(book, rows, items)
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


ITEM_COLUMNS = (
    ("description", "Description", 40),
    ("hsn", "HSN/SAC", 12),
    ("qty", "Qty", 10),
    ("rate", "Rate", 14),
    ("gst_rate", "GST %", 8),
    ("amount", "Amount", 16),
)


def _items_sheet(book: Workbook, rows: list[tuple], items: list[list[dict]]) -> None:
    """A second sheet with one row per invoice line: what a CA needs for HSN-wise summaries and Tally entries."""
    sheet = book.create_sheet("Line items")
    sheet.append(["Invoice number", "Vendor", "Vendor GSTIN", *(label for _, label, _ in ITEM_COLUMNS), "Source file"])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for (filename, values, *_rest), lines in zip(rows, items, strict=True):
        for line in lines:
            sheet.append(
                [
                    values.get("invoice_number"),
                    values.get("vendor_name"),
                    values.get("vendor_gstin"),
                    *(line.get(key) for key, _, _ in ITEM_COLUMNS),
                    filename,
                ]
            )
            _plain(sheet)
    for index, width in enumerate([18, 30, 18, *(w for _, _, w in ITEM_COLUMNS), 28], 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    for row in sheet.iter_rows(min_row=2):
        row[6].number_format = row[8].number_format = "#,##0.00"
    sheet.freeze_panes = "A2"
