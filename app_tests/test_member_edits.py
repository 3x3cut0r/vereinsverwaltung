"""Exercise member admission, revision checks, and note access through the workspace."""

from datetime import date

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client

from config.club.models import (
    Affiliation,
    Department,
    Member,
    MemberNote,
    Membership,
    NoteField,
    Person,
)

pytestmark = pytest.mark.django_db

NEW = "/members/new/"
FIELDS = "/members/fields/"
ADMISSION = {"first_name": "Mara", "last_name": "Beispiel", "start": "2025-02-01"}


@pytest.fixture
def member() -> Member:
    person = Person.objects.create(first_name="Alex", last_name="Muster")
    member = Member.objects.create(number="0042", person=person)
    department = Department.objects.create(name="Turnen")
    previous = Membership.objects.create(
        member=member, start=date(2022, 1, 1), notice=date(2022, 10, 1), end=date(2022, 12, 31)
    )
    current = Membership.objects.create(member=member, start=date(2024, 1, 1))
    Affiliation.objects.create(
        membership=previous, department=department, start=previous.start, end=previous.end
    )
    Affiliation.objects.create(membership=current, department=department, start=current.start)
    return member


@pytest.fixture
def notes(member: Member) -> tuple[MemberNote, MemberNote]:
    ordinary = NoteField.objects.create(label="Kontaktvermerk", restricted=False)
    restricted = NoteField.objects.create(label="Interner Beitragsvermerk", restricted=True)
    return (
        MemberNote.objects.create(member=member, field=ordinary, text="Öffentlicher Testvermerk"),
        MemberNote.objects.create(
            member=member, field=restricted, text="Vertraulicher Testvermerk"
        ),
    )


def sign_in(client: Client, *roles: str) -> None:
    user = User.objects.create_user(username="test-" + "-".join(roles))
    for role in roles:
        group, _ = Group.objects.get_or_create(name=role)
        user.groups.add(group)
    client.force_login(user)


def note_key(note: MemberNote) -> str:
    return f"note_{note.field.pk}"


def history_state() -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    return (
        list(Membership.objects.order_by("pk").values()),
        list(Affiliation.objects.order_by("pk").values()),
    )


def member_state() -> tuple[list[dict[str, object]], ...]:
    return (
        list(Person.objects.order_by("pk").values()),
        list(Member.objects.order_by("pk").values()),
        list(MemberNote.objects.order_by("pk").values()),
        list(NoteField.objects.order_by("pk").values()),
        *history_state(),
    )


def test_admission_allocates_numbers_and_preserves_imported_member(
    client: Client, member: Member
) -> None:
    sign_in(client, "membership")
    before = member_state()
    form = client.get(NEW)
    assert form.status_code == 200
    for field in ADMISSION:
        assert f'name="{field}"' in form.content.decode()

    invalid = client.post(NEW, {**ADMISSION, "start": "not a date"})
    assert invalid.status_code == 200
    assert member_state() == before

    for last_name, number in (("Beispiel", "43"), ("Testmann", "44")):
        response = client.post(NEW, {**ADMISSION, "last_name": last_name})
        assert response.status_code == 302
        admitted = Member.objects.get(number=number)
        assert (admitted.person.first_name, admitted.person.last_name) == ("Mara", last_name)
        assert (admitted.person.title, admitted.person.name_suffix, admitted.person.gender) == (
            "",
            "",
            "",
        )
        assert admitted.person.birth_date is None
        assert admitted.revision == 1
        period = Membership.objects.get(member=admitted)
        assert (period.start, period.notice, period.end) == (date(2025, 2, 1), None, None)
        assert not Affiliation.objects.filter(membership=period).exists()
        assert not MemberNote.objects.filter(member=admitted).exists()

    assert Person.objects.count() == len(before[0]) + 2
    assert Member.objects.count() == len(before[1]) + 2
    member.refresh_from_db()
    assert (member.number, member.revision) == ("0042", 1)
    assert (member.person.first_name, member.person.last_name) == ("Alex", "Muster")
    assert list(Membership.objects.filter(member=member).order_by("pk").values()) == before[4]
    assert list(Affiliation.objects.order_by("pk").values()) == before[5]


