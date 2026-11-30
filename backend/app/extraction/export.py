import io
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app.extraction.schema import DocumentSchema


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
