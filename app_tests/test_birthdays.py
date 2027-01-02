"""Exercise the birthday report preview and Excel download (R03)."""

from collections import Counter
from datetime import date, datetime
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import urlencode

import pytest
from django.contrib.auth.models import Group, User
from django.http import HttpResponse
from django.test import Client
from openpyxl import load_workbook

from config.access import ROLES
from config.club.models import Member, MemberNote, Membership, NoteField, Person

URL = "/reports/birthdays/"
CUTOFF = date(2026, 6, 15)
QUERY = {"date": CUTOFF.isoformat(), "ages": "30,40"}
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
COLUMNS = ("Name", "Geburtsdatum", "Alter")
EXPECTED = (
    ('="Ria River"', date(1996, 6, 15), 30),
    ("+Noah North", date(1986, 1, 10), 40),
    ("-Kim Coast", date(1995, 6, 16), 30),
    ("@Toni Dale", date(1985, 12, 31), 40),
    ("A\ufffdna Lake", date(1996, 6, 1), 30),
)
EXCLUDED = ("Tomorrow", "OtherAge", "UnknownBirth", "Future", "Former", "Gap", "NoPeriod")
PRIVATE_VALUES = ("private-member-number", "private-note-label", "private-note-text")


class TableRows(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[tuple[str, ...]] = []
        self.row: list[str] | None = None
        self.cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self.row = []
        elif tag in {"th", "td"} and self.row is not None:
            self.cell = []

    def handle_data(self, data: str) -> None:
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag in {"th", "td"} and self.row is not None and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            self.rows.append(tuple(self.row))
            self.row = None


def sign_in(client: Client, role: str | None, *, superuser: bool = False) -> None:
    user = User.objects.create_user(
        username="birthday-tester", is_staff=superuser, is_superuser=superuser
    )
    if role is not None:
        user.groups.add(Group.objects.get_or_create(name=role)[0])
    client.force_login(user)


@pytest.fixture
def membership_client(client: Client, db: None) -> Client:
    sign_in(client, "membership")
    return client


def add_member(
    name: str, birth: date | None, *periods: tuple[date, date | None], number: str | None = None
) -> Member:
    first, last = name.split(" ", 1)
    person = Person.objects.create(first_name=first, last_name=last, birth_date=birth)
    member = Member.objects.create(person=person, number=number or last)
    for start, end in periods:
        Membership.objects.create(member=member, start=start, end=end)
    return member


@pytest.fixture
def report_members(db: None) -> None:
    earlier = date(2020, 1, 1)
    yesterday = date(2026, 6, 14)
    tomorrow = date(2026, 6, 16)
    number, label, note = PRIVATE_VALUES
    name, birth, _ = EXPECTED[0]
    member = add_member(name, birth, (CUTOFF, None), number=number)
    MemberNote.objects.create(
        member=member, field=NoteField.objects.create(label=label, restricted=True), text=note
    )
    for (name, birth, _), period in zip(
        EXPECTED[1:4], [(earlier, CUTOFF), (earlier, None), (CUTOFF, CUTOFF)], strict=True
    ):
        add_member(name, birth, period)
    add_member("A\x0bna Lake", EXPECTED[4][1], (earlier, None))

    add_member("Case Tomorrow", date(1996, 6, 16), (earlier, None))
    add_member("Case OtherAge", date(1995, 6, 15), (earlier, None))
    add_member("Case UnknownBirth", None, (earlier, None))
    add_member("Case Future", date(1996, 6, 15), (tomorrow, None))
    add_member("Case Former", date(1986, 6, 15), (earlier, yesterday))
    add_member("Case Gap", date(1996, 6, 15), (earlier, yesterday), (tomorrow, None))
    add_member("Case NoPeriod", date(1996, 6, 15))


@pytest.mark.parametrize("download", [False, True], ids=["preview", "excel"])
@pytest.mark.parametrize(
    "role",
    ["anonymous", "no-role", "django-superuser", *(role for role in ROLES if role != "membership")],
)
def test_non_membership_roles_are_forbidden(
    client: Client, db: None, role: str, download: bool
) -> None:
    if role != "anonymous":
        sign_in(
            client,
            role if role in ROLES else None,
            superuser=role == "django-superuser",
        )
    query = {**QUERY, "download": "1"} if download else QUERY
    response = client.get(URL, query)

    if role == "anonymous":
        assert response.status_code == 302
        assert "next=" in response["Location"]
        return
    assert response.status_code == 403
    assert "Content-Disposition" not in response
    assert "no-store" in response.get("Cache-Control", "")


@pytest.mark.parametrize("view", [False, True])
@pytest.mark.parametrize("export", [False, True])
def test_report_actions_are_checked_separately(
    membership_client: Client, monkeypatch: pytest.MonkeyPatch, view: bool, export: bool
) -> None:
    actions = ROLES["membership"].actions
    if not view:
        monkeypatch.delitem(actions, "view_birthdays")
    if not export:
        monkeypatch.delitem(actions, "export_birthdays")

    preview = membership_client.get(URL, QUERY)
    assert preview.status_code == (200 if view else 403)
    assert (b"download=1" in preview.content) == (view and export)
    download = membership_client.get(URL, {**QUERY, "download": "1"})
    assert download.status_code == (200 if view and export else 403)


def test_preview_shows_only_matching_members_and_report_fields(
    membership_client: Client, report_members: None
) -> None:
    response = membership_client.get(URL, QUERY)

    assert response.status_code == 200
    assert response["Content-Type"].split(";", 1)[0] == "text/html"
    assert "Content-Disposition" not in response
    assert "no-store" in response.get("Cache-Control", "")
    html = response.content.decode(response.charset)
    table = TableRows()
    table.feed(html)
    table.close()
    assert table.rows[:1] == [COLUMNS]
    assert Counter(table.rows[1:]) == Counter(
        (name, birth.strftime("%d.%m.%Y"), str(age)) for name, birth, age in EXPECTED
    )
    for value in (*EXCLUDED, *PRIVATE_VALUES):
        assert value not in html


def test_excel_contains_the_same_report_fields_with_literal_names(
    membership_client: Client, report_members: None
) -> None:
    response = membership_client.get(URL, {**QUERY, "download": "1"})

    assert response.status_code == 200
    assert response["Content-Type"] == XLSX
    assert response["Content-Disposition"] == 'attachment; filename="birthdays-2026-06-15.xlsx"'
    assert "no-store" in response.get("Cache-Control", "")
    workbook = load_workbook(BytesIO(response.content), data_only=False)
    try:
        assert workbook.sheetnames == ["birthdays"]
        sheet = workbook["birthdays"]
        assert sheet.max_column == len(COLUMNS)
        assert sheet.max_row == len(EXPECTED) + 1
        header, *rows = sheet.iter_rows()
        assert tuple(cell.value for cell in header) == COLUMNS
        actual = []
        for name, birth, age in rows:
            assert name.data_type == "s"
            assert birth.data_type == "d"
            assert age.data_type == "n"
            assert isinstance(age.value, int)
            birth_date = birth.value.date() if isinstance(birth.value, datetime) else birth.value
            actual.append((name.value, birth_date, age.value))
        assert Counter(actual) == Counter(EXPECTED)
    finally:
        workbook.close()


@pytest.mark.parametrize("download", [False, True], ids=["preview", "excel"])
@pytest.mark.parametrize(
    "field,values",
    [
        pytest.param("date", ["2026-02-30"], id="impossible-date"),
        pytest.param("date", [""], id="blank-date"),
        pytest.param("date", [QUERY["date"], QUERY["date"]], id="repeated-date"),
        pytest.param("ages", ["30,forty"], id="non-numeric-age"),
        pytest.param("ages", ["30,-40"], id="negative-age"),
        pytest.param("ages", ["30,,40"], id="empty-age-token"),
        pytest.param("ages", [""], id="blank-ages"),
        pytest.param("ages", ["30", "40"], id="repeated-ages"),
    ],
)
def test_invalid_filters_render_errors_without_attachment(
    membership_client: Client, field: str, values: list[str], download: bool
) -> None:
    query = {**QUERY, field: values}
    if download:
        query["download"] = "1"
    response = membership_client.get(f"{URL}?{urlencode(query, doseq=True)}")

    assert isinstance(response, HttpResponse)
    assert_invalid_response(response)


def test_repeated_download_flag_renders_errors_without_attachment(
    membership_client: Client,
) -> None:
    query = urlencode({**QUERY, "download": ["1", "1"]}, doseq=True)
    response = membership_client.get(f"{URL}?{query}")
    assert isinstance(response, HttpResponse)
    assert_invalid_response(response)


def assert_invalid_response(response: HttpResponse) -> None:
    assert response.status_code == 400
    assert response["Content-Type"].split(";", 1)[0] == "text/html"
    assert "Content-Disposition" not in response
    assert "no-store" in response.get("Cache-Control", "")
    assert b"errorlist" in response.content
