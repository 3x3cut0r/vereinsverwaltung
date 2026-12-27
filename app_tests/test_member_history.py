"""Exercise dated member history through the protected workspace views."""

from datetime import date

import pytest
from django.contrib.auth.models import Group, User
from django.test import Client
from django.urls import reverse

from config.club.models import Affiliation, Department, Member, Membership, Person

pytestmark = pytest.mark.django_db


@pytest.fixture
def period() -> Membership:
    person = Person.objects.create(first_name="Alex", last_name="Beispiel")
    member = Member.objects.create(number="0001", person=person)
    return Membership.objects.create(member=member, start=date(2024, 1, 1))


@pytest.fixture
def editor(client: Client) -> Client:
    user = User.objects.create_user(username="history-editor")
    user.groups.add(Group.objects.create(name="membership"))
    client.force_login(user)
    return client


def history_url(
    period: Membership, action: str = "", affiliation: Affiliation | None = None
) -> str:
    url = reverse("member-history", kwargs={"pk": period.member.pk})
    if not action:
        return url
    url += f"?action={action}"
    if action != "reentry":
        url += f"&period={period.pk}"
    return url if affiliation is None else f"{url}&affiliation={affiliation.pk}"


def test_department_exit_notice_confirmation_and_reentry(
    editor: Client, period: Membership
) -> None:
    first = Department.objects.create(name="Tennis")
    second = Department.objects.create(name="Turnen")
    member = period.member
    detail = reverse("member-detail", kwargs={"pk": member.pk})
    for revision, department in enumerate((first, second), start=1):
        response = editor.post(
            history_url(period, "join-department"),
            {"revision": revision, "department": department.pk, "start": "2024-02-01"},
        )
        assert response.status_code == 302
        assert response["Location"] == detail

    left = Affiliation.objects.get(membership=period, department=first)
    stayed = Affiliation.objects.get(membership=period, department=second)
    response = editor.post(
        history_url(period, "exit-department", left) + "&page=2",
        {"revision": 3, "end": "2024-06-30"},
    )
    assert response.status_code == 302
    assert response["Location"] == f"{detail}?page=2"
    period.refresh_from_db()
    stayed.refresh_from_db()
    assert period.end is None and stayed.end is None

    response = editor.post(history_url(period, "notice"), {"revision": 4, "notice": "2024-12-10"})
    assert response.status_code == 302
    period.refresh_from_db()
    assert period.notice == date(2024, 12, 10)
    assert period.end is None
    assert Affiliation.objects.get(pk=stayed.pk).end is None
    assert "Frist prüfen" in editor.get(history_url(period)).content.decode()

    confirm_url = history_url(period, "confirm-exit")
    response = editor.post(confirm_url, {"revision": 5, "end": "2024-12-30"})
    assert response.status_code == 200 and response.context["form"].errors["end"]
    assert editor.post(confirm_url, {"revision": 5, "end": "2024-12-31"}).status_code == 302
    period.refresh_from_db()
    left.refresh_from_db()
    stayed.refresh_from_db()
    assert left.end == date(2024, 6, 30)
    assert stayed.end == period.end == date(2024, 12, 31)

    response = editor.post(history_url(period, "reentry"), {"revision": 6, "start": "2025-02-01"})
    assert response.status_code == 302
    periods = Membership.objects.filter(member=member).order_by("start")
    assert list(periods.values_list("start", "end")) == [
        (date(2024, 1, 1), date(2024, 12, 31)),
        (date(2025, 2, 1), None),
    ]
    assert not Affiliation.objects.filter(membership=periods.get(end=None)).exists()
    assert Affiliation.objects.filter(membership=period).count() == 2
    for day, department_id, expected in (
        ("2024-06-30", first.pk, 1),
        ("2024-07-01", first.pk, 0),
        ("2024-12-31", second.pk, 1),
        ("2025-01-01", second.pk, 0),
        ("2025-01-31", "", 0),
        ("2025-02-01", "", 1),
    ):
        response = editor.get(
            reverse("member-list"),
            {"date": day, "department": str(department_id), "status": "active"},
        )
        assert response.status_code == 200
        assert response.context["page_obj"].paginator.count == expected
    member.refresh_from_db()
    assert member.revision == 7


