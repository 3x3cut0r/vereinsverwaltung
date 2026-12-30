from django.conf import settings
from django.db import migrations, models

_NONBLANK_NAME = "[^\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"


class Migration(migrations.Migration):
    dependencies = [
        ("club", "0008_contracts"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="TariffVersion",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=100)),
                ("year", models.PositiveSmallIntegerField()),
                ("annual_date", models.DateField()),
                ("late_date", models.DateField()),
                ("full_amount", models.DecimalField(max_digits=10, decimal_places=2)),
                ("late_amount", models.DecimalField(max_digits=10, decimal_places=2)),
                ("source", models.CharField(max_length=200)),
                (
                    "created_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=["name", "year"], name="club_tariffversion_name_year"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(year__range=(1, 9999)),
                        name="club_tariffversion_valid_year",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(late_date__gt=models.F("annual_date")),
                        name="club_tariffversion_valid_dates",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(full_amount__gte=0, late_amount__gte=0),
                        name="club_tariffversion_nonnegative_amounts",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            name__regex=_NONBLANK_NAME, source__regex=_NONBLANK_NAME
                        ),
                        name="club_tariffversion_required_text",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="FeeAssignment",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("contract", models.ForeignKey("club.contract", on_delete=models.PROTECT)),
                ("tariff", models.ForeignKey("club.tariffversion", on_delete=models.PROTECT)),
                ("year", models.PositiveSmallIntegerField()),
                (
                    "created_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=["contract", "year"], name="club_feeassignment_contract_year"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(year__range=(1, 9999)),
                        name="club_feeassignment_valid_year",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="FeeException",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("contract", models.ForeignKey("club.contract", on_delete=models.PROTECT)),
                ("start", models.DateField()),
                ("end", models.DateField()),
                (
                    "kind",
                    models.CharField(
                        max_length=10,
                        choices=[
                            ("waiver", "Erlass"),
                            ("honorary", "Ehrenmitgliedschaft"),
                            ("reduction", "Ermäßigung"),
                            ("deferral", "Stundung"),
                        ],
                    ),
                ),
                (
                    "amount",
                    models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True),
                ),
                ("reason", models.CharField(max_length=200)),
                (
                    "created_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(end__gte=models.F("start")),
                        name="club_feeexception_valid_dates",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            kind__in=("waiver", "honorary", "reduction", "deferral")
                        ),
                        name="club_feeexception_valid_kind",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(amount__isnull=True) | models.Q(amount__gte=0),
                        name="club_feeexception_nonnegative_amount",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(reason__regex=_NONBLANK_NAME),
                        name="club_feeexception_required_reason",
                    ),
                ],
            },
        ),
    ]
