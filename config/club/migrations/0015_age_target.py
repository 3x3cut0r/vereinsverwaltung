from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("club", "0014_tariff_classification"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="AgeTarget",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("year", models.PositiveSmallIntegerField()),
                ("age", models.PositiveSmallIntegerField()),
                ("tariff", models.ForeignKey("club.tariffversion", on_delete=models.PROTECT)),
                (
                    "created_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=["year", "age"], name="club_age_target_year_age"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(age__in=(18, 65)), name="club_age_target_valid_age"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(year__range=(1, 9999)), name="club_age_target_valid_year"
                    ),
                ],
            },
        ),
    ]
