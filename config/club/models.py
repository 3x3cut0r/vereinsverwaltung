from django.contrib.auth.models import User
from django.db import models


class AccountRevision(models.Model):
    account: models.OneToOneField[User, User] = models.OneToOneField(
        User, on_delete=models.CASCADE, primary_key=True, related_name="+"
    )
    revision: models.PositiveBigIntegerField[int, int] = models.PositiveBigIntegerField(default=0)


class Department(models.Model):
    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    name: models.CharField[str, str] = models.CharField(max_length=100, unique=True)
    heads: models.ManyToManyField[User, models.Model] = models.ManyToManyField(
        User, related_name="headed_departments", blank=True
    )
    released_to_board: models.BooleanField[bool, bool] = models.BooleanField(default=False)

    def __str__(self) -> str:
        return self.name


class RosterPerson(models.Model):
    """The read-only list projection is independent of login accounts."""

    id: models.BigAutoField[int, int] = models.BigAutoField(primary_key=True)
    display_name: models.CharField[str, str] = models.CharField(max_length=200)
    departments: models.ManyToManyField[Department, models.Model] = models.ManyToManyField(
        Department, related_name="people"
    )
