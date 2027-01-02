import re
from datetime import date
from io import BytesIO
from urllib.parse import urlencode

from django import forms
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils.timezone import localdate
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET
from openpyxl import Workbook

from config.access import allows, roles_for

from .models import Membership, Person

type Row = tuple[str, date, int]
DATE_FORMAT = "%Y-%m-%d"


class BirthdayForm(forms.Form):
    date = forms.DateField(
        label=gettext_lazy("Stichtag"),
        initial=localdate,
        input_formats=[DATE_FORMAT],
        widget=forms.DateInput(format=DATE_FORMAT, attrs={"type": "date"}),
    )
    ages = forms.CharField(label=gettext_lazy("Altersstufen"), max_length=500)

    def clean_ages(self) -> set[int]:
        values = [part.strip() for part in self.cleaned_data["ages"].split(",")]
        if not all(re.fullmatch(r"[0-9]{1,3}", part) for part in values):
            raise forms.ValidationError(_("Ganze Zahlen mit Kommas trennen, z. B. 30, 40."))
        return {int(part) for part in values}


def birthday_rows(cutoff: date, ages: set[int]) -> list[Row]:
    periods = Membership.objects.filter(Q(end__isnull=True) | Q(end__gte=cutoff), start__lte=cutoff)
    people = (
        Person.objects.filter(pk__in=periods.values("member__person_id"), birth_date__lte=cutoff)
        .only("first_name", "last_name", "birth_date")
        .order_by("last_name", "first_name", "pk")
    )
    rows = []
    for person in people.iterator():
        birth = person.birth_date
        if birth is None:
            continue
        age = cutoff.year - birth.year - ((cutoff.month, cutoff.day) < (birth.month, birth.day))
        if age in ages:
            name = f"{person.first_name} {person.last_name}"
            name = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "\ufffd", name)
            rows.append((name, birth, age))
    return rows


def spreadsheet(cutoff: date, rows: list[Row]) -> HttpResponse:
    book = Workbook(iso_dates=True)
    sheet = book["Sheet"]
    sheet.title = "birthdays"
    sheet.append([_("Name"), _("Geburtsdatum"), _("Alter")])
    sheet.column_dimensions["A"].width = 35
    sheet.column_dimensions["B"].width = 18
    for index, (name, birth, age) in enumerate(rows, start=2):
        sheet.cell(index, 1, name).data_type = "s"
        sheet.cell(index, 2, birth).number_format = "DD.MM.YYYY"
        sheet.cell(index, 3, age)
    output = BytesIO()
    book.save(output)
    return HttpResponse(
        output.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="birthdays-{cutoff}.xlsx"'},
    )


@never_cache
@require_GET
def report(request: HttpRequest) -> HttpResponse:
    roles = roles_for(request.user)
    download = "download" in request.GET
    can_export = allows(roles, "export_birthdays")
    if not allows(roles, "view_birthdays") or (download and not can_export):
        return render(request, "403.html", status=403)

    template = "reports/birthdays.html"
    form = BirthdayForm(request.GET or None)
    if not form.is_bound:
        return render(request, template, {"form": form, "rows": None})
    form.full_clean()
    if any(len(values) != 1 for key, values in request.GET.lists()) or (
        download and request.GET["download"] != "1"
    ):
        form.add_error(None, _("Prüfe die Angaben. Jeder Parameter darf nur einmal vorkommen."))
    if not form.is_valid():
        return render(request, template, {"form": form, "rows": None}, status=400)

    cutoff: date = form.cleaned_data["date"]
    rows = birthday_rows(cutoff, form.cleaned_data["ages"])
    if download:
        return spreadsheet(cutoff, rows)
    query = urlencode({"date": cutoff.isoformat(), "ages": request.GET["ages"], "download": 1})
    context = {"form": form, "rows": rows, "download_query": query if can_export else ""}
    return render(request, template, context)
