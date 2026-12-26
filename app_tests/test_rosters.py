"""Exercise the roster scope through the workspace URLs."""

import pytest
from django.contrib.auth.models import Group, User
from django.http import HttpRequest
from django.test import Client

from config.club import rosters
from config.club.models import Department, RosterPerson

pytestmark = pytest.mark.django_db


def sign_in(client: Client, *roles: str) -> User:
    user = User.objects.create_user(username="test-roster-reader")
    user.groups.add(*(Group.objects.create(name=role) for role in roles))
    client.force_login(user)
    return user


def department_url(department: Department) -> str:
    return f"/rosters/{department.pk}/"


@pytest.fixture
def departments() -> tuple[Department, Department, Department]:
    assigned = Department.objects.create(name="Turnen")
    released = Department.objects.create(name="Tennis", released_to_board=True)
    hidden = Department.objects.create(name="Fechten")
    RosterPerson.objects.create(display_name="Alex Muster").departments.add(assigned, hidden)
    RosterPerson.objects.create(display_name="Robin Beispiel").departments.add(assigned)
    RosterPerson.objects.create(display_name="Sam Verborgen").departments.add(hidden)
    return assigned, released, hidden


def test_anonymous_roster_paths_redirect_to_login(client: Client) -> None:
    for path in ("/rosters/", "/rosters/1/"):
        response = client.get(path)
        assert response.status_code == 302
        assert response["Location"] == f"/?next={path}"


@pytest.mark.parametrize("roles", [(), ("exporter",), ("treasurer", "preview", "importer")])
def test_other_roles_cannot_open_rosters(
    client: Client, departments: tuple[Department, Department, Department], roles: tuple[str, ...]
) -> None:
    user = sign_in(client, *roles)
    user.is_staff = user.is_superuser = True
    user.save(update_fields=["is_staff", "is_superuser"])
    for path in ("/rosters/", department_url(departments[0]), "/rosters/999999/"):
        assert client.get(path).status_code == 403
    assert b'href="/rosters/"' not in client.get("/overview/").content


@pytest.mark.parametrize(
    ("roles", "visible_indices"),
    [
        (("administrator",), (0, 1, 2)),
        (("membership",), (0, 1, 2)),
        (("board",), (1,)),
        (("department",), (0,)),
        (("board", "department"), (0, 1)),
    ],
)
def test_list_and_direct_urls_share_role_scope(
    client: Client,
    departments: tuple[Department, Department, Department],
    roles: tuple[str, ...],
    visible_indices: tuple[int, ...],
) -> None:
    user = sign_in(client, *roles)
    assigned, released, _ = departments
    assigned.heads.add(user)
    if roles == ("board", "department"):
        released.heads.add(user, User.objects.create_user(username="test-other-head"))

    response = client.get("/rosters/")
    assert response.status_code == 200
    assert b"<h1>Abteilungslisten</h1>" in response.content
    assert b"Alex Muster" not in response.content
    count = len(visible_indices)
    label = "Abteilung" if count == 1 else "Abteilungen"
    assert f"{count} {label}".encode() in response.content
    assert b'href="/rosters/"' in client.get("/overview/").content

    missing = client.get("/rosters/999999/", {"q": "Alex"})
    assert missing.status_code == 404
    for index, department in enumerate(departments):
        path = department_url(department)
        detail = client.get(path, {"q": "Alex"})
        link = f'href="{path}"'.encode()
        if index in visible_indices:
            assert response.content.count(link) == 1
            assert detail.status_code == 200
        else:
            assert link not in response.content
            assert department.name.encode() not in response.content
            assert detail.status_code == 404
            assert detail.content == missing.content


def test_department_search_and_counts_use_only_visible_departments(
    client: Client, departments: tuple[Department, Department, Department]
) -> None:
    user = sign_in(client, "board", "department")
    assigned, released, hidden = departments
    assigned.heads.add(user)

    response = client.get("/rosters/", {"q": "  tUrN  "})
    assert b"1 Abteilung" in response.content
    assert assigned.name.encode() in response.content
    assert released.name.encode() not in response.content
    assert hidden.name.encode() not in response.content

    for query in ("fecht", "Alex Muster"):
        response = client.get("/rosters/", {"q": query})
        assert b"0 Abteilungen" in response.content
        assert b"Keine passende Abteilung gefunden." in response.content
        assert f'href="{department_url(hidden)}"'.encode() not in response.content


