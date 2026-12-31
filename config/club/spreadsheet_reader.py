"""Bounded Excel reader and its subprocess protocol; no Django imports."""

import json
import os
import sys
from collections.abc import Iterable
from enum import IntEnum
from io import BytesIO
from struct import unpack_from
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

MAX_INPUT = 1024 * 1024
MAX_ROWS = 5000
MAX_COLS = 100
MAX_CHARS = 4096
MAX_OUTPUT = 16 * MAX_INPUT
MAX_ZIP_ENTRIES = 256
MAX_ZIP_ENTRY = 8 * MAX_INPUT
MAX_ZIP_EXPANDED = 16 * MAX_INPUT
MAX_ZIP_RATIO = 200


class Error(IntEnum):
    INVALID_EXCEL = 10
    INVALID_CSV = 11
    ENCODING = 12
    CHARACTERS = 13
    HEADER = 14
    ROWS = 15
    COLUMNS = 16
    FIELD_SIZE = 17
    SHEETS = 18
    TEXT_ONLY = 19
    FORMULA = 20
    ACTIVE_CONTENT = 21
    ARCHIVE = 22
    OUTPUT = 23


MESSAGES = {
    Error.INVALID_EXCEL: "Die Excel-Datei ist ungültig, beschädigt oder nicht lesbar.",
    Error.INVALID_CSV: "Das CSV-Format ist ungültig oder das Trennzeichen ist nicht eindeutig.",
    Error.ENCODING: "Die CSV-Datei hat keine gültige UTF-8-Kodierung.",
    Error.CHARACTERS: "Die Datei enthält unzulässige Zeichen, etwa Nullzeichen.",
    Error.HEADER: "Die Tabelle enthält keine Kopfzeile.",
    Error.ROWS: "Die Tabelle darf einschließlich Kopfzeile höchstens 5000 Zeilen enthalten.",
    Error.COLUMNS: "Alle Zeilen müssen gleich viele Spalten enthalten, höchstens 100.",
    Error.FIELD_SIZE: "Ein Feld darf höchstens 4096 Zeichen enthalten.",
    Error.SHEETS: "Die Excel-Datei muss genau ein Tabellenblatt enthalten.",
    Error.TEXT_ONLY: "Excel-Zellen dürfen nur Textwerte enthalten oder leer sein.",
    Error.FORMULA: "Formeln sind in Excel-Dateien nicht erlaubt.",
    Error.ACTIVE_CONTENT: "Makros, eingebettete Objekte und externe Verknüpfungen sind nicht erlaubt.",
    Error.ARCHIVE: "Das XLSX-Archiv ist ungültig oder überschreitet die zulässige Größe.",
    Error.OUTPUT: "Die entpackten Tabellenwerte sind zu groß.",
}


class Rejected(Exception):
    def __init__(self, code: Error) -> None:
        super().__init__(code)
        self.code = code


def check_text(value: str) -> str:
    if len(value) > MAX_CHARS:
        raise Rejected(Error.FIELD_SIZE)
    if "\x00" in value:
        raise Rejected(Error.CHARACTERS)
    return value


def _rectangle(rows: Iterable[list[str]]) -> list[list[str]]:
    table: list[list[str]] = []
    width = 0
    for row in rows:
        if len(table) >= MAX_ROWS:
            raise Rejected(Error.ROWS)
        if len(row) > MAX_COLS:
            raise Rejected(Error.COLUMNS)
        width = max(width, len(row))
        table.append(row)
    if not table or not any(table[0]):
        raise Rejected(Error.HEADER)
    return [row + [""] * (width - len(row)) for row in table]


ACTIVE_XLSX_PARTS = (
    "vbaproject",
    "vbadata",
    "macroenabled",
    "macrosheet",
    "externallink",
    "activex",
    "oleobject",
    "/embeddings/",
)
FORMULA_XML_TAGS = {
    "f",
    "formula",
    "formula1",
    "formula2",
    "calculatedcolumnformula",
    "totalsrowformula",
}


