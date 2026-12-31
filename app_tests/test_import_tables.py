"""Specify the table reader contract using only synthetic, in-memory uploads."""

import re
from io import BytesIO

import pytest
from django.core.exceptions import ValidationError
from openpyxl import Workbook

from config.club.import_tables import read_table

UPLOAD_NAME = "/synthetic/private/UPLOAD_NAME_MARKER"
CELL_MARKER = "CELL_CONTENT_MARKER"
MIB = 1024 * 1024


def assert_rejected(filename: str, content: bytes, german_hint: str) -> None:
    with pytest.raises(ValidationError) as error:
        read_table(f"{UPLOAD_NAME}{filename}", content)

    message = "\n".join(error.value.messages)
    assert re.search(german_hint, message, re.IGNORECASE), message
    for detail in (
        UPLOAD_NAME,
        CELL_MARKER,
        "Traceback",
        "UnicodeDecodeError",
        "invalid start byte",
        "BadZipFile",
        "File is not a zip file",
    ):
        assert detail.casefold() not in message.casefold()


@pytest.mark.parametrize("delimiter", [";", ","], ids=["semicolon", "comma"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"], ids=["no-bom", "bom"])
def test_csv_preserves_header_and_quoted_text(delimiter: str, encoding: str) -> None:
    content = (
        f"Nummer{delimiter}Name{delimiter}Notiz\r\n"
        f'0007{delimiter}Müller{delimiter}"Erste Zeile, mit Semikolon;\nZweite ""Zeile"""\r\n'
    ).encode(encoding)

    assert read_table("members.csv", content) == [
        ["Nummer", "Name", "Notiz"],
        ["0007", "Müller", 'Erste Zeile, mit Semikolon;\nZweite "Zeile"'],
    ]


def test_csv_rejects_invalid_utf8() -> None:
    content = f"Nummer;Name\n0007;{CELL_MARKER}".encode() + b"\xff\n"

    assert_rejected(".csv", content, r"kodierung|zeichensatz|ungültig|kein gültiges")


@pytest.mark.parametrize(
    "row", [CELL_MARKER, f"0007;{CELL_MARKER};extra"], ids=["too-few", "too-many"]
)
def test_csv_rejects_inconsistent_column_counts(row: str) -> None:
    assert_rejected(".csv", f"Nummer;Name\n{row}\n".encode(), r"spalten|felder|zeile")


def test_csv_accepts_content_of_exactly_one_mib() -> None:
    header = b"A;B\n"
    row = b"a;" + b"x" * 1021 + b"\n"
    count, remainder = divmod(MIB - len(header), len(row))
    last_row = row[: remainder - 1] + b"\n"
    content = header + row * count + last_row
    assert len(content) == MIB

    assert read_table("synthetic.csv", content) == (
        [["A", "B"]] + [["a", "x" * 1021]] * count + [["a", "x" * (remainder - 3)]]
    )


def test_csv_rejects_content_over_one_mib() -> None:
    row = b"a;" + b"x" * 1021 + b"\n"
    content = b"A;B\n" + row * 1023 + row[:-4] + b"\n"
    assert len(content) == MIB + 1

    assert_rejected(".csv", content, r"dateigröße|zu groß|größer|größe")


def test_csv_rejects_more_than_5000_rows() -> None:
    content = b"Nummer;Name\n" + b"0007;Muster\n" * 5001

    assert_rejected(".csv", content, r"zeilen|datensätze")


def test_csv_accepts_exactly_100_columns() -> None:
    header = [f"Feld {index}" for index in range(1, 101)]
    row = [str(index) for index in range(1, 101)]
    content = f"{';'.join(header)}\n{';'.join(row)}\n".encode()

    assert read_table("synthetic.csv", content) == [header, row]


def test_csv_rejects_more_than_100_columns() -> None:
    header = ";".join(f"Feld {index}" for index in range(1, 102))
    row = ";".join([CELL_MARKER] * 101)

    assert_rejected(".csv", f"{header}\n{row}\n".encode(), r"spalten|felder")


def test_csv_rejects_nul_in_a_cell() -> None:
    content = f"Nummer;Name\n0007;{CELL_MARKER}\x00\n".encode()

    assert_rejected(".csv", content, r"null(zeichen|byte)|steuerzeichen|unzulässige zeichen")


@pytest.mark.parametrize("suffix", [".txt", ".xlsm", "", ".csv.txt"])
def test_rejects_unsupported_filename_formats(suffix: str) -> None:
    content = f"Nummer;Name\n0007;{CELL_MARKER}\n".encode()

    assert_rejected(suffix, content, r"datei(format|typ|endung)|unterstützt|nur .*(csv|xlsx)")


@pytest.fixture
def workbook() -> Workbook:
    book = Workbook()
    book.active.append(["Nummer", "Name", "Notiz"])
    book.active.append(["0007", "Müller", "Erste Zeile\nZweite Zeile"])
    return book


def workbook_bytes(workbook: Workbook) -> bytes:
    with BytesIO() as stream:
        workbook.save(stream)
        return stream.getvalue()


def test_xlsx_preserves_literal_text(workbook: Workbook) -> None:
    cell = workbook.active["C3"]
    cell.value = "=1+1"
    cell.data_type = "s"
    workbook.active["A3"] = "0008"
    workbook.active["B3"] = "Schäfer"

    assert read_table("members.xlsx", workbook_bytes(workbook)) == [
        ["Nummer", "Name", "Notiz"],
        ["0007", "Müller", "Erste Zeile\nZweite Zeile"],
        ["0008", "Schäfer", "=1+1"],
    ]


@pytest.mark.parametrize(
    ("value", "data_type", "german_hint"),
    [
        (f'="{CELL_MARKER}"', "f", r"formel|textwerte|nur text"),
        (7, "n", r"zahlen|numerisch|textwerte|nur text"),
        (True, "b", r"wahrheitswert|textwerte|nur text"),
    ],
    ids=["formula", "number", "boolean"],
)
def test_xlsx_rejects_non_text_cells(
    workbook: Workbook, value: str | int | bool, data_type: str, german_hint: str
) -> None:
    cell = workbook.active["A2"]
    cell.value = value
    assert cell.data_type == data_type

    assert_rejected(".xlsx", workbook_bytes(workbook), german_hint)


def test_xlsx_rejects_multiple_sheets(workbook: Workbook) -> None:
    workbook.create_sheet(CELL_MARKER).append(["Nummer", "Name", "Notiz"])

    assert_rejected(".xlsx", workbook_bytes(workbook), r"tabellenbl[aä]tt|arbeitsbl[aä]tt")


@pytest.mark.parametrize("suffix", [".xls", ".xlsx"])
def test_rejects_malformed_excel_uploads(suffix: str) -> None:
    assert_rejected(
        suffix,
        CELL_MARKER.encode(),
        r"datei(format|typ|endung)|unterstützt|ungültig|beschädigt|nicht (lesbar|gelesen)",
    )
