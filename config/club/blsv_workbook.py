from datetime import date
from io import BytesIO

import xlwt

VERIFIED_YEAR = 2027
MAX_ROWS = 65535
HEADERS = (
    "Titel",
    "Name",
    "Vorname",
    "Namenszusatz",
    "Geschlecht",
    "Geburtsdatum",
    "Spartennummer",
)


def workbook(cutoff: date, rows: list[tuple[str, ...]]) -> bytes:
    if cutoff.year != VERIFIED_YEAR or len(rows) > MAX_ROWS:
        raise ValueError("Unsupported BLSV return")
    book = xlwt.Workbook()
    sheet = book.add_sheet("blsv-export")
    for column, header in enumerate(HEADERS):
        sheet.col(column).width = 22 * 256
        sheet.write(0, column, header)
    for index, row in enumerate(rows, start=1):
        for column, value in enumerate(row):
            sheet.write(index, column, value)
    output = BytesIO()
    book.save(output)
    return output.getvalue()
