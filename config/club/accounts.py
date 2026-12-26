import json
from hashlib import sha256

from django import forms
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import AnonymousUser, Group, User
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from config.access import ROLES, allows, roles_for
from config.club.identity import AccountEmailField, PasswordFormBase, in_use
from config.club.models import AccountRevision, Department

DUPLICATE_EMAIL = gettext_lazy("Für diese E-Mail-Adresse gibt es bereits ein Konto.")


class AccountCreationForm(PasswordFormBase):
    email = AccountEmailField(label=gettext_lazy("E-Mail-Adresse"), max_length=150)
    field_order = ["email", "new_password1", "new_password2"]

    def clean_email(self) -> str:
        email: str = self.cleaned_data["email"]
        if in_use(email):
            raise forms.ValidationError(DUPLICATE_EMAIL, code="duplicate")
        self.user.username = self.user.email = email
        return email


class AccountEditForm(forms.Form):
    version = forms.CharField(widget=forms.HiddenInput, required=False)
    roles = forms.MultipleChoiceField(
        label=gettext_lazy("Rollen"),
        choices=[(name, gettext_lazy(role.label)) for name, role in ROLES.items()],
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    departments = forms.ModelMultipleChoiceField(
        label=gettext_lazy("Abteilungen"),
        help_text=gettext_lazy("Abteilungen gelten nur für die Rolle Abteilungsleitung."),
        queryset=Department.objects.order_by("name"),
        widget=forms.CheckboxSelectMultiple,
        required=False,
    )
    is_active = forms.BooleanField(
        label=gettext_lazy("Konto aktiv"),
        help_text=gettext_lazy(
            "Das Deaktivieren beendet alle Sitzungen und macht das bisherige Passwort ungültig. "
            "Vor der nächsten Anmeldung muss die Vereinsadministration ein neues Passwort setzen."
        ),
        required=False,
    )

    def __init__(self, account: User, actor: User, data: QueryDict | None = None) -> None:
        self.account = account
        self.editing_self = account.pk == actor.pk
        revision = AccountRevision.objects.filter(account=account).first()
        self.revision = revision.revision if revision is not None else 0
        self.assigned_departments: set[int] = set(
            Department.objects.filter(heads=account).values_list("pk", flat=True)
        )
        roles = sorted(account.groups.filter(name__in=ROLES).values_list("name", flat=True))
        departments = sorted(self.assigned_departments)
        state = json.dumps([account.pk, self.revision, roles, departments, account.is_active])
        self.current_version = sha256(state.encode()).hexdigest()
        super().__init__(
            data=data,
            initial={
                "version": self.current_version,
                "roles": roles,
                "departments": departments,
                "is_active": account.is_active,
            },
        )

    def clean_version(self) -> str:
        version: str = self.cleaned_data["version"]
        if version != self.current_version:
            raise forms.ValidationError(
                _("Das Formular ist nicht mehr aktuell. Es wurden keine Änderungen gespeichert."),
                code="stale",
            )
        return version

    def clean(self) -> dict[str, object]:
        cleaned = super().clean() or self.cleaned_data
        roles = cleaned.get("roles")
        departments = cleaned.get("departments")
        if roles is not None and departments is not None and "department" not in roles:
            if any(department.pk not in self.assigned_departments for department in departments):
                self.add_error(
                    "departments", _("Wähle für diese Abteilungen die Abteilungsleitung.")
                )
        if self.editing_self:
            if roles is not None and "administrator" not in roles:
                self.add_error(
                    "roles", _("Du kannst dir die Administrationsrolle nicht entziehen.")
                )
            if not cleaned.get("is_active"):
                self.add_error("is_active", _("Du kannst dein eigenes Konto nicht deaktivieren."))
        return cleaned

    def save(self) -> None:
        roles = self.cleaned_data["roles"]
        groups = [Group.objects.get_or_create(name=role)[0] for role in sorted(roles)]
        revoked = self.account.groups.filter(name__in=ROLES).exclude(name__in=roles)
        self.account.groups.remove(*revoked)
        self.account.groups.add(*groups)
        selected: set[int] = set()
        if "department" in roles:
            selected = {department.pk for department in self.cleaned_data["departments"]}
        changed = self.assigned_departments ^ selected
        for department in Department.objects.filter(pk__in=changed).order_by("pk"):
            if department.pk in selected:
                department.heads.add(self.account)
            else:
                department.heads.remove(self.account)

        is_active: bool = self.cleaned_data["is_active"]
        update_fields = ["is_active"]
        if self.account.is_active and not is_active:
            self.account.set_unusable_password()
            update_fields.append("password")
        self.account.is_active = is_active
        self.account.save(update_fields=update_fields)
        AccountRevision.objects.update_or_create(
            account=self.account, defaults={"revision": self.revision + 1}
        )


def _require_admin(user: AbstractBaseUser | AnonymousUser) -> User:
    if not isinstance(user, User) or not allows(roles_for(user), "manage_accounts"):
        raise PermissionDenied
    return user


def _editable_account(actor: User, pk: int, *, lock: bool = False) -> User:
    if lock:
        locked = {
            user.pk: user
            for user in User.objects.select_for_update()
            .filter(pk__in=[actor.pk, pk])
            .order_by("pk")
        }
        _require_admin(locked.get(actor.pk) or AnonymousUser())
        account = locked.get(pk)
        if account is None:
            raise Http404
    else:
        account = get_object_or_404(User, pk=pk)
    if account.is_staff or account.is_superuser:
        raise PermissionDenied
    return account


@never_cache
@require_safe
def index(request: HttpRequest) -> HttpResponse:
    _require_admin(request.user)
    return render(
        request, "accounts/index.html", {"accounts": User.objects.order_by("username", "pk")}
    )


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def create(request: HttpRequest) -> HttpResponse:
    actor = _require_admin(request.user)
    form = AccountCreationForm(User(), request.POST if request.method == "POST" else None)
    if form.is_valid():
        email = form.cleaned_data["email"]
        try:
            with transaction.atomic():
                locked_actor = User.objects.select_for_update().filter(pk=actor.pk).first()
                _require_admin(locked_actor or AnonymousUser())
                form.save()
        except IntegrityError:
            if not in_use(email):
                raise
            form.add_error("email", forms.ValidationError(DUPLICATE_EMAIL, code="duplicate"))
        else:
            return redirect("account_edit", pk=form.user.pk)
    return render(request, "accounts/create.html", {"form": form})


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def edit(request: HttpRequest, pk: int) -> HttpResponse:
    actor = _require_admin(request.user)
    stale = False
    if request.method == "POST":
        with transaction.atomic():
            account = _editable_account(actor, pk, lock=True)
            form = AccountEditForm(account, actor, request.POST)
            if form.is_valid():
                form.save()
                return redirect("account_edit", pk=pk)
            stale = form.has_error("version", code="stale")
    else:
        account = _editable_account(actor, pk)
        form = AccountEditForm(account, actor)
    return render(
        request,
        "accounts/edit.html",
        {"account": account, "form": form, "stale": stale},
        status=409 if stale else 200,
    )


@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def password(request: HttpRequest, pk: int) -> HttpResponse:
    actor = _require_admin(request.user)
    if request.method == "POST":
        with transaction.atomic():
            account = _editable_account(actor, pk, lock=True)
            form = SetPasswordForm(account, request.POST)
            changed = form.is_valid()
            if changed:
                form.save(commit=False)
                account.save(update_fields=["password"])
        if changed:
            if actor.pk == pk:
                update_session_auth_hash(request, account)
            return redirect("account_edit", pk=pk)
    else:
        account = _editable_account(actor, pk)
        form = SetPasswordForm(account)
    return render(request, "accounts/password.html", {"account": account, "form": form})
