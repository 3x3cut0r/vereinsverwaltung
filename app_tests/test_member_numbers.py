from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from django.db import IntegrityError, connections, transaction

from config.club.models import Member, MemberNote, NoteField, Person
from config.club.numbers import allocate_member


def create_person(last_name: str = "Example") -> Person:
    return Person.objects.create(first_name="Alex", last_name=last_name)


@pytest.mark.django_db
def test_allocation_starts_at_one_and_returns_a_saved_member() -> None:
    person = create_person()

    member = allocate_member(person)

    assert Member.objects.get(person=person) == member
    assert member.number == "1"
    assert member.revision == 1
    assert allocate_member(create_person()).number == "2"


@pytest.mark.django_db
def test_allocation_uses_numeric_maximum_and_preserves_imports() -> None:
    imports = {"00010", "9", "10", "LEGACY-999", "²"}
    for number in imports:
        Member.objects.create(person=create_person(), number=number)

    assert allocate_member(create_person()).number == "11"
    assert set(Member.objects.values_list("number", flat=True)) == imports | {"11"}


@pytest.mark.django_db
def test_duplicate_number_and_duplicate_admission_are_rejected() -> None:
    person = create_person()
    member = Member.objects.create(person=person, number="0042")
    other_person = create_person()

    with pytest.raises(IntegrityError), transaction.atomic():
        Member.objects.create(person=other_person, number="0042")
    with pytest.raises(IntegrityError):
        allocate_member(person)

    member.refresh_from_db()
    assert member.number == "0042"
    assert allocate_member(other_person).number == "43"


@pytest.mark.django_db
def test_note_fields_are_seeded_and_member_notes_are_unique_per_field() -> None:
    assert dict(NoteField.objects.values_list("label", "restricted")) == {
        "Allgemeine Notiz": False,
        "Beitrags-Notiz": True,
        "zwischenzeitlich ausgetreten": False,
    }
    field = NoteField.objects.get(label="Allgemeine Notiz")
    member = allocate_member(create_person())
    MemberNote.objects.create(member=member, field=field, text="Example note")

    with pytest.raises(IntegrityError), transaction.atomic():
        MemberNote.objects.create(member=member, field=field, text="Another note")


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(("imported_number", "first_number"), [(None, 1), ("00098", 99)])
def test_concurrent_allocations_are_sequential(
    imported_number: str | None, first_number: int
) -> None:
    if imported_number is not None:
        Member.objects.create(person=create_person(), number=imported_number)
    people = [create_person(f"Example {index}") for index in range(4)]
    ready = Barrier(len(people), timeout=10)

    def allocate(person: Person) -> Member:
        try:
            ready.wait()
            return allocate_member(person)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(max_workers=len(people)) as executor:
        allocated = list(executor.map(allocate, people))

    expected = {str(number) for number in range(first_number, first_number + len(people))}
    assert {member.number for member in allocated} == expected
    if imported_number is not None:
        expected.add(imported_number)
    assert set(Member.objects.values_list("number", flat=True)) == expected
