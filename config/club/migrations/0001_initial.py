from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies = [migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [
        migrations.CreateModel(
            name="AccountRevision",
            fields=[
                (
                    "account",
                    models.OneToOneField(
                        on_delete=models.CASCADE,
                        primary_key=True,
                        related_name="+",
                        serialize=False,
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                ("revision", models.PositiveBigIntegerField(default=0)),
            ],
        ),
        migrations.CreateModel(
            name="Department",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=100, unique=True)),
                ("released_to_board", models.BooleanField(default=False)),
                (
                    "heads",
                    models.ManyToManyField(
                        blank=True, related_name="headed_departments", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="RosterPerson",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("display_name", models.CharField(max_length=200)),
                (
                    "departments",
                    models.ManyToManyField(related_name="people", to="club.department"),
                ),
            ],
        ),
    ]
