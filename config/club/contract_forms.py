"""Forms for contract assignments and mandate evidence."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from types import GenericAlias
from typing import TYPE_CHECKING, Any, TypeVar, cast

from django import forms
from django.db.models import Model, QuerySet
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from .models import Contract, ContractMember, Department, Mandate, Member, PayerAssignment, Person

_ModelT = TypeVar("_ModelT", bound=Model)
if TYPE_CHECKING:
    from django.db.models import CharField
    from django.utils.functional import _StrPromise

    _ModelChoiceField = forms.ModelChoiceField[_ModelT]
else:
    _ModelChoiceField = GenericAlias(forms.ModelChoiceField, _ModelT)


def _date_field(label: str | _StrPromise, *, required: bool = True) -> forms.DateField:
    return forms.DateField(
        label=label,
        required=required,
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )


class _LabelChoiceField[T: Model](_ModelChoiceField[T]):
    def __init__(
        self,
        queryset: QuerySet[T],
        option_label: Callable[[T], str],
        *,
        label: str | _StrPromise,
        required: bool = True,
    ) -> None:
        super().__init__(queryset, label=label, required=required)
        self._option_label = option_label

    def label_from_instance(self, obj: T) -> str:
        return self._option_label(obj)


def _person_label(person: Person) -> str:
    return gettext("%(first)s %(last)s (Person Nr. %(pk)s)") % {
        "first": person.first_name,
        "last": person.last_name,
        "pk": person.pk,
    }


def _member_label(member: Member) -> str:
    return gettext("%(first)s %(last)s (Mitglied Nr. %(number)s)") % {
        "first": member.person.first_name,
        "last": member.person.last_name,
        "number": member.number,
    }


def _assignment_label(assignment: ContractMember) -> str:
    return gettext("%(member)s – Beginn: %(start)s") % {
        "member": _member_label(assignment.member),
        "start": assignment.start.isoformat(),
    }


def _payer_label(payer: PayerAssignment) -> str:
    return gettext("%(person)s – Beginn: %(start)s") % {
        "person": _person_label(payer.person),
        "start": payer.start.isoformat(),
    }


def _mandate_label(mandate: Mandate) -> str:
    return f"{mandate.reference} – {_person_label(mandate.payer.person)}"


def _member_field() -> _LabelChoiceField[Member]:
    return _LabelChoiceField(
        Member.objects.select_related("person").order_by("number"),
        _member_label,
        label=_("Mitglied"),
    )


class PolicyForm(forms.Form):
    enabled = forms.BooleanField(label=_("Abteilungsverträge erlauben"), required=False)


class CreateForm(forms.Form):
    kind = forms.ChoiceField(label=_("Vertragsart"), choices=Contract.Kind.choices)

    def __init__(self, *args: Any, enabled: bool, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["department"] = forms.ModelChoiceField(
            queryset=Department.objects.order_by("name") if enabled else Department.objects.none(),
            label=_("Abteilung"),
            required=False,
        )


class AssignForm(forms.Form):
    member = _member_field()
    role = forms.ChoiceField(label=_("Vertragsrolle"), choices=ContractMember.Role.choices)
    start = _date_field(_("Beginn"))


class LeaveForm(forms.Form):
    end = _date_field(_("Letzter Tag"))
    field_order = ["assignment", "end"]

    def __init__(self, *args: Any, contract: Contract, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["assignment"] = _LabelChoiceField(
            ContractMember.objects.filter(contract=contract)
            .select_related("member__person")
            .order_by("member__number", "-start", "pk"),
            _assignment_label,
            label=_("Mitgliedszuordnung"),
        )
        self.order_fields(self.field_order)


class PayerForm(forms.Form):
    person = _LabelChoiceField(
        Person.objects.order_by("last_name", "first_name", "pk"),
        _person_label,
        label=_("Vorhandene Person"),
        required=False,
    )
    first_name = forms.CharField(
        label=_("Vorname der externen Person"),
        max_length=cast("CharField[str, str]", Person._meta.get_field("first_name")).max_length,
        required=False,
    )
    last_name = forms.CharField(
        label=_("Nachname der externen Person"),
        max_length=cast("CharField[str, str]", Person._meta.get_field("last_name")).max_length,
        required=False,
    )
    start = _date_field(_("Beginn der Zahlerzuordnung"))

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if {"person", "first_name", "last_name"} <= data.keys():
            if data["person"] is not None:
                valid = not (data["first_name"] or data["last_name"])
            else:
                valid = bool(data["first_name"] and data["last_name"])
            if not valid:
                raise forms.ValidationError(
                    _("Wähle eine vorhandene Person oder gib Vor- und Nachnamen ein.")
                )
        return data

    def save_person(self) -> Person:
        if not self.is_valid():
            raise ValueError("Cannot save a person from an invalid payer form.")
        person: Person | None = self.cleaned_data["person"]
        if person is not None:
            return person
        return Person.objects.create(
            first_name=self.cleaned_data["first_name"], last_name=self.cleaned_data["last_name"]
        )


class MandateForm(forms.Form):
    reference = forms.CharField(label=_("Mandatsreferenz"), max_length=100)
    signed = _date_field(_("Unterschriftsdatum"))
    start = _date_field(_("Gültig ab"))
    end = _date_field(_("Letzter Gültigkeitstag"), required=False)
    field_order = ["payer", "reference", "signed", "start", "end"]

    def __init__(self, *args: Any, contract: Contract, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["payer"] = _LabelChoiceField(
            PayerAssignment.objects.filter(contract=contract)
            .select_related("person")
            .order_by("-start", "pk"),
            _payer_label,
            label=_("Zahlerzuordnung"),
        )
        self.order_fields(self.field_order)

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        start: date | None = data.get("start")
        end: date | None = data.get("end")
        if start is not None and end is not None and end < start:
            self.add_error("end", _("Das Ende darf nicht vor dem Beginn liegen."))
        return data


class RevokeForm(forms.Form):
    end = _date_field(_("Letzter Gültigkeitstag"))
    field_order = ["mandate", "end"]

    def __init__(self, *args: Any, contract: Contract, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["mandate"] = _LabelChoiceField(
            Mandate.objects.filter(payer__contract=contract)
            .select_related("payer__person")
            .order_by("-start", "pk"),
            _mandate_label,
            label=_("Mandat"),
        )
        self.order_fields(self.field_order)

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        mandate: Mandate | None = data.get("mandate")
        end: date | None = data.get("end")
        if mandate is not None and end is not None and end < mandate.start:
            self.add_error("end", _("Das Ende darf nicht vor dem Beginn liegen."))
        return data