def test_detail_search_counts_and_fields_are_scoped_to_one_department(
    client: Client, departments: tuple[Department, Department, Department]
) -> None:
    user = sign_in(client, "department")
    assigned, released, hidden = departments
    assigned.heads.add(user)
    path = department_url(assigned)
    response = client.get(path)
    assert b"2 Personen" in response.content
    assert b"<li>Alex Muster</li>" in response.content
    assert b"<li>Robin Beispiel</li>" in response.content
    for outside in (released.name, hidden.name, "Sam Verborgen", user.username):
        assert outside.encode() not in response.content

    response = client.get(path, {"q": "  aLeX  "})
    assert b"1 Person" in response.content
    assert b"<li>Alex Muster</li>" in response.content
    assert b"Robin Beispiel" not in response.content

    for query in ("Sam", "Fechten"):
        response = client.get(path, {"q": query})
        assert b"0 Personen" in response.content
        assert b"Keine passenden Namen gefunden." in response.content
        assert b"<li>" + query.encode() not in response.content


def test_empty_department_scope_and_empty_roster(
    client: Client, departments: tuple[Department, Department, Department]
) -> None:
    user = sign_in(client, "department")
    _, released, _ = departments
    response = client.get("/rosters/")
    assert response.status_code == 200
    assert b"0 Abteilungen" in response.content
    assert "Keine Abteilungen verfügbar.".encode() in response.content

    released.heads.add(user)
    response = client.get(department_url(released))
    assert response.status_code == 200
    assert b"0 Personen" in response.content
    assert b"In dieser Liste stehen noch keine Namen." in response.content


def test_open_session_rechecks_assignment_release_and_roles(
    client: Client, departments: tuple[Department, Department, Department]
) -> None:
    user = sign_in(client, "board", "department")
    assigned, released, _ = departments
    assigned.heads.add(user)
    assert client.get(department_url(assigned)).status_code == 200
    assert client.get(department_url(released)).status_code == 200

    assigned.heads.remove(user)
    assert client.get(department_url(assigned)).status_code == 404
    assert client.get(department_url(released)).status_code == 200

    released.released_to_board = False
    released.save(update_fields=["released_to_board"])
    assert client.get(department_url(released)).status_code == 404
    assert b"0 Abteilungen" in client.get("/rosters/").content

    user.groups.clear()
    assert client.get("/rosters/").status_code == 403
    assert client.get(department_url(assigned)).status_code == 403
    assert b'href="/rosters/"' not in client.get("/overview/").content


def test_detail_rechecks_assignment_when_loading_names(
    client: Client,
    departments: tuple[Department, Department, Department],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assigned, _, _ = departments
    user = sign_in(client, "department")
    assigned.heads.add(user)
    search_query = rosters._search_query

    def remove_assignment(request: HttpRequest) -> str:
        assigned.heads.remove(user)
        return search_query(request)

    monkeypatch.setattr(rosters, "_search_query", remove_assignment)
    response = client.get(department_url(assigned), {"q": "Alex"})
    assert response.status_code == 200
    assert b"0 Personen" in response.content
    assert b"Alex Muster" not in response.content


@pytest.mark.parametrize("roles", [("administrator", "exporter"), ("department",)])
def test_rosters_are_read_only_uncached_and_have_no_export(
    client: Client,
    departments: tuple[Department, Department, Department],
    roles: tuple[str, ...],
) -> None:
    assigned, _, _ = departments
    user = sign_in(client, *roles)
    if "department" in roles:
        assigned.heads.add(user)
    detail_path = department_url(assigned)
    for path in ("/rosters/", detail_path):
        for response in (client.get(path, {"format": "csv"}), client.head(path)):
            assert response.status_code == 200
            assert response["Content-Type"].startswith("text/html")
            assert "Content-Disposition" not in response
            assert {"private", "no-store"} <= set(response["Cache-Control"].split(", "))
        for method in (client.post, client.put, client.patch, client.delete):
            response = method(path)
            assert response.status_code == 405
            assert response["Allow"] == "GET, HEAD"
        assert client.get(f"{path}export/").status_code == 404
    assert client.get(f"{detail_path}export.csv").status_code == 404
    assert RosterPerson.objects.filter(departments=assigned).count() == 2
