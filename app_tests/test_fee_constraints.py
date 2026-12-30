from datetime import date
from decimal import Decimal

import pytest
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction

from config.club.models import TariffVersion


@pytest.mark.django_db
def test_tariff_rejects_late_date_equal_to_annual_date() -> None:
    actor = User.objects.create_user(username="test-fee-constraints")
    annual_date = date(2026, 4, 15)

    with (
        pytest.raises(IntegrityError, match="club_tariffversion_valid_dates"),
        transaction.atomic(),
    ):
        TariffVersion.objects.create(
            name="Standard",
            year=annual_date.year,
            annual_date=annual_date,
            late_date=annual_date,
            full_amount=Decimal("70.00"),
            late_amount=Decimal("35.00"),
            source="Synthetic tariff decision",
            created_by=actor,
        )
