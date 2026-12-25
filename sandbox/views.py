from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_safe

from sandbox.models import Sample


@require_safe
def home(request: HttpRequest) -> HttpResponse:
    samples = Sample.objects.order_by("code")
    return render(request, "sandbox/home.html", {"samples": samples})
