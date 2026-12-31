from datetime import date, timedelta

import pytest

from config.club.blsv_report import report
from config.club.models import Affiliation, Department, Member, Membership, Person
from config.club.profiles.blsv_reference import reference_codes

pytestmark = pytest.mark.django_db

CUTOFF = date(2027, 1, 31)
BEFORE = CUTOFF - timedelta(days=1)
AFTER = CUTOFF + timedelta(days=1)


def member(number: str, **fields: object) -> Member:
    values = {
        "first_name": "Mika",
        "last_name": "Beispiel",
        "title": "",
        "name_suffix": "",
        "gender": "d",
        "birth_date": date(1999, 2, 1),
        **fields,
    }
    return Member.objects.create(number=number, person=Person.objects.create(**values))


def period(owner: Member, start: date = BEFORE, end: date | None = None) -> Membership:
    return Membership.objects.create(member=owner, start=start, end=end)


def sport(
    membership: Membership,
    name: str,
    code: str,
    start: date = CUTOFF,
    end: date | None = None,
) -> None:
    department, _ = Department.objects.get_or_create(name=name, defaults={"blsv_code": code})
    Affiliation.objects.create(membership=membership, department=department, start=start, end=end)


def test_inclusive_cutoff_distinct_codes_and_text_fields() -> None:
    first = member("1", title="Dr.", name_suffix="Jr.", gender="w")
    row = period(first, end=CUTOFF)
    sport(row, "Custom", "009", end=CUTOFF)
    sport(row, "Gymnastik", "34", end=CUTOFF)
    sport(row, "Walking", "34", end=CUTOFF)
    sport(row, "Expired", "", start=BEFORE, end=BEFORE)

    second = member("2")
    row = period(second, start=CUTOFF)
    sport(row, "Explicit other", "99")
    sport(row, "Future", "", start=AFTER)
    sport(period(second, start=date(2025, 1, 1), end=BEFORE), "Old", "", start=BEFORE)
    period(member("3"), end=BEFORE)
    period(member("4"), start=AFTER)

    result = report(CUTOFF)

    assert result.rows == [
        ("Dr.", "Beispiel", "Mika", "Jr.", "w", "01.02.1999", "009"),
        ("Dr.", "Beispiel", "Mika", "Jr.", "w", "01.02.1999", "34"),
        ("", "Beispiel", "Mika", "", "d", "01.02.1999", "99"),
    ]
    assert result.members == 2
    assert result.walking is True
    assert result.issues == []


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("first_name", "", "Vorname"),
        ("last_name", " \t", "Nachname"),
        ("gender", "", "Geschlecht"),
        ("gender", "x", "Geschlecht"),
        ("birth_date", None, "Geburtsdatum"),
        ("birth_date", AFTER, "Geburtsdatum"),
    ],
)
def test_invalid_person_blocks_all_rows(field: str, value: object, message: str) -> None:
    good = member("1", gender="m")
    sport(period(good), "Custom", "001")
    bad = member("2", **{field: value})
    sport(period(bad), "Custom", "001")

    result = report(CUTOFF)

    assert result.rows == []
    assert result.members == 2
    assert any("2" in issue and message in issue for issue in result.issues)


def test_missing_code_does_not_use_reference_profile_or_emit_partial_rows() -> None:
    owner = member("1")
    row = period(owner)
    sport(row, "Fußball", " ")
    sport(row, "Walking", "34")

    result = report(CUTOFF)

    assert result.rows == []
    assert result.members == 1
    assert result.walking is True
    assert any("Fußball" in issue and "Spartenkennzeichen" in issue for issue in result.issues)


def test_missing_affiliation_blocks_report() -> None:
    owner = member("1")
    sport(period(owner), "Future", "9", start=AFTER)

    result = report(CUTOFF)

    assert result.rows == []
    assert result.members == 1
    assert any("Abteilungszuordnung" in issue for issue in result.issues)


def test_overlapping_memberships_block_even_when_codes_agree() -> None:
    owner = member("1")
    sport(period(owner, end=CUTOFF), "Custom", "009")
    sport(period(owner, start=CUTOFF), "Custom", "009")

    result = report(CUTOFF)

    assert result.rows == []
    assert result.members == 1
    assert any("Mitgliedschaft" in issue for issue in result.issues)


def test_missing_or_reversed_membership_blocks_report() -> None:
    member("1")
    period(member("2"), start=CUTOFF, end=BEFORE)

    result = report(CUTOFF)

    assert result.rows == []
    assert result.members == 0
    assert any("Mitglied 1" in issue and "Mitgliedschaft" in issue for issue in result.issues)
    assert any("Mitglied 2" in issue and "Mitgliedschaft" in issue for issue in result.issues)


def test_affiliation_outside_membership_blocks_report() -> None:
    owner = member("1")
    row = period(owner, start=CUTOFF)
    sport(row, "Early", "009", start=BEFORE)
    sport(row, "Valid", "011")

    result = report(CUTOFF)

    assert result.rows == []
    assert any("Early" in issue and "Mitgliedschaft" in issue for issue in result.issues)


def test_affiliations_in_same_department_overlap_inclusively() -> None:
    row = period(member("1"))
    sport(row, "Custom", "009", start=BEFORE, end=CUTOFF)
    sport(row, "Custom", "009", start=CUTOFF)

    result = report(CUTOFF)

    assert result.rows == []
    assert any("Custom" in issue and "überschneiden" in issue for issue in result.issues)


def test_walking_flag_requires_the_confirmed_assignment() -> None:
    owner = member("1")
    row = period(owner)
    sport(row, "Walking", "17")
    sport(row, "Gymnastik", "34")
    sport(row, "Nordic Walking", "30")

    result = report(CUTOFF)

    assert result.issues == []
    assert result.walking is False
    assert [entry[-1] for entry in result.rows] == ["17", "30", "34"]


def test_report_accepts_cutoff_outside_verified_template_year() -> None:
    row = period(member("1"))
    sport(row, "Custom", "009")

    result = report(date(2028, 1, 31))

    assert result.issues == []
    assert result.members == len(result.rows) == 1


def test_reference_mappings_are_explicit_setup_data() -> None:
    assert reference_codes() == {
        "Fußball": "9",
        "Tischtennis": "33",
        "Volleyball": "36",
        "Gymnastik": "34",
        "Mountainbike": "20",
        "Kickboxen": "55",
        "Walking": "34",
        "Sonstiges": "99",
    }
