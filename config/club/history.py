"""Dated changes to a member's club and department history."""

from datetime import date

from django import forms
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseNotAllowed, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from .models import Affiliation, Department, Member, Membership

TITLES = {
    "reentry": gettext_lazy("Wiedereintritt erfassen"),
    "notice": gettext_lazy("Austrittsmitteilung erfassen oder korrigieren"),
    "confirm-exit": gettext_lazy("Vereinsaustritt bestätigen"),
    "correct-period": gettext_lazy("Mitgliedschaftsdaten korrigieren"),
    "join-department": gettext_lazy("Abteilungsbeitritt erfassen"),
    "exit-department": gettext_lazy("Abteilungsaustritt erfassen"),
    "correct-department": gettext_lazy("Abteilungsdaten korrigieren"),
}
AFFILIATION_ACTIONS = {"exit-department", "correct-department"}


def date_field(label: str, *, required: bool = True) -> forms.DateField:
    return forms.DateField(
        label=label,
        required=required,
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )


class HistoryForm(forms.Form):
    revision = forms.IntegerField(min_value=1, widget=forms.HiddenInput)

    def __init__(
        self,
        data: QueryDict | None,
        action: str,
        member: Member,
        period: Membership | None,
        affiliation: Affiliation | None,
    ) -> None:
        super().__init__(data, initial={"revision": member.revision})
        if action in {"reentry", "correct-period", "join-department", "correct-department"}:
            self.fields["start"] = date_field(_("Beginn"))
        if action == "notice":
            self.fields["notice"] = date_field(_("Eingang der Austrittsmitteilung"), required=False)
        if action in {"confirm-exit", "correct-period"}:
            self.fields["end"] = date_field(
                _("Bestätigtes Vereinsende"), required=action == "confirm-exit"
            )
        if action in {"exit-department", "correct-department"}:
            self.fields["end"] = date_field(_("Letzter Tag"), required=action == "exit-department")
        if action == "join-department":
            self.fields["department"] = forms.ModelChoiceField(
                label=_("Abteilung"), queryset=Department.objects.order_by("name")
            )
            self.order_fields(["revision", "department", "start"])
        if period is not None and action == "correct-period":
            self.initial.update(start=period.start, end=period.end)
        if period is not None and action == "notice":
            self.initial["notice"] = period.notice
        if affiliation is not None and action == "correct-department":
            self.initial.update(
                start=affiliation.start,
                end=None if affiliation.end_at_club_exit else affiliation.end,
            )

    def date_error(self, message: str) -> None:
        self.add_error("start" if "start" in self.fields else "end", message)


def overlaps(start: date, end: date | None, other: Membership | Affiliation) -> bool:
    """An end date is the last included day; an unset end is open."""
    return (end is None or other.start <= end) and (other.end is None or start <= other.end)


def disputed_deadline(period: Membership) -> bool:
    notice = period.notice
    if notice is None:
        return period.end is not None
    year_end = date(notice.year, 12, 31)
    return (year_end - notice).days < 28 or period.end not in {None, year_end}


def save_period(form: HistoryForm, period: Membership, start: date, end: date | None) -> None:
    if end is not None and (end < start or (period.notice is not None and end < period.notice)):
        form.add_error("end", _("Das Ende darf nicht vor Beginn oder Mitteilung liegen."))
    elif end is not None and end != period.end and (end.month, end.day) != (12, 31):
        form.add_error("end", _("Bestätige ein Vereinsende zum 31. Dezember."))
    elif period.notice is not None and period.notice < start:
        form.date_error(_("Der Beginn darf nicht nach der Austrittsmitteilung liegen."))
    elif any(
        overlaps(start, end, other)
        for other in Membership.objects.filter(member=period.member).exclude(pk=period.pk)
    ):
        form.date_error(_("Der Zeitraum überschneidet sich mit einer Mitgliedschaft."))
    elif any(
        row.start < start
        or (end is not None and row.start > end)
        or (end is not None and not row.end_at_club_exit and row.end is not None and row.end > end)
        for row in Affiliation.objects.filter(membership=period)
    ):
        form.add_error(
            None, _("Korrigiere zuerst die Abteilungszeiträume außerhalb der Mitgliedschaft.")
        )
    else:
        period.start, period.end = start, end
        period.save(update_fields=["start", "end"])
        follows_club_end = Q(end_at_club_exit=True)
        if end is not None:
            follows_club_end |= Q(end__isnull=True)
        Affiliation.objects.filter(follows_club_end, membership=period).update(
            end=end, end_at_club_exit=end is not None
        )


