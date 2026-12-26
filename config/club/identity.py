from typing import TYPE_CHECKING

from django import forms
from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.models import User
from django.contrib.auth.validators import ASCIIUsernameValidator
from django.db.models import Q

if TYPE_CHECKING:
    PasswordFormBase = SetPasswordForm[User]
else:
    PasswordFormBase = SetPasswordForm


class AccountEmailField(forms.EmailField):
    """New accounts use a single canonical address as the unique login name."""

    default_validators = [*forms.EmailField.default_validators, ASCIIUsernameValidator()]

    def clean(self, value: object) -> str:
        email: str = super().clean(value)
        return email.lower()


def in_use(email: str) -> bool:
    return User.objects.filter(Q(username__iexact=email) | Q(email__iexact=email)).exists()
