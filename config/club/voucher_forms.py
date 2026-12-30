from decimal import Decimal
from types import GenericAlias
from typing import TYPE_CHECKING, Any, TypeVar

from django import forms
from django.db.models import Model
from django.utils import timezone

from .models import ContractMember, FeeAssignment, Member, VoucherProgram

_ModelT = TypeVar("_ModelT", bound=Model)
if TYPE_CHECKING:
    _ModelChoiceField = forms.ModelChoiceField[_ModelT]
else:
    _ModelChoiceField = GenericAlias(forms.ModelChoiceField, _ModelT)


class _MemberChoiceField(_ModelChoiceField[Member]):
    def label_from_instance(self, obj: Member) -> str:
        return f"{obj.number}: {obj.person.first_name} {obj.person.last_name}"


class _AssignmentChoiceField(_ModelChoiceField[FeeAssignment]):
    def label_from_instance(self, obj: FeeAssignment) -> str:
        return f"Vertrag {obj.contract.pk}: {obj.tariff.name} ({obj.year})"


class ProgramForm(forms.Form):
    name = forms.CharField(label="Programm", max_length=100)
    issuer = forms.CharField(label="Aussteller", max_length=150)
    instructions = forms.CharField(label="Offizielle Hinweise", widget=forms.Textarea)
    submission_route = forms.CharField(label="Einreichungsweg", max_length=200)
    eligibility = forms.CharField(label="Teilnahmebedingungen", widget=forms.Textarea)
    value = forms.DecimalField(
        label="Wert in EUR", min_value=Decimal("0.01"), decimal_places=2, max_digits=10
    )
    expires_on = forms.DateField(
        label="Annahme bis", widget=forms.DateInput(attrs={"type": "date"})
    )
    deadline = forms.DateField(
        label="Einreichen bis", widget=forms.DateInput(attrs={"type": "date"})
    )

    def clean(self) -> dict[str, Any]:
        data = super().clean() or {}
        for field in ("expires_on", "deadline"):
            if field in data and data[field] < timezone.localdate():
                self.add_error(field, "Die Frist ist bereits abgelaufen.")
        return data


class RegisterForm(forms.Form):
    program = forms.ModelChoiceField(
        label="Geprüftes Programm", queryset=VoucherProgram.objects.none()
    )
    assignment = _AssignmentChoiceField(
        label="Vertrag und Beitragsjahr",
        queryset=FeeAssignment.objects.select_related("contract", "tariff"),
    )
    member = _MemberChoiceField(
        label="Mitglied",
        queryset=Member.objects.select_related("person").filter(
            pk__in=ContractMember.objects.exclude(role=ContractMember.Role.UNKNOWN).values("member")
        ),
    )
    code = forms.CharField(
        label="Gutscheincode",
        max_length=128,
        widget=forms.PasswordInput(attrs={"autocomplete": "off"}),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        today = timezone.localdate()
        programs = self.fields["program"]
        assert isinstance(programs, forms.ModelChoiceField)
        programs.queryset = VoucherProgram.objects.filter(
            verified_at__isnull=False, expires_on__gte=today, deadline__gte=today
        )
