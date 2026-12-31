"""Read text-only upload tables, including their header row."""

import json
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

from django.core.exceptions import ValidationError
from django.views.decorators.debug import sensitive_variables

from . import spreadsheet_reader as reader

CSV_FIELDS = {
    delimiter: re.compile(r'"((?:[^"]|"")*+)"|([^"\r\n' + delimiter + r"]*+)")
    for delimiter in (";", ",")
}


def _csv_rows(text: str, delimiter: str) -> Iterator[list[str]]:
    match_field = CSV_FIELDS[delimiter].match
    pos = 0
    while pos < len(text):
        row = []
        while True:
            match = match_field(text, pos)
            if match is None:
                raise reader.Rejected(reader.Error.INVALID_CSV)
            quoted, plain = match.groups()
            row.append(reader.check_text(plain if quoted is None else quoted.replace('""', '"')))
            if len(row) > reader.MAX_COLS:
                raise reader.Rejected(reader.Error.COLUMNS)

            pos = match.end()
            if pos == len(text):
                break
            separator = text[pos]
            pos += 1
            if separator == delimiter:
                continue
            if separator not in "\r\n":
                raise reader.Rejected(reader.Error.INVALID_CSV)
            if separator == "\r" and text[pos : pos + 1] == "\n":
                pos += 1
            break
        yield row


def _read_csv(content: bytes) -> list[list[str]]:
    try:
        text = content.decode("utf-8-sig", errors="strict")
    except UnicodeError:
        raise reader.Rejected(reader.Error.ENCODING) from None
    if "\x00" in text:
        raise reader.Rejected(reader.Error.CHARACTERS)

    # Infer the separator from the header only, never from quoted text or the body.
    candidates = []
    errors = []
    for delimiter in CSV_FIELDS:
        rows = _csv_rows(text, delimiter)
        try:
            candidates.append((next(rows, []), rows))
        except reader.Rejected as exc:
            errors.append(exc.code)
    delimited = [(header, rows) for header, rows in candidates if len(header) > 1]
    if len(delimited) > 1:
        raise reader.Rejected(reader.Error.INVALID_CSV)
    if not delimited and reader.Error.COLUMNS in errors:
        raise reader.Rejected(reader.Error.COLUMNS)
    if not candidates:
        raise reader.Rejected(
            next(
                (code for code in errors if code != reader.Error.INVALID_CSV),
                reader.Error.INVALID_CSV,
            )
        )
    header, rows = (delimited or candidates)[0]
    if not any(header):
        raise reader.Rejected(reader.Error.HEADER)
    result = [header]
    for row in rows:
        if len(result) == reader.MAX_ROWS:
            raise reader.Rejected(reader.Error.ROWS)
        if len(row) != len(header):
            raise reader.Rejected(reader.Error.COLUMNS)
        result.append(row)
    return result


@sensitive_variables()
def _read_spreadsheet(kind: str, content: bytes) -> list[list[str]]:
    script = Path(reader.__file__).resolve()
    try:
        worker = subprocess.run(
            [sys.executable, "-I", "-B", str(script), kind],
            input=content,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={},
            cwd="/",
            close_fds=True,
            timeout=8,
            check=False,
        )
        if worker.returncode:
            raise reader.Rejected(reader.Error(worker.returncode))
        if len(worker.stdout) > reader.MAX_OUTPUT:
            raise reader.Rejected(reader.Error.OUTPUT)
        payload: object = json.loads(worker.stdout)
    except OSError, ValueError, RecursionError, subprocess.SubprocessError:
        raise reader.Rejected(reader.Error.INVALID_EXCEL) from None

    if not isinstance(payload, list):
        raise reader.Rejected(reader.Error.INVALID_EXCEL)
    if len(payload) > reader.MAX_ROWS:
        raise reader.Rejected(reader.Error.ROWS)
    table: list[list[str]] = []
    for raw_row in payload:
        if not isinstance(raw_row, list):
            raise reader.Rejected(reader.Error.INVALID_EXCEL)
        if len(raw_row) > reader.MAX_COLS or (table and len(raw_row) != len(table[0])):
            raise reader.Rejected(reader.Error.COLUMNS)
        row: list[str] = []
        for cell in raw_row:
            if not isinstance(cell, str):
                raise reader.Rejected(reader.Error.TEXT_ONLY)
            row.append(reader.check_text(cell))
        table.append(row)
    if not table or not any(table[0]):
        raise reader.Rejected(reader.Error.HEADER)
    return table


@sensitive_variables("filename", "content")
def read_table(filename: str, content: bytes) -> list[list[str]]:
    """Return the header and data rows without coercing cell values."""
    kind = filename.rpartition(".")[2].lower() if "." in filename else ""
    if kind not in {"csv", "xlsx", "xls"}:
        raise ValidationError("Dieses Dateiformat wird nicht unterstützt. Erlaubt: CSV, XLSX, XLS.")
    if len(content) > reader.MAX_INPUT:
        raise ValidationError("Die Datei ist zu groß. Erlaubt ist höchstens 1 MiB.")
    try:
        if kind == "csv":
            return _read_csv(content)
        return _read_spreadsheet(kind, content)
    except reader.Rejected as exc:
        raise ValidationError(reader.MESSAGES[exc.code]) from None
