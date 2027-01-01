from datetime import date
from itertools import groupby

from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from config.access import roles_for
from config.club.age_review import review_children
from config.club.fee_calculation import calculate_fee
from config.club.fee_forms import (
    AGE_TARGET_CLASSES,
    CLASSIFICATION_CHOICES,
    AgeTargetForm,
    AgeTimingForm,
    AssignForm,
    CalculateForm,
    ClassifyForm,
    ExceptionForm,
    TariffForm,
)
from config.club.models import (
    AgeTarget,
    AgeTiming,
    Contract,
    FeeAssignment,
    FeeException,
    TariffVersion,
)


def _treasurer(request: HttpRequest) -> User:
    if not isinstance(request.user, User) or "treasurer" not in roles_for(request.user):
        raise PermissionDenied
    return request.user


@never_cache
@require_http_methods(["GET"])
def age_review(request: HttpRequest) -> HttpResponse:
    _treasurer(request)
    raw = request.GET.get("as_of", timezone.localdate().isoformat())
    try:
        as_of = date.fromisoformat(raw)
    except ValueError:
        as_of = None
    if not as_of or as_of.isoformat() != raw or len(request.GET.getlist("as_of")) > 1:
        return render(request, "fees/age_review.html", {"invalid": True}, status=400)
    return render(
        request,
        "fees/age_review.html",
        {
            "as_of": as_of,
            "rows": review_children(as_of),
            "child_switch": AgeTiming.objects.filter(pk=1, child_switch=True).exists(),
        },
    )


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def age_settings(request: HttpRequest) -> HttpResponse:
    _treasurer(request)
    if request.method == "POST":
        form = AgeTimingForm(request.POST)
        if "child_switch" in request.POST and request.POST.getlist("child_switch") not in (
            ["on"],
            ["off"],
        ):
            form.add_error("child_switch", _("Wähle genau eine Option aus."))
        if form.is_valid():
            defaults = {"timing": form.cleaned_data["timing"]}
            if switch := form.cleaned_data["child_switch"]:
                defaults["child_switch"] = switch == "on"
            AgeTiming.objects.update_or_create(pk=1, defaults=defaults)
            return redirect(reverse("age-settings", query={"saved": "1"}))
        return render(request, "fees/age_settings.html", {"form": form}, status=400)

    settings = AgeTiming.objects.filter(pk=1).first() or AgeTiming()
    form = AgeTimingForm(
        initial={
            "timing": settings.timing,
            "child_switch": "on" if settings.child_switch else "off",
        }
    )
    return render(
        request, "fees/age_settings.html", {"form": form, "saved": request.GET.get("saved") == "1"}
    )


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def age_targets(request: HttpRequest) -> HttpResponse:
    actor = _treasurer(request)
    form = AgeTargetForm(request.POST if request.method == "POST" else None)
    status = 200
    if request.method == "POST":
        if not form.is_valid():
            status = 400
        else:
            try:
                with transaction.atomic():
                    AgeTarget.objects.create(created_by=actor, **form.cleaned_data)
                return redirect("age-targets")
            except IntegrityError as error:
                diagnostics = getattr(error.__cause__, "diag", None)
                if getattr(diagnostics, "constraint_name", None) != "club_age_target_year_age":
                    raise
                form.add_error(
                    None, _("Für dieses Jahr und Alter ist bereits ein Zieltarif festgelegt.")
                )
                status = 409

    selected = {
        (year, age): name
        for year, age, name in AgeTarget.objects.values_list("year", "age", "tariff__name")
    }
    years = []
    for year, versions in groupby(
        TariffVersion.objects.order_by("-year", "name", "pk"), lambda tariff: tariff.year
    ):
        tariffs_for_year = list(versions)
        years.append(
            (
                year,
                [
                    {
                        "age": age,
                        "classification": classification.label,
                        "selected": selected.get((year, age)),
                        "options": [
                            tariff
                            for tariff in tariffs_for_year
                            if tariff.classification == classification
                        ],
                    }
                    for age, classification in AGE_TARGET_CLASSES.items()
                ],
            )
        )
    return render(request, "fees/age_targets.html", {"years": years, "form": form}, status=status)


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def tariffs(request: HttpRequest) -> HttpResponse:
    actor = _treasurer(request)
    form = TariffForm()
    status = 200
    error_message = ""
    if request.method == "POST" and request.POST.get("action") == "classify":
        choice = ClassifyForm(request.POST)
        if not choice.is_valid():
            status = 400
            error_message = "Bitte wähle einen Tarif und eine gültige Tarifklasse."
        else:
            updated = TariffVersion.objects.filter(
                pk=choice.cleaned_data["tariff_id"],
                classification=TariffVersion.Classification.UNKNOWN,
            ).update(classification=choice.cleaned_data["classification"])
            if updated:
                return redirect("tariffs")
            status = 409
            error_message = "Der Tarif ist bereits zugeordnet oder nicht mehr verfügbar."
    elif request.method == "POST":
        if request.POST.get("action") != "tariff":
            raise PermissionDenied
        form = TariffForm(request.POST)
        if form.is_valid():
            try:
                with transaction.atomic():
                    TariffVersion.objects.create(created_by=actor, **form.cleaned_data)
                return redirect("tariffs")
            except IntegrityError as error:
                if getattr(error.__cause__, "sqlstate", None) != "23505":
                    raise
                form.add_error(None, "Dieser Tarif ist für das Beitragsjahr bereits angelegt.")
    return render(
        request,
        "fees/tariffs.html",
        {
            "tariff_form": form,
            "tariffs": TariffVersion.objects.order_by("-year", "name"),
            "classification_choices": CLASSIFICATION_CHOICES,
            "classification_error": error_message,
        },
        status=status,
    )