def save_affiliation(
    form: HistoryForm, row: Affiliation, start: date, explicit_end: date | None
) -> None:
    period = row.membership
    end = explicit_end if explicit_end is not None else period.end
    if start < period.start or (period.end is not None and start > period.end):
        form.date_error(_("Der Beginn muss innerhalb der Mitgliedschaft liegen."))
    elif end is not None and end < start:
        form.add_error("end", _("Das Ende darf nicht vor dem Beginn liegen."))
    elif end is not None and period.end is not None and end > period.end:
        form.add_error("end", _("Das Ende muss innerhalb der Mitgliedschaft liegen."))
    elif any(
        overlaps(start, end, other)
        for other in Affiliation.objects.filter(
            membership=period, department=row.department
        ).exclude(pk=row.pk)
    ):
        form.date_error(_("Der Zeitraum überschneidet sich in derselben Abteilung."))
    else:
        row.start, row.end = start, end
        row.end_at_club_exit = explicit_end is None and period.end is not None
        row.save()


def apply_change(
    form: HistoryForm,
    action: str,
    member: Member,
    period: Membership | None,
    affiliation: Affiliation | None,
) -> None:
    data = form.cleaned_data
    if period is None:
        start = data["start"]
        existing = list(Membership.objects.filter(member=member))
        if not existing or any(overlaps(start, None, other) for other in existing):
            form.add_error(
                "start", _("Der Wiedereintritt muss nach dem letzten Vereinsende liegen.")
            )
        else:
            Membership.objects.create(member=member, start=start)
    elif action == "notice":
        notice = data["notice"]
        if notice is not None and (notice < period.start or (period.end and notice > period.end)):
            form.add_error("notice", _("Die Mitteilung muss innerhalb der Mitgliedschaft liegen."))
        else:
            period.notice = notice
            period.save(update_fields=["notice"])
    elif action in {"confirm-exit", "correct-period"}:
        if action == "confirm-exit" and period.end is not None:
            form.add_error(None, _("Das Vereinsende wurde bereits bestätigt. Nutze die Korrektur."))
        else:
            save_period(form, period, data.get("start", period.start), data["end"])
    elif action == "join-department":
        row = Affiliation(membership=period, department=data["department"])
        save_affiliation(form, row, data["start"], None)
    elif affiliation is not None:
        if action == "exit-department" and affiliation.end is not None:
            form.add_error(
                None, _("Der Abteilungsaustritt ist bereits erfasst. Nutze die Korrektur.")
            )
        else:
            save_affiliation(form, affiliation, data.get("start", affiliation.start), data["end"])


def return_suffix(suffix: str) -> str:
    query = QueryDict(suffix.removeprefix("?"), mutable=True)
    controls = {"action", "period", "affiliation"}.intersection(query)
    if not controls:
        return suffix
    for key in controls:
        del query[key]
    return f"?{query.urlencode()}" if query else ""


def selected_id(request: HttpRequest, key: str) -> int:
    value = request.GET.get(key, "")
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise Http404
    return int(value)


def change(request: HttpRequest, member: Member, suffix: str) -> HttpResponse:
    """Render or change history for the authorized member locked by the caller."""
    if request.method not in {"GET", "POST"}:
        return HttpResponseNotAllowed(["GET", "POST"])

    suffix = return_suffix(suffix)
    detail_url = reverse("member-detail", kwargs={"pk": member.pk}) + suffix
    action = request.GET.get("action", "")
    period = affiliation = form = None
    status = 200
    if action:
        if action not in TITLES:
            raise Http404
        if action != "reentry":
            period = get_object_or_404(Membership, member=member, pk=selected_id(request, "period"))
            if action in AFFILIATION_ACTIONS:
                affiliation = get_object_or_404(
                    Affiliation.objects.select_related("department"),
                    membership=period,
                    pk=selected_id(request, "affiliation"),
                )
        form = HistoryForm(
            request.POST if request.method == "POST" else None, action, member, period, affiliation
        )
        if request.method == "POST":
            valid = form.is_valid()
            if form.cleaned_data.get("revision") != member.revision:
                form.add_error(None, _("Der Verlauf wurde geändert. Lade die Seite neu."))
                status = 409
            elif valid:
                apply_change(form, action, member, period, affiliation)
                if not form.errors:
                    member.revision += 1
                    member.save(update_fields=["revision"])
                    return redirect(detail_url)
    elif request.method == "POST":
        raise Http404

    periods = list(
        Membership.objects.filter(member=member)
        .order_by("start", "pk")
        .prefetch_related("affiliations__department")
    )
    return render(
        request,
        "members/history.html",
        {
            "member": member,
            "suffix": suffix,
            "detail_url": detail_url,
            "action_url": reverse("member-history", kwargs={"pk": member.pk})
            + (suffix + "&" if suffix else "?"),
            "periods": periods,
            "editable_history": True,
            "warnings": {row.pk for row in periods if disputed_deadline(row)},
            "action": action,
            "action_title": TITLES.get(action),
            "form": form,
            "selected_period": period,
            "selected_affiliation": affiliation,
        },
        status=status,
    )
