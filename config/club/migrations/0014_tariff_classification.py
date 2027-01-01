from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("club", "0013_member_entry_fields")]

    operations = [
        migrations.AddField(
            model_name="tariffversion",
            name="classification",
            field=models.CharField(
                choices=[
                    ("unknown", "Ungeklärt"),
                    ("active", "Einzel aktiv"),
                    ("passive", "Einzel passiv"),
                    ("family", "Familie"),
                    ("other", "Sonstiger Tarif"),
                ],
                default="unknown",
                max_length=7,
            ),
        ),
        migrations.AddConstraint(
            model_name="tariffversion",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    classification__in=("unknown", "active", "passive", "family", "other")
                ),
                name="club_tariffversion_valid_classification",
            ),
        ),
    ]
