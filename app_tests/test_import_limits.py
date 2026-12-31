"""Exercise the import request limit with synthetic data only."""

from collections.abc import Iterator

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.handlers.wsgi import WSGIRequest
from django.http import HttpRequest, HttpResponse
from django.test import Client, RequestFactory, override_settings

from config.club.import_limits import ImportRequestLimitMiddleware

IMPORT_URL = "/imports/"
LIMIT = 2 * 1024 * 1024


@pytest.fixture(autouse=True)
def use_database_free_csrf_failure_view() -> Iterator[None]:
    with override_settings(CSRF_FAILURE_VIEW="django.views.csrf.csrf_failure"):
        yield


def test_import_request_accepts_exactly_two_mib() -> None:
    body = b"x" * LIMIT
    request = RequestFactory().post(IMPORT_URL, body, content_type="application/octet-stream")
    assert request.META["CONTENT_LENGTH"] == str(LIMIT)

    def downstream(request: HttpRequest) -> HttpResponse:
        assert request.read() == body
        return HttpResponse(status=204)

    response = ImportRequestLimitMiddleware(downstream)(request)

    assert response.status_code == 204


def test_oversized_import_returns_413_instead_of_csrf_error() -> None:
    browser = Client(enforce_csrf_checks=True)
    upload = SimpleUploadedFile("synthetic.csv", b"x" * (LIMIT + 1), content_type="text/csv")

    response = browser.post(IMPORT_URL, {"file": upload})

    assert response.status_code == 413
    assert "Die Importanfrage ist zu groß" in response.content.decode()
    assert "2 MiB" in response.content.decode()


def test_oversized_import_does_not_read_the_body(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_on_read(request: WSGIRequest, size: int = -1) -> bytes:
        pytest.fail("The oversized request body must not be read.")

    browser = Client(enforce_csrf_checks=True)
    browser.cookies[settings.CSRF_COOKIE_NAME] = "a" * 32
    monkeypatch.setattr(WSGIRequest, "read", fail_on_read)

    response = browser.post(IMPORT_URL, {"action": "preview"}, CONTENT_LENGTH=str(LIMIT + 1))

    assert response.status_code == 413


@pytest.mark.parametrize("content_length", [str(LIMIT - 1), str(LIMIT), "", "invalid"])
def test_import_without_oversized_length_still_checks_csrf(content_length: str) -> None:
    browser = Client(enforce_csrf_checks=True)

    response = browser.post(IMPORT_URL, {"action": "preview"}, CONTENT_LENGTH=content_length)

    assert response.status_code == 403


def test_oversized_post_to_other_path_still_checks_csrf() -> None:
    browser = Client(enforce_csrf_checks=True)

    response = browser.post("/", {"username": "synthetic"}, CONTENT_LENGTH=str(LIMIT + 1))

    assert response.status_code == 403


def test_import_get_with_oversized_length_still_redirects_to_login() -> None:
    browser = Client(enforce_csrf_checks=True)

    response = browser.get(IMPORT_URL, CONTENT_LENGTH=str(LIMIT + 1))

    assert response.status_code == 302
