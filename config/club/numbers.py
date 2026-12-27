from django.db import connections, router, transaction

from config.club.models import Member, Person


def allocate_member(person: Person) -> Member:
    """Admit a saved person with the next decimal number on PostgreSQL (READ COMMITTED)."""
    if person._state.adding:
        raise ValueError("Person must be saved before allocating a member number.")

    alias = router.db_for_write(Member, instance=person)
    db = connections[alias]
    members = Member.objects.using(alias)

    with transaction.atomic(using=alias):
        # Serialize admissions even on an empty table, and wait for pending imports.
        table = db.ops.quote_name(Member._meta.db_table)
        with db.cursor() as cursor:
            cursor.execute(f"LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE")

        numbers = members.values_list("number", flat=True).iterator()
        highest = max((int(number) for number in numbers if number.isdecimal()), default=0)
        return members.create(person=person, number=str(highest + 1))