def _check_xlsx_archive(content: bytes) -> None:
    from defusedxml.ElementTree import fromstring

    with ZipFile(BytesIO(content)) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ZIP_ENTRIES:
            raise Rejected(Error.ARCHIVE)
        seen = set()
        expanded = 0
        for entry in entries:
            name = entry.filename.casefold()
            if any(part in name for part in ACTIVE_XLSX_PARTS):
                raise Rejected(Error.ACTIVE_CONTENT)
            if (
                name in seen
                or entry.orig_filename != entry.filename
                or "\\" in name
                or any(part in {"", ".", ".."} for part in name.rstrip("/").split("/"))
                or entry.flag_bits & 1
                or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}
                or entry.file_size > MAX_ZIP_ENTRY
                or entry.file_size > max(65536, entry.compress_size * MAX_ZIP_RATIO)
            ):
                raise Rejected(Error.ARCHIVE)
            seen.add(name)
            expanded += entry.file_size
            if expanded > MAX_ZIP_EXPANDED:
                raise Rejected(Error.ARCHIVE)

        for entry in entries:
            if entry.is_dir():
                continue
            name = entry.filename.casefold()
            # Only XML parts are needed for a text table, and every part is preflighted.
            if not name.endswith((".xml", ".rels")):
                raise Rejected(Error.ARCHIVE)
            root = fromstring(archive.read(entry), forbid_dtd=True)
            for element in root.iter():
                tag = element.tag.rsplit("}", 1)[-1].casefold()
                if tag in FORMULA_XML_TAGS:
                    raise Rejected(Error.FORMULA)
                if tag in {"externalreference", "externalreferences", "oleobjects"}:
                    raise Rejected(Error.ACTIVE_CONTENT)
                if tag in {"relationship", "override", "default"}:
                    for attr in ("Type", "Target", "ContentType", "PartName"):
                        value = element.get(attr, "").casefold()
                        if any(part in value for part in ACTIVE_XLSX_PARTS):
                            raise Rejected(Error.ACTIVE_CONTENT)
                    target = element.get("Target", "")
                    if (
                        element.get("TargetMode", "Internal").casefold() != "internal"
                        or target.startswith("//")
                        or ":" in target.split("/", 1)[0]
                    ):
                        raise Rejected(Error.ACTIVE_CONTENT)


def _read_xlsx(content: bytes) -> list[list[str]]:
    os.environ["OPENPYXL_LXML"] = "False"
    os.environ["OPENPYXL_DEFUSEDXML"] = "True"
    from openpyxl import DEFUSEDXML, LXML, load_workbook

    if not DEFUSEDXML or LXML:
        raise Rejected(Error.INVALID_EXCEL)
    _check_xlsx_archive(content)
    book = load_workbook(BytesIO(content), read_only=True, data_only=False, keep_links=False)
    try:
        if len(book.sheetnames) != 1 or len(book.worksheets) != 1:
            raise Rejected(Error.SHEETS)
        sheet = book.worksheets[0]
        sheet.reset_dimensions()

        def rows() -> Iterable[list[str]]:
            for index, cells in enumerate(sheet.iter_rows(min_row=1, min_col=1), start=1):
                if index > MAX_ROWS:
                    raise Rejected(Error.ROWS)
                if len(cells) > MAX_COLS:
                    raise Rejected(Error.COLUMNS)
                row = []
                for cell in cells:
                    if cell.data_type == "f":
                        raise Rejected(Error.FORMULA)
                    if cell.value is None:
                        row.append("")
                    elif cell.data_type not in {"s", "inlineStr"} or not isinstance(
                        cell.value, str
                    ):
                        raise Rejected(Error.TEXT_ONLY)
                    else:
                        row.append(check_text(cell.value))
                yield row

        return _rectangle(rows())
    finally:
        book.close()


OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
BIFF8_GLOBALS = b"\x00\x06\x05\x00"
BIFF8_WORKSHEET = b"\x00\x06\x10\x00"
BIFF_FORMULAS = {0x0006, 0x0206, 0x0406, 0x0021, 0x0221, 0x04BC, 0x0036, 0x0236}
# NAME (may define executable names), OBJ (may carry macro bindings), OBPROJ, FILEPASS.
BIFF_UNSUPPORTED = {0x0018, 0x005D, 0x00D3, 0x002F}


def _check_biff_header(stream: bytes | memoryview) -> None:
    if stream[:2] != b"\x09\x08" or stream[4:8] != BIFF8_GLOBALS:
        raise Rejected(Error.INVALID_EXCEL)


