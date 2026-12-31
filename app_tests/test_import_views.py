"""Exercise the two-step member import with synthetic CSV uploads only."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, NoReturn

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import Client

from config.club.models import (
    Affiliation,
    CollectionPlan,
    Contract,
    ContractMember,
    Department,
    FeeAssignment,
    FeeException,
    ImportRecord,
    Mandate,
    Member,
    MemberNote,
    Membership,
    NoteField,
    PayerAssignment,
    Person,
    TariffVersion,
)

if TYPE_CHECKING:
    from django.test.client import _MonkeyPatchedWSGIResponse

pytestmark = pytest.mark.django_db

URL = "/imports/"
CUTOVER = "2026-01-01"
HEADER = "uid;number;first_name;last_name;start;department;department;note;payer_uid;coverage;interruption"
NOTE = "Synthetische Notiz – Zeile 1\nZeile 2"
COVERAGE = "Altdeckung bis 31.12.2025 (ungeprüft)"
INTERRUPTION = "31.12.2022 (01.03.2023)"
ROW = f'0007;0042;Äda;Testfall;2020-02-01;Turnen;Schwimmen;"{NOTE}";0008;{COVERAGE};{INTERRUPTION}'
PAYER = "0008;0043;Pia;Testfall;2023-02-01;;;;;;"
CSV = f"{HEADER}\n{ROW}\n{PAYER}\n"
CUSTOM_CSV = "Kennung;Nummer;Familienname;Rufname;Beginn;Altspalte\n0009;0044;Testfall;Öda;03.05.2024;ignorieren\n"
MAPPING = {
    "map_0": "uid",
    "map_1": "number",
    "map_2": "last_name",
    "map_3": "first_name",
    "map_4": "start",
    "map_5": "ignore",
}
FINANCE_MODELS = (
    Contract,
    ContractMember,
    PayerAssignment,
    Mandate,
    TariffVersion,
    FeeAssignment,
    FeeException,
    CollectionPlan,
)


def db_state() -> tuple[list[dict[str, object]], ...]:
    return tuple(
        list(model.objects.order_by("pk").values())
        for model in (
            Person,
            Member,
            Membership,
            Department,
            Affiliation,
            NoteField,
            MemberNote,
            ImportRecord,
            *FINANCE_MODELS,
        )
    )


def import_post(
    client: Client, csv: str = CSV, *, csrf: str | None = None, **fields: str
) -> _MonkeyPatchedWSGIResponse:
    data = {
        "action": "preview",
        "source": "synthetic",
        "cutover": CUTOVER,
        **fields,
        "file": SimpleUploadedFile("members.csv", csv.encode("utf-8"), content_type="text/csv"),
    }
    headers = {} if csrf is None else {"X-CSRFToken": csrf}
    return client.post(URL, data, headers=headers)


def confirmation(token: str) -> dict[str, str]:
    return {"action": "confirm", "confirm": "on", "token": token}


def preview_token(response: _MonkeyPatchedWSGIResponse) -> str:
    assert response.status_code == 200
    assert not response.context["conflicts"]
    token = response.context["token"]
    assert isinstance(token, str) and token
    return token


def assert_conflict(response: _MonkeyPatchedWSGIResponse) -> None:
    assert response.status_code == 200
    assert response.context["conflicts"]
    assert not response.context["token"]


@pytest.fixture
def importer() -> User:
    user = User.objects.create_user(username="synthetic-importer")
    user.groups.add(Group.objects.get_or_create(name="importer")[0])
    return user


@pytest.fixture
def import_client(client: Client, importer: User) -> Client:
    client.force_login(importer)
    return client


@pytest.fixture
def departments() -> None:
    for name in ("Turnen", "Schwimmen"):
        Department.objects.create(name=name)


def test_import_requires_role_allowed_method_and_csrf(importer: User) -> None:
    before = db_state()
    browser = Client(enforce_csrf_checks=True)
    assert browser.get(URL).status_code == 302
    assert import_post(browser, CUSTOM_CSV, **MAPPING).status_code == 403

    browser.force_login(importer)
    assert browser.get(URL).status_code == 200
    csrf = browser.cookies[settings.CSRF_COOKIE_NAME].value
    assert browser.put(URL).status_code == 403
    assert browser.put(URL, headers={"X-CSRFToken": csrf}).status_code == 405
    assert import_post(browser, CUSTOM_CSV, **MAPPING).status_code == 403
    token = preview_token(import_post(browser, CUSTOM_CSV, csrf=csrf, **MAPPING))
    assert import_post(browser, CUSTOM_CSV, **MAPPING, **confirmation(token)).status_code == 403

    outsider = User.objects.create_user(username="synthetic-non-importer", is_superuser=True)
    outsider.groups.add(Group.objects.get_or_create(name="membership")[0])
    browser.force_login(outsider)
    assert browser.get(URL).status_code == 403
    csrf = browser.cookies[settings.CSRF_COOKIE_NAME].value
    assert import_post(browser, CUSTOM_CSV, csrf=csrf, **MAPPING).status_code == 403
    denied = import_post(browser, CUSTOM_CSV, csrf=csrf, **MAPPING, **confirmation(token))
    assert denied.status_code == 403
    assert db_state() == before


def test_repreview_keeps_browser_validation_without_requiring_confirmation(
    import_client: Client,
) -> None:
    preview = import_post(import_client, CUSTOM_CSV, **MAPPING)
    preview_token(preview)

    assert b'<button type="submit" name="action" value="preview">' in preview.content
    assert b'<input type="checkbox" name="confirm" id="import-confirm">' in preview.content
    assert b'<select name="map_0" id="map_0" required>' in preview.content
    assert b'name="csrfmiddlewaretoken"' in preview.content


def test_unchecked_confirmation_is_rejected_without_writes(import_client: Client) -> None:
    before = db_state()
    token = preview_token(import_post(import_client, CUSTOM_CSV, **MAPPING))

    response = import_post(import_client, CUSTOM_CSV, action="confirm", token=token, **MAPPING)

    assert_conflict(response)
    assert response.context["conflicts"] == [
        "Bitte die Vorschau prüfen und ausdrücklich bestätigen."
    ]
    assert db_state() == before


def test_auto_mapping_preserves_ids_notes_and_review_hints(
    import_client: Client, departments: None
) -> None:
    general = NoteField.objects.get(label="Allgemeine Notiz", restricted=False)
    interruption = NoteField.objects.get(label="zwischenzeitlich ausgetreten", restricted=False)
    restricted = NoteField.objects.get(label="Beitrags-Notiz", restricted=True)
    before = db_state()
    preview = import_post(import_client)
    token = preview_token(preview)
    row, payer_row = preview.context["rows"]
    assert (row.uid, row.number, row.payer_uid, payer_row.uid) == ("0007", "0042", "0008", "0008")
    assert row.departments == ["Turnen", "Schwimmen"]
    assert (row.note, row.coverage, row.interruption) == (NOTE, COVERAGE, INTERRUPTION)
    assert db_state() == before

    response = import_post(import_client, **confirmation(token))
    assert response.status_code == 302
    record = ImportRecord.objects.get(source="synthetic", uid="0007")
    payer = ImportRecord.objects.get(source="synthetic", uid="0008")
    assert (record.member.number, payer.member.number) == ("0042", "0043")
    assert (record.member.person.first_name, record.member.person.last_name) == ("Äda", "Testfall")
    assert record.payer == payer.member.person
    assert payer.payer is None
    assert (record.coverage, record.cutover) == (COVERAGE, date.fromisoformat(CUTOVER))
    period = Membership.objects.get(member=record.member)
    assert (period.start, period.notice, period.end) == (date(2020, 2, 1), None, None)
    affiliations = Affiliation.objects.filter(membership=period)
    assert set(affiliations.values_list("department__name", flat=True)) == {
        "Turnen",
        "Schwimmen",
    }
    notes = MemberNote.objects.filter(member=record.member).values_list("field_id", "text")
    assert dict(notes) == {
        general.pk: NOTE,
        interruption.pk: INTERRUPTION,
    }
    assert not MemberNote.objects.filter(field=restricted).exists()
    assert all(not model.objects.exists() for model in FINANCE_MODELS)


def test_confirmation_rejects_changed_inputs_or_session_then_accepts_exact_mapping(
    import_client: Client, importer: User
) -> None:
    before = db_state()
    assert_conflict(import_post(import_client, CUSTOM_CSV))
    token = preview_token(import_post(import_client, CUSTOM_CSV, **MAPPING))
    assert db_state() == before

    other_session = Client()
    other_session.force_login(importer)
    assert other_session.session.session_key != import_client.session.session_key
    confirm = confirmation(token)
    assert_conflict(import_post(other_session, CUSTOM_CSV, **MAPPING, **confirm))
    for csv, fields in (
        (CUSTOM_CSV.replace("\n", "\r\n"), {}),
        (CUSTOM_CSV, {"map_2": "first_name", "map_3": "last_name"}),
        (CUSTOM_CSV, {"source": "other-synthetic"}),
        (CUSTOM_CSV, {"cutover": "2026-01-02"}),
        (CUSTOM_CSV, {"confirm": ""}),
        (CUSTOM_CSV, {"token": ""}),
    ):
        assert_conflict(import_post(import_client, csv, **(MAPPING | confirm | fields)))
        assert db_state() == before

    assert import_post(import_client, CUSTOM_CSV, **MAPPING, **confirm).status_code == 302
    record = ImportRecord.objects.get(source="synthetic", uid="0009")
    assert record.member.number == "0044"
    assert (record.member.person.first_name, record.member.person.last_name) == ("Öda", "Testfall")
    assert Membership.objects.get(member=record.member).start == date(2024, 5, 3)


@pytest.mark.parametrize("extra_field", ["file", "extra_file"])
def test_confirmation_refuses_extra_upload(import_client: Client, extra_field: str) -> None:
    before = db_state()
    token = preview_token(import_post(import_client, CUSTOM_CSV, **MAPPING))
    assert db_state() == before
    csv_bytes = CUSTOM_CSV.encode("utf-8")
    upload = SimpleUploadedFile("members.csv", csv_bytes, content_type="text/csv")
    extra = SimpleUploadedFile("extra.csv", csv_bytes, content_type="text/csv")
    files: dict[str, SimpleUploadedFile | list[SimpleUploadedFile]] = {"file": upload}
    if extra_field == "file":
        files["file"] = [upload, extra]
    else:
        files[extra_field] = extra

    response = import_client.post(
        URL, {"source": "synthetic", "cutover": CUTOVER, **MAPPING, **confirmation(token), **files}
    )
    assert_conflict(response)
    assert "Bitte genau eine Datei auswählen." in response.context["conflicts"]
    assert db_state() == before


@pytest.mark.parametrize(
    ("invalid_csv", "error_fragment"),
    [
        (CSV.replace("2023-02-01", "2023-02-30"), "Zeile"),
        (CSV.replace(";Schwimmen;", ";Unbekannt;"), None),
        (CSV.replace(";0008;", ";0099;"), None),
        (CSV.replace(";0008;", ";Pia Testfall;"), None),
        (CSV.replace(";Schwimmen;", ";Turnen;"), "Abteilung mehrfach"),
        (CSV + PAYER.replace("0043", "0045") + "\n", None),
        (CSV + PAYER.replace("0008", "0009") + "\n", None),
        (CSV.replace("0008;0043;", ";0043;"), "Pflichtangabe"),
        (CSV.replace(INTERRUPTION, "01.03.2023 (31.12.2022)"), "Unterbrechung"),
    ],
    ids=[
        "invalid-date",
        "unknown-department",
        "unknown-payer",
        "payer-name-is-not-a-key",
        "repeated-department-value",
        "duplicate-uid",
        "duplicate-member-number",
        "missing-uid",
        "reversed-interruption",
    ],
)
def test_invalid_batch_has_conflict_and_no_writes(
    import_client: Client, departments: None, invalid_csv: str, error_fragment: str | None
) -> None:
    before = db_state()
    token = preview_token(import_post(import_client))
    preview = import_post(import_client, invalid_csv)
    assert_conflict(preview)
    if error_fragment:
        assert any(error_fragment in conflict for conflict in preview.context["conflicts"])
    assert db_state() == before
    assert_conflict(import_post(import_client, invalid_csv, **confirmation(token)))
    assert db_state() == before


def test_exact_replay_preserves_membership_and_existing_fee_assignment(
    import_client: Client, importer: User, departments: None
) -> None:
    token = preview_token(import_post(import_client))
    assert import_post(import_client, **confirmation(token)).status_code == 302
    member = ImportRecord.objects.get(source="synthetic", uid="0007").member
    contract = Contract.objects.create(kind="individual")
    ContractMember.objects.create(
        contract=contract, member=member, role="individual", start=date(2020, 2, 1)
    )
    tariff = TariffVersion.objects.create(
        name="Synthetic annual tariff",
        year=2025,
        annual_date=date(2025, 4, 1),
        late_date=date(2025, 12, 1),
        full_amount=Decimal("70.00"),
        late_amount=Decimal("35.00"),
        source="Synthetic fee fixture",
        created_by=importer,
    )
    FeeAssignment.objects.create(contract=contract, tariff=tariff, year=2025, created_by=importer)
    saved = db_state()

    replay = preview_token(import_post(import_client))
    assert db_state() == saved
    assert import_post(import_client, **confirmation(replay)).status_code == 302
    assert db_state() == saved
    assert_conflict(import_post(import_client, CSV.replace(NOTE, "Geänderte Testnotiz")))
    assert db_state() == saved


def test_integrity_error_rolls_back_entire_import(
    import_client: Client, departments: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = db_state()
    token = preview_token(import_post(import_client))
    assert db_state() == before
    original_bulk_create = Affiliation.objects.bulk_create
    saved_affiliations: list[Affiliation] = []

    def fail_after_write(affiliations: list[Affiliation]) -> NoReturn:
        saved_affiliations.extend(original_bulk_create(affiliations[:1]))
        assert Affiliation.objects.filter(pk=saved_affiliations[0].pk).exists()
        raise IntegrityError("Synthetic affiliation bulk create failure")

    monkeypatch.setattr(Affiliation.objects, "bulk_create", fail_after_write)
    assert_conflict(import_post(import_client, **confirmation(token)))
    assert len(saved_affiliations) == 1
    assert db_state() == before
