"""Exercise BLSV authorization, preview and download (R01, R02, R06)."""

from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.test import Client

URL = "/reports/blsv/"
DEFAULT = date(2027, 1, 31)
CUTOFF = date(2027, 2, 15)
ROWS = [("", "Exportname", "Mika", "", "d", "01.02.1999", code) for code in ("34", "20")]
ISSUE = "Spartennummer fehlt."


def sign_in(client: Client, role: str) -> User:
    user = User.objects.create_user(username="blsv-tester")
    user.groups.add(Group.objects.create(name=role))
    client.force_login(user)
    return user


@pytest.fixture
def exporter(client: Client, db: None) -> Client:
    sign_in(client, "exporter")
    return client


@pytest.fixture
def services(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock]:
    report = Mock(return_value=SimpleNamespace(rows=ROWS, issues=[], members=1, walking=True))
    workbook = Mock(return_value=b"xls payload")
    monkeypatch.setattr("config.club.blsv.report", report)
    monkeypatch.setattr("config.club.blsv.workbook", workbook)
    return report, workbook


def test_anonymous_preview_and_download_redirect_to_login(client: Client) -> None:
    for response in (client.get(URL), client.post(URL, {"cutoff": DEFAULT.isoformat()})):
        assert response.status_code == 302
        assert response["Location"] == f"/?next={URL}"


def test_non_exporter_cannot_see_link_or_access_report(
    client: Client, db: None, services: tuple[Mock, Mock]
) -> None:
    sign_in(client, "administrator")
    assert f'href="{URL}"'.encode() not in client.get("/overview/").content
    assert client.get(URL).status_code == 403
    assert client.post(URL, {"cutoff": DEFAULT.isoformat()}).status_code == 403
    for service in services:
        service.assert_not_called()


def test_exporter_previews_counts_and_confirmed_walking_mapping(
    exporter: Client, services: tuple[Mock, Mock]
) -> None:
    report, workbook = services
    assert f'href="{URL}"'.encode() in exporter.get("/overview/").content
    response = exporter.get(URL, {"download": "1"})
    assert response.status_code == 200
    assert "no-store" in response["Cache-Control"]
    assert "Content-Disposition" not in response
    html = response.content.decode()
    assert f'value="{DEFAULT.isoformat()}"' in html
    assert "Mitglieder: 1" in html
    assert "Exportzeilen: 2" in html
    assert "Walking" in html and "34" in html and "17" in html and "bestätigt" in html
    assert "Exportname" not in html
    report.assert_called_once_with(DEFAULT)
    workbook.assert_not_called()


def test_post_uses_fresh_rows_for_edited_cutoff(
    exporter: Client, services: tuple[Mock, Mock]
) -> None:
    report, workbook = services
    preview = exporter.get(URL, {"cutoff": CUTOFF.isoformat()})
    assert preview.status_code == 200
    assert CUTOFF.isoformat().encode() in preview.content
    report.assert_called_once_with(CUTOFF)
    fresh_rows = ROWS[:1]
    report.return_value.rows = fresh_rows

    response = exporter.post(URL, {"cutoff": CUTOFF.isoformat()})
    assert response.status_code == 200
    assert response["Content-Type"] == "application/vnd.ms-excel"
    assert response["Content-Disposition"] == 'attachment; filename="blsv-2027-02-15.xls"'
    assert "no-store" in response["Cache-Control"]
    assert response.content == b"xls payload"
    assert report.call_count == 2
    assert report.call_args.args == (CUTOFF,)
    workbook.assert_called_once_with(CUTOFF, fresh_rows)


@pytest.mark.parametrize("cutoff", ["", "2027-02-30", "2026-01-31", "2028-01-31"])
def test_invalid_or_unverified_date_blocks_preview_and_download(
    exporter: Client, cutoff: str, services: tuple[Mock, Mock]
) -> None:
    for response in (exporter.get(URL, {"cutoff": cutoff}), exporter.post(URL, {"cutoff": cutoff})):
        assert response.status_code == 400
        assert "Content-Disposition" not in response
        assert "no-store" in response["Cache-Control"]
        assert b"errorlist" in response.content
    for service in services:
        service.assert_not_called()


@pytest.mark.parametrize("too_many_rows", [False, True])
def test_fresh_blockers_prevent_download(
    exporter: Client,
    services: tuple[Mock, Mock],
    monkeypatch: pytest.MonkeyPatch,
    too_many_rows: bool,
) -> None:
    report, workbook = services
    monkeypatch.setattr("config.club.blsv.MAX_ROWS", len(ROWS))
    assert b"Excel herunterladen" in exporter.get(URL).content
    if too_many_rows:
        report.return_value.rows = [*ROWS, ROWS[0]]
    else:
        report.return_value.issues = [ISSUE]

    preview = exporter.get(URL)
    assert preview.status_code == 200
    response = exporter.post(URL, {"cutoff": DEFAULT.isoformat()})
    assert response.status_code == 400
    for page in (preview, response):
        assert ("höchstens 2" if too_many_rows else ISSUE) in page.content.decode()
        assert b"Excel herunterladen" not in page.content
        assert "Content-Disposition" not in page
    assert report.call_count == 3
    workbook.assert_not_called()


def test_download_requires_csrf(db: None, services: tuple[Mock, Mock]) -> None:
    client = Client(enforce_csrf_checks=True)
    sign_in(client, "exporter")
    assert client.post(URL, {"cutoff": DEFAULT.isoformat()}).status_code == 403
    for service in services:
        service.assert_not_called()

    assert client.get(URL).status_code == 200
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    response = client.post(URL, {"cutoff": DEFAULT.isoformat(), "csrfmiddlewaretoken": token})
    assert response.status_code == 200
    assert response["Content-Type"] == "application/vnd.ms-excel"
