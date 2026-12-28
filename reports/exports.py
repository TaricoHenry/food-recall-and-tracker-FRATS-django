import csv
import io
from datetime import date, datetime
from decimal import Decimal

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter


def safe_text(value):
    """Stops text such as =HYPERLINK(...) from running as a formula when a spreadsheet opens it."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value


def csv_cell(value):
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        # Excel turns 00742 into 742 unless it is written this way (FR-012).
        if value.isdigit() and (value[0] == "0" and len(value) > 1 or len(value) > 11):
            return f'="{value}"'
        return safe_text(value)
    return value


def to_csv(meta, columns, rows):
    out = io.StringIO()
    writer = csv.writer(out)
    for line in meta:
        writer.writerow([csv_cell(x) for x in line])
    writer.writerow([])
    writer.writerow(columns)
    for row in rows:
        writer.writerow([csv_cell(v) for v in row])
    return ("\ufeff" + out.getvalue()).encode("utf-8")


def to_xlsx(title, meta, columns, rows):
    book = Workbook()
    sheet = book.active
    sheet.title = title[:31]
    for line in meta:
        sheet.append(line)
    sheet.append([])
    sheet.append(columns)
    head = sheet.max_row
    for cell in sheet[head]:
        cell.font = Font(bold=True)
    widths = [len(c) for c in columns]
    for row in rows:
        sheet.append(row)
        for i, value in enumerate(row):
            cell = sheet.cell(sheet.max_row, i + 1)
            if isinstance(value, str):
                cell.data_type = "s"  # never a formula
            elif isinstance(value, Decimal):
                cell.number_format = "#,##0.###"
            widths[i] = min(60, max(widths[i], len(str(value))))
    for i, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(i)].width = width + 2
    sheet.freeze_panes = sheet.cell(head + 1, 1)
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