@transaction.atomic
def _record_exception(contract: Contract, form: ExceptionForm, actor: User) -> None:
    get_object_or_404(Contract.objects.select_for_update(), pk=contract.pk)
    data = form.cleaned_data
    if FeeException.objects.filter(
        contract=contract, start__lte=data["end"], end__gte=data["start"]
    ).exists():
        raise ValidationError("Der Zeitraum überschneidet sich mit einer bestehenden Ausnahme.")
    FeeException.objects.create(contract=contract, created_by=actor, **data)


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def contract_fees(request: HttpRequest, pk: int) -> HttpResponse:
    actor = _treasurer(request)
    contract = get_object_or_404(Contract.objects.select_related("department"), pk=pk)
    action = request.POST.get("action") if request.method == "POST" else None
    if request.method == "POST" and action not in {"assign", "exception", "calculate"}:
        raise PermissionDenied
    assign = AssignForm(request.POST if action == "assign" else None)
    exception = ExceptionForm(request.POST if action == "exception" else None)
    calculate = CalculateForm(request.POST if action == "calculate" else None)
    result = None
    if assign.is_valid():
        tariff = assign.cleaned_data["tariff"]
        try:
            with transaction.atomic():
                FeeAssignment.objects.create(
                    contract=contract, year=tariff.year, tariff=tariff, created_by=actor
                )
            return redirect("contract_fees", pk=pk)
        except IntegrityError as error:
            if getattr(error.__cause__, "sqlstate", None) != "23505":
                raise
            assign.add_error("tariff", "Für dieses Jahr ist bereits ein Tarif zugeordnet.")
    elif exception.is_valid():
        try:
            _record_exception(contract, exception, actor)
            return redirect("contract_fees", pk=pk)
        except ValidationError as error:
            exception.add_error(None, error)
    elif calculate.is_valid():
        result = calculate_fee(contract, **calculate.cleaned_data)
    return render(
        request,
        "fees/contract.html",
        {
            "contract": contract,
            "assign_form": assign,
            "exception_form": exception,
            "calculate_form": calculate,
            "result": result,
            "assignments": FeeAssignment.objects.filter(contract=contract)
            .select_related("tariff")
            .order_by("-year"),
            "exceptions": FeeException.objects.filter(contract=contract).order_by("-start"),
        },
    )
