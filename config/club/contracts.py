from django import forms
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from config.access import roles_for
from config.club import contract_history as history
from config.club.contract_forms import (
    AssignForm,
    CreateForm,
    LeaveForm,
    MandateForm,
    PayerForm,
    PolicyForm,
    RevokeForm,
)
from config.club.contract_history import current_mandate as current_mandate
from config.club.models import (
    Contract,
    ContractMember,
    ContractPolicy,
    Mandate,
    PayerAssignment,
)


def _action(request: HttpRequest, allowed: dict[str, bool]) -> str:
    if not any(allowed.values()):
        raise PermissionDenied
    if request.method == "GET":
        return ""
    action = request.POST.get("action", "")
    if not allowed.get(action):
        raise PermissionDenied
    return action


@never_cache
@require_http_methods(["GET", "POST"])
def contract_list(request: HttpRequest) -> HttpResponse:
    roles = roles_for(request.user)
    manage = "membership" in roles
    configure = "administrator" in roles
    pay = "treasurer" in roles
    if not (manage or pay or configure):
        raise PermissionDenied
    action = ""
    if request.method == "POST":
        action = _action(request, {"create": manage, "policy": configure})
    enabled = ContractPolicy.objects.filter(pk=1, enabled=True).exists()
    policy = PolicyForm(request.POST if action == "policy" else None, initial={"enabled": enabled})
    create = CreateForm(request.POST if action == "create" else None, enabled=enabled)
    form = policy if action == "policy" else create
    if action and form.is_valid():
        try:
            if action == "policy":
                history.change_policy(policy.cleaned_data["enabled"])
                return redirect("contracts")
            contract = history.create_contract(**create.cleaned_data)
            return redirect("contract_detail", pk=contract.pk)
        except ValidationError as error:
            form.add_error(None, error)
    return render(
        request,
        "contracts/list.html",
        {
            "can_manage": manage,
            "can_pay": pay,
            "can_configure": configure,
            "enabled": enabled,
            "policy_form": policy,
            "create_form": create,
            "contracts": Contract.objects.select_related("department").order_by("-pk")
            if manage or pay
            else Contract.objects.none(),
        },
    )


@transaction.atomic
def _write(contract: Contract, form: forms.Form) -> None:
    if isinstance(form, PayerForm):
        history.payer(contract, form.save_person(), form.cleaned_data["start"])
    elif isinstance(form, AssignForm):
        history.assign(contract, **form.cleaned_data)
    elif isinstance(form, LeaveForm):
        history.leave(contract, **form.cleaned_data)
    elif isinstance(form, MandateForm):
        history.mandate(contract, **form.cleaned_data)
    elif isinstance(form, RevokeForm):
        history.revoke(contract, **form.cleaned_data)
    else:
        raise PermissionDenied


@never_cache
@sensitive_post_parameters()
@require_http_methods(["GET", "POST"])
def contract_detail(request: HttpRequest, pk: int) -> HttpResponse:
    roles = roles_for(request.user)
    manage = "membership" in roles
    pay = "treasurer" in roles
    action = _action(
        request, {"assign": manage, "leave": manage, "payer": pay, "mandate": pay, "revoke": pay}
    )
    contract = get_object_or_404(Contract.objects.select_related("department"), pk=pk)
    context: dict[str, object] = {
        "contract": contract,
        "can_manage": manage,
        "can_pay": pay,
        "assignments": ContractMember.objects.filter(contract=contract)
        .select_related("member__person")
        .order_by("-start", "pk"),
    }
    editors: dict[str, forms.Form] = {}
    if manage:
        editors["assign"] = AssignForm(
            request.POST if action == "assign" else None, auto_id="assign_%s"
        )
        editors["leave"] = LeaveForm(
            request.POST if action == "leave" else None, contract=contract, auto_id="leave_%s"
        )
    if pay:
        context["payers"] = (
            PayerAssignment.objects.filter(contract=contract)
            .select_related("person")
            .order_by("-start")
        )
        context["mandates"] = (
            Mandate.objects.filter(payer__contract=contract)
            .select_related("payer__person")
            .order_by("-start")
        )
        editors["payer"] = PayerForm(
            request.POST if action == "payer" else None, auto_id="payer_%s"
        )
        editors["mandate"] = MandateForm(
            request.POST if action == "mandate" else None, contract=contract, auto_id="mandate_%s"
        )
        editors["revoke"] = RevokeForm(
            request.POST if action == "revoke" else None, contract=contract, auto_id="revoke_%s"
        )
    if action and editors[action].is_valid():
        try:
            _write(contract, editors[action])
            return redirect("contract_detail", pk=pk)
        except ValidationError as error:
            editors[action].add_error(None, error)
        except IntegrityError:
            editors[action].add_error(None, "Konflikt mit vorhandenen Daten. Bitte prüfen.")
    context.update({f"{name}_form": form for name, form in editors.items()})
    return render(request, "contracts/detail.html", context)
