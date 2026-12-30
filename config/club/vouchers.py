from datetime import date
from hashlib import pbkdf2_hmac

from django import forms
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from .fees import _treasurer
from .models import ContractMember, FeeAssignment, Member, Voucher, VoucherProgram
from .voucher_forms import ProgramForm, RegisterForm


@sensitive_variables("code")
def _fingerprint(program: VoucherProgram, code: str) -> str:
    salt = f"voucher:{program.pk}:{program.created_at.isoformat()}".encode()
    return pbkdf2_hmac("sha256", code.strip().encode(), salt, 600_000).hex()


def _check_member(assignment: FeeAssignment, member: Member) -> None:
    if (
        not ContractMember.objects.filter(
            Q(end__isnull=True) | Q(end__gte=date(assignment.year, 1, 1)),
            contract=assignment.contract,
            member=member,
            start__lte=date(assignment.year, 12, 31),
        )
        .exclude(role="unknown")
        .exists()
    ):
        raise ValidationError("Für das Beitragsjahr fehlt eine eindeutige Vertragszuordnung.")


def _check_dates(program: VoucherProgram) -> None:
    if timezone.localdate() > min(program.expires_on, program.deadline):
        raise ValidationError("Annahme- oder Einreichungsfrist abgelaufen.")


@transaction.atomic
@sensitive_variables()
def _register(form: RegisterForm, actor: User) -> Voucher:
    data = form.cleaned_data
    program = data["program"]
    _check_dates(program)
    if not program.verified_at:
        raise ValidationError("Das Programm ist nicht geprüft.")
    _check_member(data["assignment"], data["member"])
    return Voucher.objects.create(
        program=program,
        assignment=data["assignment"],
        member=data["member"],
        fingerprint=_fingerprint(program, data["code"]),
        created_by=actor,
    )


@never_cache
@sensitive_post_parameters()
@sensitive_variables()
@require_http_methods(["GET", "POST"])
def vouchers(request: HttpRequest) -> HttpResponse:
    actor = _treasurer(request)
    action = request.POST.get("action") if request.method == "POST" else None
    if request.method == "POST" and action not in {"program", "activate", "register"}:
        raise PermissionDenied
    program_form = ProgramForm(request.POST if action == "program" else None)
    register_form = RegisterForm(request.POST if action == "register" else None)
    if program_form.is_valid():
        try:
            with transaction.atomic():
                VoucherProgram.objects.create(created_by=actor, **program_form.cleaned_data)
            return redirect("vouchers")
        except IntegrityError as error:
            if getattr(error.__cause__, "sqlstate", None) != "23505":
                raise
            program_form.add_error("name", "Dieses Programm des Ausstellers besteht bereits.")
    activation_error = ""
    if action == "activate":
        today = timezone.localdate()
        try:
            key = forms.IntegerField(min_value=1, max_value=2**63 - 1).clean(
                request.POST.get("program")
            )
            forms.BooleanField().clean(request.POST.get("verified"))
            if not VoucherProgram.objects.filter(
                pk=key, verified_at=None, expires_on__gte=today, deadline__gte=today
            ).update(verified_at=timezone.now(), verified_by=actor):
                raise ValidationError("Dieses Programm kann nicht aktiviert werden.")
            return redirect("vouchers")
        except ValidationError as error:
            activation_error = " ".join(error.messages)
    if register_form.is_valid():
        try:
            voucher = _register(register_form, actor)
            return redirect("voucher_detail", pk=voucher.pk)
        except ValidationError as error:
            register_form.add_error(None, error)
        except IntegrityError as error:
            if getattr(error.__cause__, "sqlstate", None) != "23505":
                raise
            register_form.add_error("code", "Dieser Gutschein ist im Programm bereits erfasst.")
    return render(
        request,
        "fees/vouchers.html",
        {
            "program_form": program_form,
            "activation_error": activation_error,
            "register_form": register_form,
            "programs": VoucherProgram.objects.order_by("deadline", "pk"),
            "vouchers": Voucher.objects.select_related("program", "assignment", "member").order_by(
                "program__deadline", "pk"
            ),
            "today": timezone.localdate(),
        },
    )


@sensitive_variables()
def _record(request: HttpRequest, voucher: Voucher, actor: User) -> None:
    data = request.POST
    action = data.get("action")
    if action == "confirm" and not voucher.confirmed_at:
        forms.BooleanField().clean(data.get("verified"))
        _check_dates(voucher.program)
        _check_member(voucher.assignment, voucher.member)
        if not voucher.program.verified_at:
            raise ValidationError("Das Programm ist nicht geprüft.")
        voucher.confirmed_at = timezone.now()
        voucher.confirmed_by = actor
    elif action in {"submit", "reimburse", "reject"} and voucher.confirmed_at:
        day = forms.DateField().clean(data.get("date"))
        if not timezone.localdate(voucher.confirmed_at) <= day <= timezone.localdate():
            raise ValidationError("Das Datum muss zwischen Bestätigung und heute liegen.")
        if action == "submit" and not voucher.submitted_on:
            if day > voucher.program.deadline:
                raise ValidationError("Die Einreichungsfrist ist überschritten.")
            reference = forms.CharField(max_length=100).clean(data.get("reference"))
            fingerprint = _fingerprint(voucher.program, reference)
            if fingerprint == voucher.fingerprint:
                raise ValidationError("Bitte die Einreichungsreferenz statt des Codes angeben.")
            voucher.submission_reference = fingerprint
            voucher.submitted_on = day
            voucher.submitted_by = actor
        elif (
            action in {"reject", "reimburse"}
            and voucher.submitted_on
            and day >= voucher.submitted_on
            and not (voucher.reimbursed_on or voucher.rejected_on)
        ):
            if action == "reject":
                voucher.rejected_on = day
            else:
                voucher.reimbursed_on = day
            voucher.resolved_by = actor
        else:
            raise ValidationError("Der Status oder das Datum passt nicht zur Einreichung.")
    else:
        raise ValidationError("Diese Änderung ist für den aktuellen Status nicht möglich.")
    voucher.save()


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
@transaction.atomic
def voucher_detail(request: HttpRequest, pk: int) -> HttpResponse:
    actor = _treasurer(request)
    rows = Voucher.objects.select_related("program", "assignment", "member")
    if request.method == "POST":
        rows = rows.select_for_update(of=("self",))
    voucher = get_object_or_404(rows, pk=pk)
    error = ""
    if request.method == "POST":
        try:
            _record(request, voucher, actor)
            return redirect("voucher_detail", pk=pk)
        except ValidationError as exc:
            error = " ".join(exc.messages)
    return render(
        request,
        "fees/voucher_detail.html",
        {
            "voucher": voucher,
            "today": timezone.localdate(),
            "error": error,
        },
    )
