from datetime import date
from decimal import Decimal

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_tariff_classification_migration_leaves_existing_tariff_unknown() -> None:
    before = [("club", "0013_member_entry_fields")]
    after = [("club", "0014_tariff_classification")]
    executor = MigrationExecutor(connection)
    leaf_nodes = executor.loader.graph.leaf_nodes()
    try:
        executor.migrate(before)
        old_apps = executor.loader.project_state(before).apps
        user = old_apps.get_model("auth", "User").objects.create(username="tariff-migration")
        old_tariffs = old_apps.get_model("club", "TariffVersion").objects
        tariff = old_tariffs.create(
            name="Familientarif aktiv und passiv",
            year=2026,
            annual_date=date(2026, 1, 1),
            late_date=date(2026, 7, 1),
            full_amount=Decimal("120.00"),
            late_amount=Decimal("60.00"),
            source="Legacy fee schedule",
            created_by=user,
        )
        original = old_tariffs.values().get(pk=tariff.pk)

        migrated_apps = MigrationExecutor(connection).migrate(after).apps
        migrated = migrated_apps.get_model("club", "TariffVersion").objects.filter(pk=tariff.pk)
        assert migrated.values().get() == {**original, "classification": "unknown"}

        with pytest.raises(IntegrityError), transaction.atomic():
            migrated.update(classification="invalid")
    finally:
        MigrationExecutor(connection).migrate(leaf_nodes)
