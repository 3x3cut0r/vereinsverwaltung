from datetime import date
from unittest import TestCase

import xlrd

from config.club.blsv_workbook import workbook


class WorkbookTests(TestCase):
    def test_multiple_sports_match_verified_sheet(self) -> None:
        person = ("", "=Example", "Mika", "", "d", "01.02.1999")
        rows: list[tuple[str, ...]] = [(*person, code) for code in ("009", "34")]
        data = workbook(date(2027, 1, 31), rows)
        book = xlrd.open_workbook(file_contents=data)
        self.assertEqual(book.sheet_names(), ["blsv-export"])
        sheet = book.sheet_by_index(0)
        self.assertEqual(
            sheet.row_values(0),
            [
                "Titel",
                "Name",
                "Vorname",
                "Namenszusatz",
                "Geschlecht",
                "Geburtsdatum",
                "Spartennummer",
            ],
        )
        self.assertEqual([tuple(sheet.row_values(i)) for i in range(1, sheet.nrows)], rows)

    def test_unverified_year_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            workbook(date(2028, 1, 31), [])
