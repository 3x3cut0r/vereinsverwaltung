import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db(transaction=True)
def test_member_data_migration_leaves_existing_records_unset() -> None:
    before = [("club", "0012_import_records")]
    after = [("club", "0013_member_entry_fields")]
    executor = MigrationExecutor(connection)
    leaf_nodes = executor.loader.graph.leaf_nodes()
    executor.migrate(before)
    try:
        old_apps = executor.loader.project_state(before).apps
        person = old_apps.get_model("club", "Person").objects.create(
            first_name="Alex", last_name="Muster"
        )
        member = old_apps.get_model("club", "Member").objects.create(number="0042", person=person)
        department = old_apps.get_model("club", "Department").objects.create(name="Walking")

        migrated_apps = MigrationExecutor(connection).migrate(after).apps
        migrated = migrated_apps.get_model("club", "Member").objects.get(pk=member.pk)
        assert (migrated.number, migrated.person_id) == ("0042", person.pk)
        person = migrated.person
        assert (person.first_name, person.last_name) == ("Alex", "Muster")
        assert (person.title, person.name_suffix, person.gender, person.birth_date) == (
            "",
            "",
            "",
            None,
        )
        migrated_department = migrated_apps.get_model("club", "Department").objects.get(
            pk=department.pk
        )
        assert (migrated_department.name, migrated_department.blsv_code) == ("Walking", "")
    finally:
        MigrationExecutor(connection).migrate(leaf_nodes)
