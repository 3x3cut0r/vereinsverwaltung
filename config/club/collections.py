from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Any

from django import forms
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from .collection_schedule import evaluate, route_date
from .fee_calculation import ZERO, apply_credit, apply_rate, voucher_credits
from .fees import _treasurer
from .models import (
    CollectionPlan,
    CollectionSchedule,
    Contract,
    ContractMember,
    FeeAssignment,
    FeeException,
    Mandate,
    TariffVersion,
)


def _date_field(label: str) -> forms.DateField:
    return forms.DateField(
        label=label,
        required=False,
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )


class ScheduleForm(forms.Form):
    year = forms.IntegerField(label="Beitragsjahr", min_value=1000, max_value=9999)
    second_date = _date_field("Zweiter Einzugstermin")
    use_december = forms.BooleanField(
        label="Statt eigener Angabe den 1. Dezember verwenden", required=False
    )
    allow_other = forms.BooleanField(label="Andere Zahlungsarten zulassen", required=False)

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if self.errors:
            return data
        year = data["year"]
        second = data["second_date"]
        if bool(second) == data["use_december"]:
            raise forms.ValidationError("Bitte einen Termin angeben oder den 1. Dezember wählen.")
        second = second or date(year, 12, 1)
        if (
            second.year != year
            or TariffVersion.objects.filter(year=year, annual_date__gte=second).exists()
        ):
            raise forms.ValidationError(
                "Der zweite Termin muss im Beitragsjahr nach dem Jahreslauf liegen."
            )
        data["second_date"] = second
        return data


class PlanForm(forms.Form):
    method = forms.ChoiceField(
        label="Zahlungsart", choices=[("sepa", "Lastschrift")], initial="sepa"
    )
    manual_date = _date_field("Manueller Termin (leer für reguläre Planung)")
    covered_until = _date_field("Beitrag bereits gedeckt bis einschließlich")
    coverage_confirmed = forms.BooleanField(
        label="Deckung geprüft (leeres Datum: keine Vorabdeckung)", required=False
    )
    transitions_confirmed = forms.BooleanField(label="Übergänge geklärt", required=False)


@dataclass(frozen=True)
class CalendarRow:
    assignment: FeeAssignment
    plan: CollectionPlan | None
    target: date | None
    late: bool
    needs_review: bool
    reason: str = ""


def _calendar(
    schedules: dict[int, CollectionSchedule],
) -> tuple[list[CalendarRow], list[CalendarRow], list[CalendarRow]]:
    periods: dict[int, list[tuple[date, date]]] = defaultdict(list)
    evidence: dict[int, list[tuple[date, date]]] = defaultdict(list)
    exceptions: dict[int, list[FeeException]] = defaultdict(list)
    credits = voucher_credits()
    for exception in FeeException.objects.select_related("contract"):
        exceptions[exception.contract.pk].append(exception)
    for key, start, end in ContractMember.objects.values_list("contract_id", "start", "end"):
        periods[key].append((start, end or date.max))
    for key, start, end, payer_start, payer_end in Mandate.objects.values_list(
        "payer__contract_id", "start", "end", "payer__start", "payer__end"
    ):
        evidence[key].append((max(start, payer_start), min(end or date.max, payer_end or date.max)))
    regular: list[CalendarRow] = []
    follow_up: list[CalendarRow] = []
    other: list[CalendarRow] = []
    assignments = FeeAssignment.objects.select_related(
        "contract", "tariff", "collection_plan"
    ).order_by("-year", "pk")
    for assignment in assignments:
        schedule = schedules.get(assignment.year)
        plan = getattr(assignment, "collection_plan", None)
        if plan and plan.method != "sepa":
            disabled = not schedule or not schedule.allow_other
            other.append(CalendarRow(assignment, plan, None, False, disabled))
            continue
        key = assignment.contract.pk
        year = assignment.year
        starts = [start for start, end in periods[key] if start.year <= year <= end.year]
        first = min(starts, default=None)
        target, late = route_date(assignment, first, schedule.second_date if schedule else None)
        if plan and plan.manual_date:
            target = plan.manual_date
        reason = ""
        if first:
            effective = max(first, assignment.tariff.annual_date)
            active = [item for item in exceptions[key] if item.start <= effective <= item.end]
            rate = apply_credit(
                apply_rate(assignment.tariff, effective, active), credits.get(assignment.pk, ZERO)
            )
            if rate.status != "due":
                reason = rate.reason
                target = None
        if target and not _valid_window(assignment, first, target, periods[key], evidence[key]):
            target = None
        (follow_up if late else regular).append(
            CalendarRow(assignment, plan, target, late, target is None, reason)
        )
    return regular, follow_up, other


