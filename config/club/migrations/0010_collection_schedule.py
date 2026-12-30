from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("club", "0009_fees"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="CollectionSchedule",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("year", models.PositiveSmallIntegerField(unique=True)),
                ("second_date", models.DateField()),
                ("allow_other", models.BooleanField(default=False)),
                (
                    "updated_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(second_date__year=models.F("year")),
                        name="club_collectionschedule_second_date_in_year",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="CollectionPlan",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "assignment",
                    models.OneToOneField(
                        "club.feeassignment",
                        on_delete=models.PROTECT,
                        related_name="collection_plan",
                    ),
                ),
                (
                    "method",
                    models.CharField(
                        max_length=5,
                        choices=[("sepa", "Lastschrift"), ("other", "Andere (kein SEPA)")],
                        default="sepa",
                    ),
                ),
                ("manual_date", models.DateField(null=True, blank=True)),
                (
                    "updated_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(method__in=("sepa", "other")),
                        name="club_collectionplan_valid_method",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(manual_date__isnull=True) | models.Q(method="sepa"),
                        name="club_collectionplan_manual_date_requires_sepa",
                    ),
                ],
            },
        ),
    ]