def test_optional_person_details_can_be_entered_prefilled_and_cleared(client: Client) -> None:
    sign_in(client, "membership")
    details = {
        "title": "Dr.",
        "name_suffix": "jun.",
        "gender": "d",
        "birth_date": "2000-02-29",
    }
    admission_form = client.get(NEW).context["form"]
    for field in details:
        assert not admission_form.fields[field].required
    assert {value for value, _ in admission_form.fields["gender"].choices} == {"", "m", "w", "d"}

    assert client.post(NEW, {**ADMISSION, **details}).status_code == 302
    member = Member.objects.get()
    edit = f"/members/{member.pk}/edit/"
    invalid = client.post(edit, {**ADMISSION, **details, "revision": 0, "gender": "w"})
    assert invalid.status_code == 409

    form = client.get(edit).context["form"]
    for field, value in {**details, "birth_date": date(2000, 2, 29)}.items():
        assert form.initial[field] == value
    assert 'value="2000-02-29"' in str(form["birth_date"])

    cleared = client.post(edit, {**ADMISSION, **dict.fromkeys(details, ""), "revision": 1})
    assert cleared.status_code == 302
    member.refresh_from_db()
    assert (member.person.title, member.person.name_suffix, member.person.gender) == ("", "", "")
    assert member.person.birth_date is None


@pytest.mark.parametrize(("field", "value"), [("gender", "x"), ("birth_date", "2025-02-30")])
def test_edit_rejects_invalid_person_details_without_saving(
    client: Client, member: Member, field: str, value: str
) -> None:
    sign_in(client, "membership")
    before = member_state()
    response = client.post(
        f"/members/{member.pk}/edit/", {**ADMISSION, "revision": member.revision, field: value}
    )
    assert response.status_code == 200
    assert field in response.context["form"].errors
    assert member_state() == before


def test_department_blsv_code_is_explicit_text() -> None:
    department = Department.objects.create(name="Walking")
    assert department.blsv_code == ""
    department.blsv_code = "017"
    department.save(update_fields=["blsv_code"])
    department.refresh_from_db()
    assert department.blsv_code == "017"


def test_edit_preserves_number_history_and_hidden_note_and_rejects_stale_revision(
    client: Client, member: Member, notes: tuple[MemberNote, MemberNote]
) -> None:
    sign_in(client, "membership")
    ordinary, restricted = notes
    edit = f"/members/{member.pk}/edit/"
    original_revision = member.revision
    person_id = member.person.pk
    history = history_state()
    before = member_state()
    form = client.get(edit)
    assert form.status_code == 200
    for field in ("first_name", "last_name", "revision", note_key(ordinary)):
        assert f'name="{field}"' in form.content.decode()
    assert f'name="{note_key(restricted)}"' not in form.content.decode()
    assert restricted.text not in form.content.decode()
    assert member_state() == before

    text = "zwischenzeitlich ausgetreten\nNur ein Freitextvermerk."
    payload = {
        "first_name": "Alexa",
        "last_name": "Musterfrau",
        "revision": original_revision,
        note_key(ordinary): text,
    }
    assert client.post(edit, {**payload, "last_name": ""}).status_code == 200
    assert member_state() == before
    assert client.post(edit, payload).status_code == 302
    member.refresh_from_db()
    ordinary.refresh_from_db()
    restricted.refresh_from_db()
    assert (member.person.pk, member.number, member.revision) == (
        person_id,
        "0042",
        original_revision + 1,
    )
    assert (member.person.first_name, member.person.last_name) == ("Alexa", "Musterfrau")
    assert ordinary.text == text
    assert restricted.text == "Vertraulicher Testvermerk"
    assert history_state() == history

    saved = member_state()
    stale = client.post(edit, {**payload, "first_name": "Veraltet", note_key(ordinary): "Veraltet"})
    assert stale.status_code == 409
    assert member_state() == saved


def test_membership_can_record_notice_without_ending_membership(
    client: Client, member: Member
) -> None:
    sign_in(client, "membership")
    current = Membership.objects.get(member=member, end=None)
    history = f"/members/{member.pk}/history/"
    revision = member.revision
    affiliations = history_state()[1]
    assert client.get(history).status_code == 200
    response = client.post(
        f"{history}?action=notice&period={current.pk}",
        {"revision": revision, "notice": "2024-10-01"},
    )
    assert response.status_code == 302
    member.refresh_from_db()
    current.refresh_from_db()
    assert member.revision == revision + 1
    assert (current.start, current.notice, current.end) == (
        date(2024, 1, 1),
        date(2024, 10, 1),
        None,
    )
    assert history_state()[1] == affiliations


