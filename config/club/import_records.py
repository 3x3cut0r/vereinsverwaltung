from collections import Counter
from dataclasses import dataclass
from datetime import date

from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.db import connection
from django.db.transaction import TransactionManagementError

from .import_mapping import ImportRow
from .models import (
    Affiliation,
    Department,
    ImportRecord,
    Member,
    MemberNote,
    Membership,
    NoteField,
    Person,
)

NOTE_LABEL = "Allgemeine Notiz"
INTERRUPTION_LABEL = "zwischenzeitlich ausgetreten"


def _require_atomic() -> None:
    if not connection.in_atomic_block:
        raise TransactionManagementError("Import confirmation requires an atomic transaction.")


def lock_records() -> None:
    """Keep import bindings stable through confirmation, even for absent keys."""
    _require_atomic()
    tables = ", ".join(
        connection.ops.quote_name(model._meta.db_table)
        for model in (Department, Person, Member, NoteField, ImportRecord)
    )
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {tables} IN SHARE ROW EXCLUSIVE MODE")


@dataclass
class _Bindings:
    errors: list[str]
    records: dict[str, ImportRecord]
    departments: dict[str, int]
    note_fields: dict[str, int]


def _bind_records(rows: list[ImportRow], source: str, cutover: date) -> _Bindings:
    result = _Bindings([], {}, {}, {})
    for row in rows:
        row.existing = False
        row.references = ()
    if not source.strip() or len(source) > 100 or "\x00" in source:
        result.errors.append("Bitte eine gültige Quelle angeben.")
        return result

    uids = Counter(row.uid for row in rows)
    numbers = Counter(row.number for row in rows)
    payer_uids = {row.payer_uid for row in rows if row.payer_uid}
    result.records = {
        record.uid: record
        for record in ImportRecord.objects.filter(
            source=source, uid__in=uids.keys() | payer_uids
        ).select_related("member__person", "payer")
    }
    owners = dict(Member.objects.filter(number__in=numbers).values_list("number", "id"))
    result.departments = dict(
        Department.objects.filter(
            name__in={name for row in rows for name in row.departments}
        ).values_list("name", "id")
    )
    result.note_fields = dict(
        NoteField.objects.filter(
            label__in=(NOTE_LABEL, INTERRUPTION_LABEL), restricted=False
        ).values_list("label", "id")
    )

    for row in rows:
        record = result.records.get(row.uid)
        stored_payer = record.payer if record else None
        owner_id = owners.get(row.number, 0)
        payer = result.records.get(row.payer_uid) if row.payer_uid else None
        note_id = result.note_fields.get(NOTE_LABEL, 0) if row.note else 0
        interruption_id = result.note_fields.get(INTERRUPTION_LABEL, 0) if row.interruption else 0
        department_ids = tuple(result.departments.get(name, 0) for name in row.departments)
        row.existing = bool(
            record and record.fingerprint == row.fingerprint and record.cutover == cutover
        )
        # Fixed slots distinguish absent bindings; departments follow mapping order.
        row.references = (
            record.id if record else 0,
            record.member.pk if record else 0,
            record.member.person.pk if record else 0,
            stored_payer.pk if stored_payer else 0,
            owner_id,
            payer.id if payer else 0,
            payer.member.pk if payer else 0,
            payer.member.person.pk if payer else 0,
            note_id,
            interruption_id,
            *department_ids,
        )

        conflicts = (
            (uids[row.uid] > 1, "Quell-ID mehrfach in der Datei vorhanden."),
            (numbers[row.number] > 1, "Mitgliedsnummer mehrfach in der Datei vorhanden."),
            (record is not None and not row.existing, "Quell-ID bereits abweichend importiert."),
            (
                owner_id != 0 and (record is None or owner_id != record.member.pk),
                "Mitgliedsnummer bereits vergeben.",
            ),
            (0 in department_ids, "Mindestens eine Abteilung ist unbekannt."),
            (
                bool(row.payer_uid) and row.payer_uid not in uids and payer is None,
                "Quell-ID des Zahlers in dieser Quelle unbekannt.",
            ),
            (bool(row.note) and not note_id, "Allgemeines Notizfeld nicht verfügbar."),
            (
                bool(row.interruption) and not interruption_id,
                "Notizfeld für Unterbrechungen nicht verfügbar.",
            ),
        )
        result.errors.extend(
            f"Zeile {row.line}: {message}" for conflict, message in conflicts if conflict
        )
    return result


def validate_records(rows: list[ImportRow], source: str, cutover: date) -> list[str]:
    """Validate without writing and bind each preview row to its database identities."""
    return _bind_records(rows, source, cutover).errors


def save_records(rows: list[ImportRow], source: str, cutover: date, actor: User) -> int:
    """Create new rows after the caller has locked and rechecked the preview in one transaction."""
    _require_atomic()
    bindings = _bind_records(rows, source, cutover)
    if bindings.errors:
        raise ValidationError(bindings.errors)
    pending = [row for row in rows if not row.existing]
    if not pending:
        return 0

    people = Person.objects.bulk_create(
        [Person(first_name=row.first_name, last_name=row.last_name) for row in pending]
    )
    members = Member.objects.bulk_create(
        [
            Member(number=row.number, person=person)
            for row, person in zip(pending, people, strict=True)
        ]
    )
    periods = Membership.objects.bulk_create(
        [
            Membership(member=member, start=row.start, end=row.end)
            for row, member in zip(pending, members, strict=True)
        ]
    )
    Affiliation.objects.bulk_create(
        [
            Affiliation(
                membership=period,
                department_id=bindings.departments[name],
                start=row.start,
                end=row.end,
            )
            for row, period in zip(pending, periods, strict=True)
            for name in row.departments
        ]
    )
    MemberNote.objects.bulk_create(
        [
            MemberNote(member=member, field_id=bindings.note_fields[label], text=text)
            for row, member in zip(pending, members, strict=True)
            for label, text in ((NOTE_LABEL, row.note), (INTERRUPTION_LABEL, row.interruption))
            if text
        ]
    )

    # All people exist before resolving payer links, including forward references.
    people_by_uid = {uid: record.member.person for uid, record in bindings.records.items()}
    people_by_uid.update((row.uid, person) for row, person in zip(pending, people, strict=True))
    ImportRecord.objects.bulk_create(
        [
            ImportRecord(
                source=source,
                uid=row.uid,
                member=member,
                payer=people_by_uid[row.payer_uid] if row.payer_uid else None,
                coverage=row.coverage,
                cutover=cutover,
                fingerprint=row.fingerprint,
                created_by=actor,
            )
            for row, member in zip(pending, members, strict=True)
        ]
    )
    return len(pending)
