import asyncio
import re
from io import BytesIO

import asyncpg
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font

from app.repositories.admin_content_gap_export import list_content_gaps

INVALID_XML_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


async def export_content_gaps(pool: asyncpg.Pool) -> bytes:
    rows = await list_content_gaps(pool)
    return await asyncio.to_thread(_build_workbook, rows)


def _build_workbook(rows: list[asyncpg.Record]) -> bytes:
    workbook = Workbook(write_only=True)
    sections = [
        ("company", "Компании", ("ID", "Компания", "Телефон", "Email")),
        ("specialist", "Специалисты", ("ID", "Специалист", "Телефон", "Email")),
    ]
    header_font = Font(name="Arial", bold=True)
    body_font = Font(name="Arial")

    for section, title, headings in sections:
        sheet = workbook.create_sheet(title)
        sheet.freeze_panes = "A2"
        for column, width in zip("ABCD", (12, 42, 22, 44), strict=True):
            sheet.column_dimensions[column].width = width

        header = [WriteOnlyCell(sheet, value=value) for value in headings]
        for cell in header:
            cell.font = header_font
        sheet.append(header)

        row_count = 1
        for row in rows:
            if row["section"] != section:
                continue
            cells = [WriteOnlyCell(sheet, value=row["id"])]
            for field in ("name", "phone", "contact"):
                value = row[field]
                cell = WriteOnlyCell(sheet, value=INVALID_XML_CHARACTERS.sub("", value) if value else None)
                # Пользовательские значения в Excel должны оставаться текстом.
                cell.data_type = "s"
                cells.append(cell)
            for cell in cells:
                cell.font = body_font
            sheet.append(cells)
            row_count += 1
        sheet.auto_filter.ref = f"A1:D{row_count}"

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
