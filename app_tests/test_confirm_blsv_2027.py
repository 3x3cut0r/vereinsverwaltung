import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError
from django.db.models.signals import post_save

from config.club.models import Department
from config.club.profiles.blsv_reference import reference_codes

pytestmark = pytest.mark.django_db


def department_codes() -> dict[str, str]:
    return dict(Department.objects.values_list("name", "blsv_code"))


@pytest.mark.parametrize("options", [{}, {"reference": False}])
def test_reference_requires_explicit_opt_in(options: dict[str, bool]) -> None:
    Department.objects.create(name="Walking")

    with pytest.raises(CommandError, match="--reference"):
        call_command("confirm_blsv_2027", **options)

    assert department_codes() == {"Walking": ""}


def test_assigns_reference_codes_only_to_exact_existing_matches() -> None:
    codes = reference_codes()
    untouched = {"walking": "", "Walking ": "", "Nordic Walking": "17", "Andere": ""}
    Department.objects.bulk_create(
        [Department(name=name) for name in codes]
        + [Department(name=name, blsv_code=code) for name, code in untouched.items()]
    )

    call_command("confirm_blsv_2027", "--reference")

    assert department_codes() == codes | untouched


def test_accepts_a_subset_and_leaves_existing_reference_codes_unchanged() -> None:
    Department.objects.create(name="Walking", blsv_code="34")
    Department.objects.create(name="Gymnastik")

    call_command("confirm_blsv_2027", reference=True)
    call_command("confirm_blsv_2027", reference=True)

    assert department_codes() == {"Walking": "34", "Gymnastik": "34"}


def test_conflicting_code_blocks_all_assignments() -> None:
    Department.objects.create(name="Fußball")
    Department.objects.create(name="Walking", blsv_code="17")

    with pytest.raises(CommandError, match=r"Walking.*17.*34"):
        call_command("confirm_blsv_2027", "--reference")

    assert department_codes() == {"Fußball": "", "Walking": "17"}


def test_write_failure_rolls_back_all_assignments() -> None:
    Department.objects.create(name="Walking")
    Department.objects.create(name="Gymnastik")

    def fail_after_both_writes(**kwargs: object) -> None:
        if Department.objects.filter(blsv_code="34").count() == 2:
            raise IntegrityError("simulated write failure")

    post_save.connect(fail_after_both_writes, sender=Department)
    try:
        with pytest.raises(IntegrityError, match="simulated write failure"):
            call_command("confirm_blsv_2027", "--reference")
    finally:
        post_save.disconnect(fail_after_both_writes, sender=Department)

    assert department_codes() == {"Walking": "", "Gymnastik": ""}
