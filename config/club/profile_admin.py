import json
from hashlib import sha256

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.http import Http404, HttpRequest, HttpResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.datastructures import MultiValueDict
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from django.views.decorators.http import require_http_methods

from config.club.logos import require_profile_administrator, uploaded_logo_png
from config.club.models import ClubProfile
from config.club.registration_policy import normalize_registration_domain


class ProfileAdminForm(forms.Form):
    name = forms.CharField(label=gettext_lazy("Vereinsname"), max_length=200)
    short_name = forms.CharField(label=gettext_lazy("Kurzname"), max_length=100)
    registration_domain = forms.CharField(
        label=gettext_lazy("E-Mail-Domain für die Registrierung"),
        help_text=gettext_lazy(
            "Gib nur die Domain ein, zum Beispiel verein.example. "
            "Lass das Feld leer, um die Selbstregistrierung zu deaktivieren."
        ),
        required=False,
    )
    logo = forms.FileField(
        label=gettext_lazy("Vereinslogo"),
        help_text=gettext_lazy("PNG oder JPEG, höchstens 1 MiB und 1024 Pixel pro Seite."),
        widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg"}),
        required=False,
    )
    remove_logo = forms.BooleanField(label=gettext_lazy("Logo entfernen"), required=False)
    version = forms.CharField(widget=forms.HiddenInput, required=False)

    def __init__(
        self,
        profile: ClubProfile,
        data: QueryDict | None = None,
        files: MultiValueDict[str, UploadedFile] | None = None,
    ) -> None:
        self.profile = profile
        state = json.dumps(
            [
                profile.name,
                profile.short_name,
                sha256(profile.logo_png).hexdigest(),
                profile.registration_domain,
                profile.registration_revision,
            ]
        )
        self.current_version = sha256(state.encode()).hexdigest()
        super().__init__(
            data=data,
            files=files,
            initial={
                "name": profile.name,
                "short_name": profile.short_name,
                "version": self.current_version,
            },
        )
        if settings.ENVIRONMENT in {"local", "ci", "dev"}:
            self.initial["registration_domain"] = profile.registration_domain
        else:
            del self.fields["registration_domain"]

    def clean_version(self) -> str:
        version: str = self.cleaned_data["version"]
        if version != self.current_version:
            raise ValidationError(
                _("Das Formular ist nicht mehr aktuell. Es wurden keine Änderungen gespeichert."),
                code="stale",
            )
        return version

    def clean_registration_domain(self) -> str:
        if "registration_domain" not in self.data:
            return self.profile.registration_domain
        if isinstance(self.data, QueryDict) and len(self.data.getlist("registration_domain")) > 1:
            raise ValidationError(
                _("Gib die Registrierungsdomain nur einmal an."), code="duplicate"
            )
        domain: str = self.cleaned_data["registration_domain"]
        return normalize_registration_domain(domain) if domain else ""

    def clean(self) -> dict[str, object]:
        cleaned = super().clean()
        if cleaned is None:
            cleaned = self.cleaned_data
        if self.errors:
            return cleaned
        upload = cleaned["logo"]
        if upload is not None:
            if cleaned["remove_logo"]:
                self.add_error("logo", _("Lade ein neues Logo hoch oder entferne das alte Logo."))
            else:
                try:
                    cleaned["logo"] = uploaded_logo_png(upload)
                except ValidationError as exc:
                    self.add_error("logo", exc)
        return cleaned

    def save(self) -> None:
        self.profile.name = self.cleaned_data["name"]
        self.profile.short_name = self.cleaned_data["short_name"]
        fields = ["name", "short_name"]
        domain = self.cleaned_data.get("registration_domain", self.profile.registration_domain)
        if domain != self.profile.registration_domain:
            self.profile.registration_domain = domain
            self.profile.registration_revision += 1
            fields.extend(["registration_domain", "registration_revision"])
        logo = self.cleaned_data["logo"]
        if logo is not None or self.cleaned_data["remove_logo"]:
            self.profile.logo_png = logo if logo is not None else b""
            fields.append("logo_png")
        self.profile.save(update_fields=fields)


@never_cache
@csrf_protect
@ensure_csrf_cookie
@require_http_methods(["GET", "HEAD", "POST"])
def edit(request: HttpRequest) -> HttpResponse:
    actor = request.user
    require_profile_administrator(actor)
    profiles = ClubProfile.objects.filter(pk=1, fresh_marker=False)
    stale = saved = False
    if request.method == "POST":
        with transaction.atomic():
            profile = profiles.select_for_update().first()
            require_profile_administrator(actor, lock=True)
            if profile is None:
                raise Http404
            form = ProfileAdminForm(profile, request.POST, request.FILES)
            if form.is_valid():
                form.save()
                return redirect(reverse("profile_admin", query={"saved": "1"}))
            stale = form.has_error("version", code="stale")
    else:
        form = ProfileAdminForm(get_object_or_404(profiles))
        saved = request.GET.get("saved") == "1"
    return render(
        request,
        "profile_admin.html",
        {"form": form, "stale": stale, "saved": saved},
        status=409 if stale else 200,
    )
