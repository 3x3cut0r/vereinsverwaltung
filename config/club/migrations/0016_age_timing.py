from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("club", "0015_age_target")]

    operations = [
        migrations.CreateModel(
            name="AgeTiming",
            fields=[
                ("id", models.IntegerField(default=1, primary_key=True, serialize=False)),
                (
                    "timing",
                    models.CharField(
                        choices=[
                            ("next_year", "1. Januar des Folgejahres"),
                            ("birthday", "Am Geburtstag"),
                        ],
                        default="next_year",
                        max_length=9,
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(pk=1), name="club_age_timing_singleton"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(timing__in=("next_year", "birthday")),
                        name="club_age_timing_valid_timing",
                    ),
                ],
            },
        ),
    ]
