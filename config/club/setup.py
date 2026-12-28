from datetime import datetime
from uuid import UUID

from django import forms
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.models import Group, User
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.http import HttpRequest, HttpResponse, QueryDict
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.debug import sensitive_post_parameters, sensitive_variables
from django.views.decorators.http import require_http_methods

from config.club.identity import AccountEmailField, in_use
from config.club.models import ClubProfile, InstallationState, SetupDraft, installation_state
from sandbox.demo_operations import DemoError, admin_email, demo_allowed, import_demo, package_for

SESSION_KEY = "setup_id"
ADMIN_ROLE = "administrator"
FRESH_DRAFT_LIMIT = 32
DEMO_VERSION = "1"


class ReviewForm(forms.Form):
    name = forms.CharField(label=gettext_lazy("Vereinsname"), max_length=200)
    short_name = forms.CharField(label=gettext_lazy("Kurzname"), max_length=100)
    email = AccountEmailField(label=gettext_lazy("E-Mail-Adresse"), max_length=150)

    def __init__(self, *, fresh: bool, data: QueryDict | None = None) -> None:
        super().__init__(data)
        if not fresh:
            del self.fields["email"]

    def clean_email(self) -> str:
        email: str = self.cleaned_data["email"]
        if in_use(email):
            raise ValidationError(_("Für diese E-Mail-Adresse gibt es bereits ein Konto."))
        return email


class ConfirmForm(forms.Form):
    confirm = forms.BooleanField(label=gettext_lazy("Einrichtung bestätigen"))


