import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256

from django.http import QueryDict

CHOICES = {
    "": "Bitte zuordnen",
    "uid": "Quell-ID",
    "number": "Mitgliedsnummer",
    "first_name": "Vorname",
    "last_name": "Nachname",
    "start": "Eintritt",
    "end": "Austritt",
    "department": "Abteilung",
    "note": "Allgemeine Notiz",
    "interruption": "Zwischenzeitlich ausgetreten",
    "payer_uid": "Quell-ID des Zahlers (Prüfhinweis)",
    "coverage": "Altdeckung (Prüfhinweis)",
    "ignore": "Nicht übernehmen",
}
REQUIRED = ("uid", "number", "first_name", "last_name", "start")


@dataclass
class ImportRow:
    line: int
    uid: str
    number: str
    first_name: str
    last_name: str
    start: date
    end: date | None
    departments: list[str]
    note: str
    interruption: str
    payer_uid: str
    coverage: str
    fingerprint: str
    existing: bool = False
    references: tuple[int, ...] = ()


@dataclass(frozen=True)
class Column:
    index: int
    header: str
    selected: str


def _date(value: str) -> date:
    if re.fullmatch(r"\d{2}\.\d{2}\.\d{4}", value):
        return datetime.strptime(value, "%d.%m.%Y").date()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError
    return date.fromisoformat(value)


def _row(line: int, columns: list[Column], values: list[str]) -> ImportRow:
    fields: dict[str, str] = {}
    departments = []
    for column, value in zip(columns, values, strict=True):
        key = column.selected
        if key == "department":
            if value.strip():
                departments.append(value.strip())
        elif key != "ignore":
            fields[key] = value if key in {"note", "coverage", "interruption"} else value.strip()
    if not all(fields[key] for key in REQUIRED):
        raise ValueError("Pflichtangabe fehlt.")
    if len(fields["number"]) > 64 or any(
        len(fields.get(key, "")) > 100 for key in ("uid", "first_name", "last_name", "payer_uid")
    ):
        raise ValueError("Name oder Kennung zu lang.")
    if len(set(departments)) != len(departments):
        raise ValueError("Abteilung mehrfach angegeben.")
    try:
        start = _date(fields["start"])
        end = _date(fields["end"]) if fields.get("end") else None
        interruption = fields.get("interruption", "")
        if interruption:
            match = re.fullmatch(r"\s*([\d.-]+)\s*\(([\d.-]+)\)\s*", interruption)
            if not match or _date(match[1]) >= _date(match[2]):
                raise ValueError
    except ValueError:
        raise ValueError("Datum oder Unterbrechung prüfen.") from None
    if end and end < start:
        raise ValueError("Austritt vor Eintritt.")
    fingerprint = sha256(json.dumps([fields, departments], sort_keys=True).encode()).hexdigest()
    return ImportRow(
        line,
        fields["uid"],
        fields["number"],
        fields["first_name"],
        fields["last_name"],
        start,
        end,
        departments,
        fields.get("note", ""),
        interruption,
        fields.get("payer_uid", ""),
        fields.get("coverage", ""),
        fingerprint,
    )


def map_table(
    table: list[list[str]], data: QueryDict
) -> tuple[list[Column], list[ImportRow], list[str]]:
    columns = []
    rows = []
    errors = []
    valid_mapping_keys = {f"map_{index}" for index in range(len(table[0]))}
    if any(
        key.startswith("map_") and (key not in valid_mapping_keys or len(values) != 1)
        for key, values in data.lists()
    ):
        errors.append("Ungültiger oder mehrfach übermittelter Spaltenindex.")
    for index, header in enumerate(table[0]):
        default = header.strip().lower()
        selected = data.get(f"map_{index}", default if default in CHOICES else "")
        if not selected or selected not in CHOICES:
            errors.append(f"Spalte {index + 1}: Bitte zuordnen oder ausdrücklich auslassen.")
        columns.append(Column(index, header, selected))
    keys = [column.selected for column in columns]
    for key in CHOICES.keys() - {"", "department", "ignore"}:
        if keys.count(key) > 1 or (key in REQUIRED and key not in keys):
            errors.append(f"{CHOICES[key]}: eindeutige Spaltenzuordnung erforderlich.")
    if not errors:
        for line, values in enumerate(table[1:], 2):
            try:
                rows.append(_row(line, columns, values))
            except ValueError as error:
                errors.append(f"Zeile {line}: {error}")
    return columns, rows, errors