def test_club_end_corrections_only_move_implicit_department_ends(
    editor: Client, period: Membership
) -> None:
    implicit = Affiliation.objects.create(
        membership=period, department=Department.objects.create(name="Turnen"), start=period.start
    )
    explicit = Affiliation.objects.create(
        membership=period, department=Department.objects.create(name="Tennis"), start=period.start
    )
    exit_url = history_url(period, "exit-department", explicit)
    assert editor.post(exit_url, {"revision": 1, "end": "2025-12-31"}).status_code == 302
    confirm_url = history_url(period, "confirm-exit")
    assert editor.post(confirm_url, {"revision": 2, "end": "2025-12-31"}).status_code == 302
    implicit.refresh_from_db()
    explicit.refresh_from_db()
    assert implicit.end == explicit.end == date(2025, 12, 31)

    correction_url = history_url(period, "correct-period")
    for revision, new_end in ((3, "2026-12-31"), (4, "2025-12-31"), (5, "")):
        response = editor.post(
            correction_url, {"revision": revision, "start": "2024-01-01", "end": new_end}
        )
        assert response.status_code == 302
        period.refresh_from_db()
        implicit.refresh_from_db()
        explicit.refresh_from_db()
        assert implicit.end == period.end == (date.fromisoformat(new_end) if new_end else None)
        assert explicit.end == date(2025, 12, 31)

    response = editor.post(
        correction_url, {"revision": 6, "start": "2024-01-01", "end": "2024-12-31"}
    )
    assert response.status_code == 200 and response.context["form"].non_field_errors()
    period.refresh_from_db()
    implicit.refresh_from_db()
    explicit.refresh_from_db()
    assert period.end is None and implicit.end is None
    assert explicit.end == date(2025, 12, 31)
    assert period.member.revision == 6


def test_department_added_after_club_exit_follows_club_end_until_explicit_correction(
    editor: Client, period: Membership
) -> None:
    department = Department.objects.create(name="Turnen")
    confirm_url = history_url(period, "confirm-exit")
    assert editor.post(confirm_url, {"revision": 1, "end": "2025-12-31"}).status_code == 302
    response = editor.post(
        history_url(period, "join-department"),
        {"revision": 2, "department": department.pk, "start": "2025-01-01"},
    )
    assert response.status_code == 302
    affiliation = Affiliation.objects.get(membership=period, department=department)
    assert affiliation.end == date(2025, 12, 31)

    club_correction = history_url(period, "correct-period")
    response = editor.post(
        club_correction, {"revision": 3, "start": "2024-01-01", "end": "2024-12-31"}
    )
    assert response.status_code == 200 and response.context["form"].non_field_errors()
    response = editor.post(
        club_correction, {"revision": 3, "start": "2024-01-01", "end": "2026-12-31"}
    )
    assert response.status_code == 302
    affiliation.refresh_from_db()
    assert affiliation.end == date(2026, 12, 31)

    department_correction = history_url(period, "correct-department", affiliation)
    response = editor.get(department_correction)
    assert not response.context["form"]["end"].value()
    assert "Endet mit der Mitgliedschaft" in response.content.decode()
    response = editor.post(department_correction, {"revision": 4, "start": "2025-02-01"})
    assert response.status_code == 302
    response = editor.post(
        club_correction, {"revision": 5, "start": "2024-01-01", "end": "2025-12-31"}
    )
    assert response.status_code == 302
    affiliation.refresh_from_db()
    assert (affiliation.start, affiliation.end) == (date(2025, 2, 1), date(2025, 12, 31))

    response = editor.post(
        department_correction, {"revision": 6, "start": "2025-02-01", "end": "2025-12-31"}
    )
    assert response.status_code == 302
    response = editor.post(
        club_correction, {"revision": 7, "start": "2024-01-01", "end": "2026-12-31"}
    )
    assert response.status_code == 302
    affiliation.refresh_from_db()
    assert affiliation.end == date(2025, 12, 31)