class FreshConfirmForm(ConfirmForm):
    password1 = forms.CharField(
        label=gettext_lazy("Passwort"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    password2 = forms.CharField(
        label=gettext_lazy("Passwort wiederholen"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )

    def __init__(self, account: User | None, data: QueryDict | None = None) -> None:
        super().__init__(data)
        self.account = account

    @sensitive_variables()
    def clean(self) -> dict[str, object]:
        cleaned = super().clean() or self.cleaned_data
        password = cleaned.get("password1")
        repeat = cleaned.get("password2")
        if isinstance(password, str) and isinstance(repeat, str):
            if password != repeat:
                self.add_error("password2", _("Die Passwörter stimmen nicht überein."))
            elif cleaned.get("confirm") and self.account is not None:
                try:
                    validate_password(password, self.account)
                except ValidationError as error:
                    self.add_error("password1", error)
        return cleaned


def _demo_values(version: str) -> dict[str, str]:
    package = package_for(version)
    return {
        "demo_key": package.key,
        "demo_version": package.version,
        "name": package.name,
        "short_name": package.short_name,
        "email": admin_email(package),
    }


def is_demo_draft(draft: SetupDraft) -> bool:
    return bool(draft.demo_version or draft.demo_key)


def verify_demo_draft(draft: SetupDraft) -> None:
    if draft.demo_version != DEMO_VERSION or any(
        getattr(draft, field) != value for field, value in _demo_values(draft.demo_version).items()
    ):
        raise DemoError("Der Entwurf passt nicht zum Demo-Paket.")


def _is_admin(user: object) -> bool:
    return (
        isinstance(user, User) and user.is_active and user.groups.filter(name=ADMIN_ROLE).exists()
    )


def _session_draft(
    request: HttpRequest, actor: User | None, *, lock: bool = False
) -> SetupDraft | None:
    setup_id = request.session.get(SESSION_KEY)
    if not isinstance(setup_id, str):
        return None
    try:
        draft_id = UUID(setup_id)
    except ValueError:
        return None
    drafts = SetupDraft.objects.select_for_update() if lock else SetupDraft.objects.all()
    return drafts.filter(pk=draft_id, actor=actor).first()


def _matches_draft(request: HttpRequest, draft: SetupDraft) -> bool:
    return (
        request.POST.getlist(SESSION_KEY) == [str(draft.pk)] and draft.expires_at > timezone.now()
    )


def _fresh_drafts_full(now: datetime, replacement: SetupDraft | None) -> bool:
    drafts = SetupDraft.objects.filter(actor__isnull=True, expires_at__gt=now)
    if replacement is not None:
        drafts = drafts.exclude(pk=replacement.pk)
    return drafts.count() >= FRESH_DRAFT_LIMIT


def _page(
    request: HttpRequest,
    *,
    fresh: bool,
    draft: SetupDraft | None = None,
    form: forms.Form | None = None,
) -> HttpResponse:
    pending = draft is not None and not draft.approved
    demo = draft is not None and is_demo_draft(draft)
    if form is None:
        if draft is None:
            form = ReviewForm(fresh=fresh)
        elif not pending:
            form = FreshConfirmForm(None) if fresh else ConfirmForm()
    return render(
        request,
        "setup.html",
        {
            "fresh": fresh,
            "draft": draft,
            "form": form,
            "pending": pending,
            "demo": demo,
            "demo_version": DEMO_VERSION,
            "offer_demo": fresh and draft is None and demo_allowed(),
        },
    )


def _conflict() -> HttpResponse:
    return HttpResponse(
        _("Die Einrichtung ist nicht mehr aktuell. Lade die Seite neu."), status=409
    )


def _draft_limit_reached() -> HttpResponse:
    return HttpResponse(
        _("Zu viele offene Einrichtungsentwürfe. Versuch es später erneut."), status=429
    )


@sensitive_variables("form")
def _complete(
    request: HttpRequest, profile: ClubProfile | None, draft: SetupDraft | None, *, fresh: bool
) -> HttpResponse:
    if draft is None or not _matches_draft(request, draft) or not draft.approved:
        return _conflict()

    demo = is_demo_draft(draft)
    if demo:
        if not fresh:
            return _conflict()
        verify_demo_draft(draft)

    account = User(username=draft.email, email=draft.email) if fresh and not demo else None
    form = FreshConfirmForm(account, request.POST) if fresh else ConfirmForm(request.POST)
    if not form.is_valid():
        return _page(request, fresh=fresh, draft=draft, form=form)

    if demo:
        if draft.expires_at <= timezone.now():
            return _conflict()
        try:
            import_demo(
                draft.demo_version, form.cleaned_data["password1"], expires_at=draft.expires_at
            )
        except DemoError as error:
            form.add_error(None, str(error))
            return _page(request, fresh=fresh, draft=draft, form=form)
        request.session.pop(SESSION_KEY, None)
        return redirect("login")

    if account is not None:
        account.set_password(form.cleaned_data["password1"])
        if installation_state() != InstallationState.FRESH or draft.expires_at <= timezone.now():
            return _conflict()
        account.save(force_insert=True)
        account.groups.add(Group.objects.get_or_create(name=ADMIN_ROLE)[0])

    if profile is None:
        ClubProfile(name=draft.name, short_name=draft.short_name).save(force_insert=True)
    else:
        profile.name = draft.name
        profile.short_name = draft.short_name
        profile.fresh_marker = False
        profile.save(update_fields=["name", "short_name", "fresh_marker"])

    SetupDraft.objects.all().delete()
    request.session.pop(SESSION_KEY, None)
    return redirect("login" if fresh else "overview")


def _submit(request: HttpRequest, actor: User | None, *, fresh: bool) -> HttpResponse:
    action = request.POST.get("action")
    if action not in {"review", "edit", "complete"}:
        return HttpResponse(_("Unbekannte Aktion."), status=400)

    demo_review = "demo_version" in request.POST
    if "demo_key" in request.POST or (
        demo_review
        and (
            not fresh
            or action != "review"
            or request.POST.getlist("demo_version") != [DEMO_VERSION]
            or any(field in request.POST for field in ("name", "short_name", "email"))
        )
    ):
        return HttpResponse(_("Ungültige Auswahl für die Demo-Einrichtung."), status=400)

    if fresh and action == "review":
        replacement = _session_draft(request, actor)
        if _fresh_drafts_full(timezone.now(), replacement):
            return _draft_limit_reached()

    try:
        with transaction.atomic():
            profile = ClubProfile.objects.select_for_update().filter(pk=1).first()
            if profile is None:
                if fresh:
                    return _conflict()
                # With no singleton row, serialize upgrades before locking any draft.
                Group.objects.select_for_update(no_key=True).filter(name=ADMIN_ROLE).first()
                profile = ClubProfile.objects.select_for_update().filter(pk=1).first()
            if actor is not None:
                actor = User.objects.select_for_update().filter(pk=actor.pk).first()
                if not _is_admin(actor):
                    return HttpResponse(status=403)
            draft = _session_draft(request, actor, lock=True)
            expected = InstallationState.FRESH if fresh else InstallationState.EXISTING
            if installation_state() != expected:
                return _conflict()

            if action == "complete":
                return _complete(request, profile, draft, fresh=fresh)
            if action == "edit":
                if draft is None or not _matches_draft(request, draft):
                    return _conflict()
                draft.delete()
                request.session.pop(SESSION_KEY, None)
                return _page(request, fresh=fresh)

            now = timezone.now()
            SetupDraft.objects.filter(expires_at__lte=now).delete()
            # Only the check under the profile lock can admit a fresh draft.
            if fresh and _fresh_drafts_full(now, draft):
                return _draft_limit_reached()
            if demo_review:
                values = _demo_values(DEMO_VERSION)
            else:
                form = ReviewForm(fresh=fresh, data=request.POST)
                if not form.is_valid():
                    return _page(request, fresh=fresh, form=form)
                values = {
                    "name": form.cleaned_data["name"],
                    "short_name": form.cleaned_data["short_name"],
                    "email": form.cleaned_data.get("email", ""),
                }
            if draft is not None and draft.expires_at > now:
                draft.delete()
            draft = SetupDraft.objects.create(actor=actor, approved=not fresh, **values)
            if fresh:
                request.session.cycle_key()
            request.session[SESSION_KEY] = str(draft.pk)
            return _page(request, fresh=fresh, draft=draft)
    except DemoError, IntegrityError:
        return _conflict()


@login_not_required
@sensitive_post_parameters()
@never_cache
@csrf_protect
@ensure_csrf_cookie
@require_http_methods(["GET", "HEAD", "POST"])
def setup(request: HttpRequest) -> HttpResponse:
    state = installation_state()
    if state == InstallationState.CONFIGURED:
        return HttpResponse(status=404)
    fresh = state == InstallationState.FRESH
    actor = None
    if not fresh:
        user = request.user
        if not isinstance(user, User) or not _is_admin(user):
            return HttpResponse(status=403)
        actor = user
    if request.method == "POST":
        return _submit(request, actor, fresh=fresh)
    draft = _session_draft(request, actor)
    if draft is not None and draft.expires_at <= timezone.now():
        draft = None
    return _page(request, fresh=fresh, draft=draft)
