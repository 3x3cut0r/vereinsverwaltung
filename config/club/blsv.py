from datetime import date

from django import forms
from django.core.exceptions import PermissionDenied
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from config.access import allows, roles_for

from .blsv_report import report
from .blsv_workbook import MAX_ROWS, VERIFIED_YEAR, workbook

DEFAULT_CUTOFF = date(VERIFIED_YEAR, 1, 31)
DATE_FORMAT = "%Y-%m-%d"


class CutoffForm(forms.Form):
    cutoff = forms.DateField(
        label=gettext_lazy("Stichtag"),
        input_formats=[DATE_FORMAT],
        widget=forms.DateInput(format=DATE_FORMAT, attrs={"type": "date"}),
    )

    def clean_cutoff(self) -> date:
        cutoff: date = self.cleaned_data["cutoff"]
        if cutoff.year != VERIFIED_YEAR:
            raise forms.ValidationError(
                _("Die BLSV-Vorlage ist nur für %(year)s bestätigt."),
                params={"year": VERIFIED_YEAR},
            )
        return cutoff


@never_cache
@require_http_methods(["GET", "POST"])
def blsv_report(request: HttpRequest) -> HttpResponse:
    if not allows(roles_for(request.user), "export"):
        raise PermissionDenied

    download = request.method == "POST"
    form = CutoffForm(
        request.POST if download else {"cutoff": request.GET.get("cutoff", DEFAULT_CUTOFF)}
    )
    template = "reports/blsv.html"
    if not form.is_valid():
        return render(request, template, {"form": form}, status=400)

    cutoff: date = form.cleaned_data["cutoff"]
    result = report(cutoff)
    row_count = len(result.rows)
    issues = list(result.issues)
    if row_count > MAX_ROWS:
        issues.append(
            _("Die Excel-Vorlage erlaubt höchstens %(limit)s Exportzeilen.") % {"limit": MAX_ROWS}
        )

    if download and not issues:
        return HttpResponse(
            workbook(cutoff, result.rows),
            content_type="application/vnd.ms-excel",
            headers={
                "Content-Disposition": f'attachment; filename="blsv-{cutoff.isoformat()}.xls"'
            },
        )

    return render(
        request,
        template,
        {
            "form": form,
            "cutoff": cutoff,
            "members": result.members,
            "row_count": row_count,
            "walking": result.walking,
            "issues": issues,
        },
        status=400 if download else 200,
    )
