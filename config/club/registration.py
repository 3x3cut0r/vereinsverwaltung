import secrets
from datetime import timedelta
from hashlib import sha256

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.utils.timezone import now
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from config.club.identity import AccountEmailField, PasswordFormBase, in_use
from config.club.models import ClubProfile, InstallationState, installation_state

PENDING = "pending_registration"


class RegistrationForm(forms.Form):
    email = AccountEmailField(label=gettext_lazy("Vereinsadresse"), max_length=150)

    def clean_email(self) -> str:
        email: str = self.cleaned_data["email"]
        if email.partition("@")[2] != "tsv-aschach.de":
            raise forms.ValidationError(_("Bitte verwende eine Adresse mit @tsv-aschach.de."))
        return email


class ConfirmationForm(PasswordFormBase):
    code = forms.CharField(
        label=gettext_lazy("Bestätigungscode"), max_length=64, widget=forms.PasswordInput
    )
    field_order = ["code", "new_password1", "new_password2"]


def _require_signup_open() -> None:
    if settings.ENVIRONMENT == "prod" or installation_state() == InstallationState.FRESH:
        raise Http404


def _create_account(form: ConfirmationForm, email: str) -> bool:
    try:
        with transaction.atomic():
            # Share setup's profile-first lock order before checking installation state.
            ClubProfile.objects.select_for_update().filter(pk=1).first()
            _require_signup_open()
            if in_use(email):
                return False
            form.save()
    except IntegrityError:
        if not in_use(email):
            raise
        return False
    return True


@login_not_required
@never_cache
@require_http_methods(["GET", "POST"])
def register(request: HttpRequest) -> HttpResponse:
    _require_signup_open()
    form = RegistrationForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        request.session.pop(PENDING, None)
        email = form.cleaned_data["email"]
        code = secrets.token_hex(16)
        if not in_use(email):
            try:
                sent = send_mail(
                    _("Registrierung beim TSV Aschach"),
                    _("Dein Bestätigungscode ist 15 Minuten gültig:") + "\n" + code,
                    None,
                    [email],
                )
            except OSError:
                sent = 0
            if not sent:
                form.add_error(None, _("Versand fehlgeschlagen. Bitte versuche es später erneut."))
                return render(request, "register.html", {"form": form})
        request.session[PENDING] = {
            "email": email,
            "digest": sha256(code.encode()).hexdigest(),
            "expires": (now() + timedelta(minutes=15)).timestamp(),
            "attempts": 5,
        }
        return redirect("confirm")
    return render(request, "register.html", {"form": form})


@login_not_required
@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def confirm(request: HttpRequest) -> HttpResponse:
    _require_signup_open()
    pending = request.session.get(PENDING)
    if not pending or pending["expires"] <= now().timestamp():
        request.session.pop(PENDING, None)
        return redirect("register")
    email = pending["email"]
    user = User(username=email, email=email)
    form = ConfirmationForm(user, request.POST if request.method == "POST" else None)
    if form.is_valid():
        digest = sha256(form.cleaned_data["code"].encode()).hexdigest()
        if secrets.compare_digest(pending["digest"], digest) and _create_account(form, email):
            del request.session[PENDING]
            return redirect("login")
        pending["attempts"] -= 1
        if pending["attempts"]:
            request.session[PENDING] = pending
        else:
            del request.session[PENDING]
        form.add_error("code", _("Code ungültig. Bitte starte die Registrierung erneut."))
    return render(request, "register.html", {"form": form, "confirming": True})
