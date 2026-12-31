from typing import TYPE_CHECKING

from django import forms
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext_lazy as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from config.access import roles_for
from config.club.history import change
from config.club.member_list import query_suffix
from config.club.models import Member, MemberNote, Membership, NoteField, Person
from config.club.numbers import allocate_member

if TYPE_CHECKING:
    NoteFieldModelForm = forms.ModelForm[NoteField]
else:
    NoteFieldModelForm = forms.ModelForm


class FieldForm(NoteFieldModelForm):
    class Meta:
        model = NoteField
        fields = ("label", "restricted")
        labels = {"label": _("Bezeichnung"), "restricted": _("Nur mit zusätzlichem Kassenrecht")}


class MemberForm(forms.Form):
    first_name = forms.CharField(label=_("Vorname"), max_length=100)
    last_name = forms.CharField(label=_("Nachname"), max_length=100)
    title = forms.CharField(label=_("Titel"), max_length=100, required=False)
    name_suffix = forms.CharField(label=_("Namenszusatz"), max_length=100, required=False)
    gender = forms.ChoiceField(
        label=_("Geschlecht"),
        choices=[("", _("Keine Angabe")), *Person.Gender.choices],
        required=False,
    )
    birth_date = forms.DateField(
        label=_("Geburtsdatum"),
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        required=False,
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
def fields(request: HttpRequest) -> HttpResponse:
    if "administrator" not in roles_for(request.user):
        return render(request, "403.html", status=403)
    suffix = query_suffix(request)
    form = FieldForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        form.save()
        return redirect(reverse("member-fields") + suffix)
    return render(
        request,
        "members/fields.html",
        {"form": form, "definitions": NoteField.objects.order_by("label"), "suffix": suffix},
    )


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def history(request: HttpRequest, pk: int) -> HttpResponse:
    if "membership" not in roles_for(request.user):
        return render(request, "403.html", status=403)
    member = get_object_or_404(Member.objects.select_for_update(), pk=pk)
    return change(request, member, query_suffix(request))


@never_cache
@login_required
@require_http_methods(["GET", "POST"])
@transaction.atomic
def edit(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    roles = roles_for(request.user)
    if "membership" not in roles:
        return render(request, "403.html", status=403)
    member = None
    form = MemberForm(request.POST if request.method == "POST" else None)
    if pk is None:
        form.fields["start"] = forms.DateField(
            label=_("Eintritt"), widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
        )
    else:
        member = get_object_or_404(Member.objects.select_for_update(), pk=pk)
        person = member.person
        form.initial.update(
            first_name=person.first_name,
            last_name=person.last_name,
            title=person.title,
            name_suffix=person.name_suffix,
            gender=person.gender,
            birth_date=person.birth_date,
        )
        form.fields["revision"] = forms.IntegerField(
            widget=forms.HiddenInput, initial=member.revision
        )

    definitions = NoteField.objects.order_by("pk")
    if "treasurer" not in roles:
        definitions = definitions.filter(restricted=False)
    keys = {f"note_{field.pk}": field for field in definitions}
    if any(key.startswith("note_") and key not in keys for key in request.POST):
        return render(request, "403.html", status=403)
    existing = MemberNote.objects.filter(member=member, field__in=definitions)
    values = dict(existing.values_list("field_id", "text"))
    for key, field in keys.items():
        form.fields[key] = forms.CharField(
            label=field.label,
            required=False,
            strip=False,
            widget=forms.Textarea(attrs={"rows": 3}),
            initial=values.get(field.pk, ""),
        )

    suffix = query_suffix(request)
    status = 200
    if form.is_valid():
        if member and form.cleaned_data["revision"] != member.revision:
            form.add_error(None, _("Die Daten wurden geändert. Lade die Seite neu."))
            status = 409
        else:
            saved = save_member(form, member, keys)
            return redirect(reverse("member-detail", args=[saved.pk]) + suffix)
    return render(
        request,
        "members/form.html",
        {"form": form, "member": member, "suffix": suffix},
        status=status,
    )


def save_member(form: MemberForm, member: Member | None, keys: dict[str, NoteField]) -> Member:
    data = form.cleaned_data
    person = member.person if member else Person()
    person.first_name = data["first_name"]
    person.last_name = data["last_name"]
    person.title = data["title"]
    person.name_suffix = data["name_suffix"]
    person.gender = data["gender"]
    person.birth_date = data["birth_date"]
    person.save()
    if member is None:
        member = allocate_member(person)
        Membership.objects.create(member=member, start=data["start"])
    else:
        member.revision += 1
        member.save(update_fields=["revision"])
    for key, field in keys.items():
        if key not in form.data:
            continue
        if data[key]:
            MemberNote.objects.update_or_create(
                member=member, field=field, defaults={"text": data[key]}
            )
        else:
            MemberNote.objects.filter(member=member, field=field).delete()
    return member