def test_corrections_guard_dates_and_overlaps(editor: Client, period: Membership) -> None:
    department = Department.objects.create(name="Tennis")
    affiliation = Affiliation.objects.create(
        membership=period, department=department, start=date(2024, 3, 1), end=date(2024, 5, 31)
    )
    join_url = history_url(period, "join-department")
    response = editor.post(
        join_url, {"revision": 1, "department": department.pk, "start": "2024-05-31"}
    )
    assert response.status_code == 200 and response.context["form"].errors["start"]
    correction_url = history_url(period, "correct-department", affiliation)
    response = editor.post(correction_url, {"revision": 1, "start": "2023-12-31"})
    assert response.status_code == 200 and response.context["form"].errors["start"]
    response = editor.post(
        correction_url, {"revision": 1, "start": "2024-02-01", "end": "2024-05-30"}
    )
    assert response.status_code == 302
    affiliation.refresh_from_db()
    assert (affiliation.start, affiliation.end) == (date(2024, 2, 1), date(2024, 5, 30))

    correction_url = history_url(period, "correct-period")
    response = editor.post(correction_url, {"revision": 2, "start": "2024-02-02"})
    assert response.status_code == 200 and response.context["form"].errors
    response = editor.post(
        correction_url, {"revision": 2, "start": "2024-01-02", "end": "2024-12-31"}
    )
    assert response.status_code == 302
    period.refresh_from_db()
    assert period.start == date(2024, 1, 2)

    response = editor.post(history_url(period, "reentry"), {"revision": 3, "start": "2024-12-31"})
    assert response.status_code == 200 and response.context["form"].errors["start"]
    assert Membership.objects.filter(member=period.member).count() == 1


def test_cancel_is_read_only_and_stale_submission_is_rejected(
    editor: Client, period: Membership
) -> None:
    detail = reverse("member-detail", kwargs={"pk": period.member.pk})
    notice_url = history_url(period, "notice") + "&page=2"
    response = editor.get(notice_url)
    assert response.status_code == 200
    assert b"data-dirty" in response.content and b"data-cancel" in response.content
    assert f'href="{detail}?page=2"'.encode() in response.content
    detail_response = editor.get(f"{detail}?page=2")
    assert detail_response.status_code == 200
    assert "Mitgliedschaftszeiträume" in detail_response.content.decode()
    period.refresh_from_db()
    assert period.notice is None and period.member.revision == 1

    assert editor.post(notice_url, {"revision": 1, "notice": "2024-12-03"}).status_code == 302
    conflict = editor.post(notice_url, {"revision": 1, "notice": "2024-12-10"})
    assert conflict.status_code == 409
    assert "Frist prüfen" not in editor.get(history_url(period)).content.decode()
    period.refresh_from_db()
    assert period.notice == date(2024, 12, 3) and period.member.revision == 2


def test_foreign_affiliation_cannot_be_changed(editor: Client, period: Membership) -> None:
    other_person = Person.objects.create(first_name="Kim", last_name="Muster")
    other_member = Member.objects.create(number="0002", person=other_person)
    other_period = Membership.objects.create(member=other_member, start=period.start)
    department = Department.objects.create(name="Turnen")
    other_affiliation = Affiliation.objects.create(
        membership=other_period, department=department, start=period.start
    )
    response = editor.post(
        history_url(period, "exit-department", other_affiliation),
        {"revision": 1, "end": "2024-12-31"},
    )
    assert response.status_code == 404
    other_affiliation.refresh_from_db()
    assert other_affiliation.end is None


def test_unprivileged_account_cannot_read_or_write_history(
    client: Client, period: Membership
) -> None:
    user = User.objects.create_user(username="history-reader")
    user.groups.add(Group.objects.create(name="treasurer"))
    client.force_login(user)
    url = history_url(period, "notice")
    assert client.get(url).status_code == 403
    assert client.post(url, {"revision": 1, "notice": "2024-12-03"}).status_code == 403
    period.refresh_from_db()
    assert period.notice is None and period.member.revision == 1


def test_history_post_requires_csrf(editor: Client, period: Membership) -> None:
    client = Client(enforce_csrf_checks=True)
    client.cookies.update(editor.cookies)
    response = client.post(history_url(period, "notice"), {"revision": 1, "notice": "2024-12-03"})
    assert response.status_code == 403
    period.refresh_from_db()
    assert period.notice is None and period.member.revision == 1
