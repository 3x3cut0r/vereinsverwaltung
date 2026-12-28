import secrets
from datetime import timedelta
from hashlib import sha256

from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.utils.timezone import now
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from config.club.identity import AccountEmailField, PasswordFormBase, in_use
from config.club.models import ClubProfile
from config.club.registration_policy import active_registration_domain, signup_environment_allowed
from config.views import club_branding

PENDING = "pending_registration"
_TEST_MAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


class RegistrationForm(forms.Form):
    email = AccountEmailField(label=gettext_lazy("Vereinsadresse"), max_length=150)

    def __init__(self, domain: str, data: QueryDict | None = None) -> None:
        self.domain = domain
        super().__init__(data)

    def clean_email(self) -> str:
        email: str = self.cleaned_data["email"]
        if email.partition("@")[2] != self.domain:
            raise forms.ValidationError(
                _("Bitte verwende eine Adresse mit @%(domain)s."), params={"domain": self.domain}
            )
        return email


class ConfirmationForm(PasswordFormBase):
    code = forms.CharField(
        label=gettext_lazy("Bestätigungscode"), max_length=64, widget=forms.PasswordInput
    )
    field_order = ["code", "new_password1", "new_password2"]


def _signup_policy(*, lock: bool = False) -> tuple[ClubProfile, str]:
    if not signup_environment_allowed():
        raise Http404
    profiles = ClubProfile.objects.filter(pk=1, fresh_marker=False)
    if lock:
        profiles = profiles.select_for_update().defer("logo_png")
    profile = profiles.first()
    domain = active_registration_domain(profile)
    if profile is None or not domain:
        raise Http404
    return profile, domain


def _create_account(form: ConfirmationForm, email: str, domain: str, revision: int) -> bool | None:
    try:
        with transaction.atomic():
            # Serialize account creation with profile policy changes.
            profile, current_domain = _signup_policy(lock=True)
            if current_domain != domain or profile.registration_revision != revision:
                return None
            if in_use(email):
                return False
            form.save()
    except IntegrityError:
        if not in_use(email):
            raise
        return False
    return True


def _send_code(profile: ClubProfile, email: str, code: str) -> bool:
    if settings.EMAIL_BACKEND != _TEST_MAIL_BACKEND:
        return False
    subject_name = " ".join(profile.name.splitlines())
    subject = _("Registrierung bei %(club)s") % {"club": subject_name}
    body = _("Dein Bestätigungscode für %(club)s ist 15 Minuten gültig:") % {"club": profile.name}
    try:
        return bool(send_mail(subject, f"{body}\n{code}", None, [email]))
    except OSError:
        return False


@login_not_required
@never_cache
@require_http_methods(["GET", "POST"])
def register(request: HttpRequest) -> HttpResponse:
    profile, domain = _signup_policy()
    form = RegistrationForm(domain, request.POST if request.method == "POST" else None)
    if form.is_valid():
        request.session.pop(PENDING, None)
        with transaction.atomic():
            locked_profile, current_domain = _signup_policy(lock=True)
            if (
                current_domain != domain
                or locked_profile.registration_revision != profile.registration_revision
            ):
                return redirect("register")
            email = form.cleaned_data["email"]
            code = secrets.token_hex(16)
            if in_use(email) or _send_code(locked_profile, email, code):
                request.session[PENDING] = {
                    "email": email,
                    "registration_domain": current_domain,
                    "registration_revision": locked_profile.registration_revision,
                    "digest": sha256(code.encode()).hexdigest(),
                    "expires": (now() + timedelta(minutes=15)).timestamp(),
                    "attempts": 5,
                }
                return redirect("confirm")
        form.add_error(None, _("Versand fehlgeschlagen. Bitte versuche es später erneut."))
    return render(
        request,
        "register.html",
        {"form": form, "registration_domain": domain, "club_branding": club_branding(profile)},
    )


@login_not_required
@sensitive_post_parameters()
@never_cache
@require_http_methods(["GET", "POST"])
def confirm(request: HttpRequest) -> HttpResponse:
    profile, domain = _signup_policy()
    revision = profile.registration_revision
    pending = request.session.get(PENDING)
    if (
        not isinstance(pending, dict)
        or pending.get("registration_domain") != domain
        or type(pending.get("registration_revision")) is not int
        or pending["registration_revision"] != revision
        or pending["email"].partition("@")[2] != domain
        or pending["expires"] <= now().timestamp()
    ):
        request.session.pop(PENDING, None)
        return redirect("register")
    email = pending["email"]
    user = User(username=email, email=email)
    form = ConfirmationForm(user, request.POST if request.method == "POST" else None)
    if form.is_valid():
        digest = sha256(form.cleaned_data["code"].encode()).hexdigest()
        if secrets.compare_digest(pending["digest"], digest):
            created = _create_account(form, email, domain, revision)
            if created is not False:
                del request.session[PENDING]
                return redirect("login" if created else "register")
        pending["attempts"] -= 1
        if pending["attempts"]:
            request.session[PENDING] = pending
        else:
            del request.session[PENDING]
        form.add_error("code", _("Code ungültig. Bitte starte die Registrierung erneut."))
    return render(
        request,
        "register.html",
        {"form": form, "confirming": True, "club_branding": club_branding(profile)},
    )
