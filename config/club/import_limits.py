"""Limit declared import request sizes before CSRF can parse form data."""

from collections.abc import Callable
from http import HTTPStatus

from django.http import HttpRequest, HttpResponse, HttpResponseBase

MAX_IMPORT_REQUEST_BYTES = 2 * 1024 * 1024


class ImportRequestLimitMiddleware:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponseBase]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponseBase:
        if request.method == "POST" and request.path_info == "/imports/":
            try:
                content_length = int(request.META.get("CONTENT_LENGTH") or "0")
            except ValueError:
                content_length = 0

            if content_length > MAX_IMPORT_REQUEST_BYTES:
                return HttpResponse(
                    "Die Importanfrage ist zu groß. Die maximale Größe beträgt 2 MiB.",
                    status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    content_type="text/plain; charset=utf-8",
                )

        return self.get_response(request)