def _valid_window(
    assignment: FeeAssignment,
    first: date | None,
    target: date,
    periods: list[tuple[date, date]],
    evidence: list[tuple[date, date]],
) -> bool:
    if first is None:
        return False
    if first.year == assignment.year and any(start < first for start, _ in periods):
        return False
    effective = max(first, assignment.tariff.annual_date)
    return (
        target >= effective
        and any(start <= effective <= end for start, end in periods)
        and any(start <= target <= end for start, end in evidence)
    )


@never_cache
@require_http_methods(["GET", "POST"])
def collection_list(request: HttpRequest) -> HttpResponse:
    actor = _treasurer(request)
    form = ScheduleForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        data = form.cleaned_data
        CollectionSchedule.objects.update_or_create(
            year=data["year"],
            defaults={
                "second_date": data["second_date"],
                "allow_other": data["allow_other"],
                "updated_by": actor,
            },
        )
        return redirect("collection_list")
    schedules = {s.year: s for s in CollectionSchedule.objects.order_by("-year")}
    stale_years = {
        year
        for year, annual in TariffVersion.objects.values_list("year", "annual_date")
        if year in schedules and annual >= schedules[year].second_date
    }
    regular, follow_up, other = _calendar(schedules)
    return render(
        request,
        "fees/collections.html",
        {
            "form": form,
            "schedules": schedules.values(),
            "stale_years": stale_years,
            "regular": regular,
            "follow_up": follow_up,
            "other": other,
        },
    )


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@transaction.atomic
def collection_detail(request: HttpRequest, pk: int) -> HttpResponse:
    actor = _treasurer(request)
    action = request.POST.get("action") if request.method == "POST" else None
    if request.method == "POST" and action not in {"save", "check"}:
        raise PermissionDenied
    assignments = FeeAssignment.objects.select_related("contract", "tariff")
    schedules = CollectionSchedule.objects.all()
    if action == "save":
        assignments = assignments.select_for_update(of=("self",))
        schedules = schedules.select_for_update()
    assignment = get_object_or_404(assignments, pk=pk)
    schedule = schedules.filter(year=assignment.year).first()
    plan = CollectionPlan.objects.filter(assignment=assignment).first()
    other_disabled = bool(
        plan and plan.method == "other" and not (schedule and schedule.allow_other)
    )
    form = PlanForm(
        request.POST if action else None,
        initial={
            "method": plan.method if plan else "sepa",
            "manual_date": plan.manual_date if plan else None,
        },
    )
    if schedule and schedule.allow_other:
        form.fields["method"] = forms.ChoiceField(
            label="Zahlungsart", choices=[("sepa", "Lastschrift"), ("other", "Andere (kein SEPA)")]
        )
    elif other_disabled:
        form.fields["method"] = forms.ChoiceField(
            label="Zahlungsart", choices=[("", "Bitte wählen"), ("sepa", "Lastschrift")]
        )
    result = None
    if form.is_valid():
        data = form.cleaned_data
        if action == "save":
            Contract.objects.select_for_update().get(pk=assignment.contract.pk)
        result = evaluate(assignment, **data)
        if action == "save":
            other = data["method"] == "other" and data["manual_date"] is None
            if result.status == "planned" or other:
                CollectionPlan.objects.update_or_create(
                    assignment=assignment,
                    defaults={
                        "method": data["method"],
                        "manual_date": data["manual_date"],
                        "updated_by": actor,
                    },
                )
                return redirect("collection_detail", pk=pk)
            form.add_error(None, "Die Angaben wurden nicht gespeichert. Bitte prüfe den Hinweis.")
    return render(
        request,
        "fees/collection_detail.html",
        {
            "assignment": assignment,
            "plan": plan,
            "other_disabled": other_disabled,
            "form": form,
            "result": result,
        },
    )
