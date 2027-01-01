"""Forms for fee configuration and read-only previews."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from django import forms
from django.utils.translation import gettext_lazy as _

from .models import AgeTiming, FeeException, TariffVersion

if TYPE_CHECKING:
    from django.utils.functional import _StrPromise


CLASSIFICATION_CHOICES = [
    ("", _("Bitte wählen")),
    *(
        (value, label)
        for value, label in TariffVersion.Classification.choices
        if value != TariffVersion.Classification.UNKNOWN
    ),
]
AGE_TARGET_CLASSES = {
    18: TariffVersion.Classification.ACTIVE,
    65: TariffVersion.Classification.PASSIVE,
}


class _YearField(forms.IntegerField):
    def to_python(self, value: object) -> int | None:
        if value in self.empty_values:
            return None
        if not re.fullmatch(r"[1-9][0-9]{3}", str(value).strip()):
            raise forms.ValidationError(
                _("Gib ein vierstelliges Beitragsjahr ein."), code="invalid"
            )
        return super().to_python(value)


def _date_field(label: str | _StrPromise, *, required: bool = True) -> forms.DateField:
    return forms.DateField(
        label=label,
        required=required,
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
    )


def _money_field(label: str | _StrPromise, *, required: bool = True) -> forms.DecimalField:
    return forms.DecimalField(
        label=label, required=required, min_value=Decimal("0"), max_digits=10, decimal_places=2
    )


class TariffForm(forms.Form):
    name = forms.CharField(label=_("Tarifname"), max_length=100)
    classification = forms.ChoiceField(label=_("Tarifklasse"), choices=CLASSIFICATION_CHOICES)
    year = _YearField(label=_("Beitragsjahr"))
    annual_date = _date_field(_("Jahresstichtag"))
    late_date = _date_field(_("Stichtag für späten Eintritt"))
    full_amount = _money_field(_("Voller Beitrag"))
    late_amount = _money_field(_("Beitrag bei spätem Eintritt"))
    source = forms.CharField(label=_("Quelle"), max_length=200)

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        year: int | None = data.get("year")
        annual_date: date | None = data.get("annual_date")
        late_date: date | None = data.get("late_date")

        if year is not None:
            for field, value in (("annual_date", annual_date), ("late_date", late_date)):
                if value is not None and value.year != year:
                    self.add_error(field, _("Der Stichtag muss im Beitragsjahr liegen."))
        if annual_date is not None and late_date is not None and late_date <= annual_date:
            if "late_date" in data:
                self.add_error(
                    "late_date", _("Dieser Stichtag muss nach dem Jahresstichtag liegen.")
                )
        return data


class ClassifyForm(forms.Form):
    tariff_id = forms.IntegerField(min_value=1, max_value=2**63 - 1, widget=forms.HiddenInput)
    classification = forms.ChoiceField(label=_("Tarifklasse"), choices=CLASSIFICATION_CHOICES)


class AgeTimingForm(forms.Form):
    timing = forms.ChoiceField(
        label=_("Wann wird die Altersgrenze wirksam?"),
        choices=AgeTiming.Timing.choices,
        widget=forms.RadioSelect,
        error_messages={
            "required": _("Wähle einen Zeitpunkt aus."),
            "invalid_choice": _("Wähle einen der angezeigten Zeitpunkte aus."),
        },
    )

    child_switch = forms.ChoiceField(
        label=_("Vereinsweiter Kinderwechsel ab 18"),
        choices=(("off", _("Aus")), ("on", _("Ein"))),
        required=False,
        widget=forms.RadioSelect,
        error_messages={"invalid_choice": _("Wähle Ein oder Aus.")},
    )


class AgeTargetForm(forms.Form):
    year = _YearField(label=_("Beitragsjahr"))
    age = forms.TypedChoiceField(
        label=_("Alter"), choices=[(age, str(age)) for age in AGE_TARGET_CLASSES], coerce=int
    )
    tariff = forms.IntegerField(label=_("Zieltarif"), min_value=1, max_value=2**63 - 1)

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        if self.errors:
            return data
        tariff = TariffVersion.objects.filter(
            pk=data["tariff"], year=data["year"], classification=AGE_TARGET_CLASSES[data["age"]]
        ).first()
        if tariff is None:
            self.add_error(
                "tariff", _("Wähle einen Tarif, der zum Beitragsjahr und zum Alter passt.")
            )
        else:
            data["tariff"] = tariff
        return data


class AssignForm(forms.Form):
    tariff = forms.ModelChoiceField(
        queryset=TariffVersion.objects.order_by("-year", "name", "pk"), label=_("Tarif")
    )


class ExceptionForm(forms.Form):
    start = _date_field(_("Gültig ab"))
    end = _date_field(_("Letzter Gültigkeitstag"))
    kind = forms.ChoiceField(label=_("Art der Ausnahme"), choices=FeeException.Kind.choices)
    amount = _money_field(_("Ermäßigter Beitrag"), required=False)
    reason = forms.CharField(label=_("Begründung"), max_length=200)

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        start: date | None = data.get("start")
        end: date | None = data.get("end")
        if start is not None and end is not None and end < start:
            self.add_error("end", _("Das Ende darf nicht vor dem Beginn liegen."))

        kind: str | None = data.get("kind")
        if kind is not None and "amount" in data:
            amount: Decimal | None = data["amount"]
            if kind == FeeException.Kind.REDUCTION and amount is None:
                self.add_error("amount", _("Gib den ermäßigten Beitrag an."))
            elif kind != FeeException.Kind.REDUCTION and amount is not None:
                self.add_error("amount", _("Ein Betrag ist nur bei einer Ermäßigung zulässig."))
        return data


class CalculateForm(forms.Form):
    year = _YearField(label=_("Beitragsjahr"))
    entry = _date_field(_("Eintrittsdatum (leer für bestehenden Vertrag)"), required=False)
    covered_until = _date_field(_("Beitrag gedeckt bis einschließlich"), required=False)
    coverage_confirmed = forms.BooleanField(label=_("Beitragsdeckung geprüft"), required=False)
    transitions_confirmed = forms.BooleanField(label=_("Vertragswechsel geprüft"), required=False)