@pytest.mark.parametrize(
    ("roles", "status", "can_see_restricted"),
    [
        (("administrator",), 200, False),
        (("administrator", "treasurer"), 200, False),
        (("membership",), 200, False),
        (("administrator", "membership"), 200, False),
        (("membership", "treasurer"), 200, True),
        (("treasurer",), 403, False),
        ((), 403, False),
    ],
)
def test_direct_detail_access_and_note_visibility(
    client: Client,
    member: Member,
    notes: tuple[MemberNote, MemberNote],
    roles: tuple[str, ...],
    status: int,
    can_see_restricted: bool,
) -> None:
    sign_in(client, *roles)
    ordinary, restricted = notes
    response = client.get(f"/members/{member.pk}/")
    assert response.status_code == status
    body = response.content.decode()
    assert (ordinary.text in body) == (status == 200)
    assert (restricted.text in body) == can_see_restricted


@pytest.mark.parametrize(
    "roles", [("administrator",), ("administrator", "treasurer"), ("treasurer",), ()]
)
def test_direct_member_writes_require_membership_role(
    client: Client, member: Member, notes: tuple[MemberNote, MemberNote], roles: tuple[str, ...]
) -> None:
    sign_in(client, *roles)
    ordinary, restricted = notes
    before = member_state()
    detail = f"/members/{member.pk}/"
    current = Membership.objects.get(member=member, end=None)
    for path, payload in (
        (NEW, ADMISSION),
        (
            f"{detail}edit/",
            {
                "first_name": "Nicht erlaubt",
                "last_name": "Geändert",
                "revision": member.revision,
                note_key(ordinary): "Nicht erlaubt",
                note_key(restricted): "Nicht erlaubt",
            },
        ),
        (
            f"{detail}history/?action=notice&period={current.pk}",
            {"revision": member.revision, "notice": "2024-10-01"},
        ),
    ):
        assert client.post(path, payload).status_code == 403, path
        assert member_state() == before, path
    assert client.get(f"{detail}history/").status_code == 403
    assert member_state() == before


def test_membership_alone_cannot_write_a_restricted_note_by_posting_its_key(
    client: Client, member: Member, notes: tuple[MemberNote, MemberNote]
) -> None:
    sign_in(client, "membership")
    ordinary, restricted = notes
    revision = member.revision
    before = member_state()
    response = client.post(
        f"/members/{member.pk}/edit/",
        {
            "first_name": member.person.first_name,
            "last_name": member.person.last_name,
            "revision": revision,
            note_key(ordinary): ordinary.text,
            note_key(restricted): "Nicht erlaubt",
        },
    )
    assert response.status_code in (302, 403)
    restricted.refresh_from_db()
    assert restricted.text == "Vertraulicher Testvermerk"
    if response.status_code == 403:
        assert member_state() == before
    else:
        member.refresh_from_db()
        assert member.revision in (revision, revision + 1)
        before[1][0]["revision"] = member.revision
        assert member_state() == before


def test_membership_and_treasurer_can_edit_restricted_note(
    client: Client, member: Member, notes: tuple[MemberNote, MemberNote]
) -> None:
    sign_in(client, "membership", "treasurer")
    ordinary, restricted = notes
    edit = f"/members/{member.pk}/edit/"
    form = client.get(edit)
    assert form.status_code == 200
    assert f'name="{note_key(restricted)}"' in form.content.decode()
    assert restricted.text in form.content.decode()

    response = client.post(
        edit,
        {
            "first_name": member.person.first_name,
            "last_name": member.person.last_name,
            "revision": member.revision,
            note_key(ordinary): ordinary.text,
            note_key(restricted): "Aktualisierter Beitragsvermerk",
        },
    )
    assert response.status_code == 302
    member.refresh_from_db()
    restricted.refresh_from_db()
    assert member.revision == 2
    assert restricted.text == "Aktualisierter Beitragsvermerk"


@pytest.mark.parametrize(
    "roles", [("administrator",), ("membership",), ("membership", "treasurer"), ("treasurer",), ()]
)
def test_only_administrator_can_create_note_field(
    client: Client, member: Member, notes: tuple[MemberNote, MemberNote], roles: tuple[str, ...]
) -> None:
    sign_in(client, *roles)
    before = member_state()
    label = "Zusätzlicher Beitragsvermerk"
    response = client.post(FIELDS, {"label": label, "restricted": "on"})
    if roles == ("administrator",):
        assert response.status_code in (200, 302)
        field = NoteField.objects.get(label=label)
        assert field.restricted is True
        after = member_state()
        assert after[:3] == before[:3]
        assert after[4:] == before[4:]
        assert [row for row in after[3] if row["id"] != field.pk] == before[3]
    else:
        assert response.status_code == 403
        assert member_state() == before