def _check_biff_records(stream: memoryview) -> None:
    pos = 0
    sheet_offset = None
    expected_bof: bytes | None = BIFF8_GLOBALS
    in_sheet = False
    while True:
        if pos + 4 > len(stream):
            raise Rejected(Error.INVALID_EXCEL)
        record, size = unpack_from("<HH", stream, pos)
        end = pos + 4 + size
        if end > len(stream):
            raise Rejected(Error.INVALID_EXCEL)
        payload = stream[pos + 4 : end]
        if expected_bof is not None:
            if record != 0x0809 or payload[:4] != expected_bof:
                raise Rejected(Error.INVALID_EXCEL)
            expected_bof = None
        elif record in BIFF_FORMULAS:
            raise Rejected(Error.FORMULA)
        elif record in BIFF_UNSUPPORTED:
            raise Rejected(Error.ACTIVE_CONTENT)
        elif record == 0x01AE and (size != 4 or bytes(payload[2:]) != b"\x01\x04"):
            # SUPBOOK is allowed only for references to this same workbook.
            raise Rejected(Error.ACTIVE_CONTENT)
        elif record == 0x0085:
            if in_sheet or size < 8 or payload[5] != 0:
                raise Rejected(Error.ACTIVE_CONTENT)
            if sheet_offset is not None:
                raise Rejected(Error.SHEETS)
            sheet_offset = unpack_from("<I", payload)[0]
        elif record == 0x000A:
            if size != 0 or sheet_offset is None:
                raise Rejected(Error.INVALID_EXCEL)
            if not in_sheet and end == sheet_offset:
                expected_bof = BIFF8_WORKSHEET
                in_sheet = True
            elif in_sheet and not any(stream[end:]):
                return
            else:
                raise Rejected(Error.INVALID_EXCEL)
        elif record in {0x0009, 0x0209, 0x0409, 0x0809}:
            raise Rejected(Error.ACTIVE_CONTENT)
        pos = end


def _read_xls(content: bytes) -> list[list[str]]:
    import xlrd
    from xlrd.compdoc import CompDoc

    with open(os.devnull, "w") as log:
        if content.startswith(OLE_SIGNATURE):
            document = CompDoc(content, logfile=log)
            allowed = {"workbook", "\x05summaryinformation", "\x05documentsummaryinformation"}
            for entry in document.dirlist:
                if entry.etype not in {0, 5} and (
                    entry.etype != 2 or entry.name.casefold() not in allowed
                ):
                    raise Rejected(Error.ACTIVE_CONTENT)
            stream = document.get_named_stream("Workbook")
            if stream is None:
                raise Rejected(Error.INVALID_EXCEL)
            _check_biff_header(stream)
        else:
            _check_biff_header(content)

        with xlrd.open_workbook(
            file_contents=content,
            on_demand=True,
            ragged_rows=True,
            logfile=log,
        ) as book:
            if book.biff_version != 80 or not book.on_demand or book.mem is None:
                raise Rejected(Error.INVALID_EXCEL)
            _check_biff_records(memoryview(book.mem)[book.base : book.base + book.stream_len])
            if book.nsheets != 1:
                raise Rejected(Error.SHEETS)
            sheet = book.sheet_by_index(0)
            if sheet.nrows > MAX_ROWS:
                raise Rejected(Error.ROWS)
            if sheet.ncols > MAX_COLS:
                raise Rejected(Error.COLUMNS)

            def rows() -> Iterable[list[str]]:
                for index in range(sheet.nrows):
                    row = []
                    for cell in sheet.row(index):
                        if cell.ctype in {xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK}:
                            row.append("")
                        elif cell.ctype != xlrd.XL_CELL_TEXT:
                            raise Rejected(Error.TEXT_ONLY)
                        else:
                            row.append(check_text(cell.value))
                    yield row

            return _rectangle(rows())


def _deny_network_and_processes(event: str, _args: tuple[object, ...]) -> None:
    if event.startswith(("socket.", "subprocess.", "os.exec", "os.spawn", "os.fork")) or event in {
        "os.system",
        "os.posix_spawn",
    }:
        raise PermissionError


def _main() -> int:
    import resource

    try:
        for limit, cap in (
            (resource.RLIMIT_AS, 384 * MAX_INPUT),
            (resource.RLIMIT_CPU, 4),
            (resource.RLIMIT_CORE, 0),
            (resource.RLIMIT_FSIZE, 0),
            (resource.RLIMIT_NOFILE, 32),
        ):
            resource.setrlimit(limit, (cap, cap))
        sys.addaudithook(_deny_network_and_processes)
        content = sys.stdin.buffer.read(MAX_INPUT + 1)
        if len(content) > MAX_INPUT:
            return Error.INVALID_EXCEL
        parser = {"xls": _read_xls, "xlsx": _read_xlsx}[sys.argv[1]]
        table = parser(content)
        # Bound JSON amplification from shared strings before writing to the pipe.
        output = bytearray(b"[")
        for row in table:
            encoded = json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            if len(output) + len(encoded) + 2 > MAX_OUTPUT:
                return Error.OUTPUT
            if len(output) > 1:
                output.extend(b",")
            output.extend(encoded)
        output.extend(b"]")
        sys.stdout.buffer.write(output)
    except Rejected as exc:
        return exc.code
    except Exception:
        return Error.INVALID_EXCEL
    return 0


if __name__ == "__main__":
    sys.exit(_main())
