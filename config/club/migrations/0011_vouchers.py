from django.conf import settings
from django.db import migrations, models
from django.db.models.functions import Lower


class Migration(migrations.Migration):
    dependencies = [
        ("club", "0010_collection_schedule"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="VoucherProgram",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("name", models.CharField(max_length=100)),
                ("issuer", models.CharField(max_length=150)),
                ("instructions", models.TextField()),
                ("submission_route", models.CharField(max_length=200)),
                ("eligibility", models.TextField()),
                ("value", models.DecimalField(max_digits=10, decimal_places=2)),
                ("expires_on", models.DateField()),
                ("deadline", models.DateField()),
                ("verified_at", models.DateTimeField(null=True, blank=True)),
                (
                    "verified_by",
                    models.ForeignKey(
                        settings.AUTH_USER_MODEL,
                        on_delete=models.PROTECT,
                        related_name="+",
                        null=True,
                        blank=True,
                    ),
                ),
                (
                    "created_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(value__gt=0),
                        name="club_voucherprogram_value_positive",
                    ),
                    models.UniqueConstraint(
                        Lower("issuer"),
                        Lower("name"),
                        name="club_voucherprogram_identity",
                    ),
                ],
            },
        ),
        migrations.CreateModel(
            name="Voucher",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                (
                    "program",
                    models.ForeignKey(
                        "club.voucherprogram", on_delete=models.PROTECT, related_name="vouchers"
                    ),
                ),
                (
                    "assignment",
                    models.ForeignKey(
                        "club.feeassignment", on_delete=models.PROTECT, related_name="vouchers"
                    ),
                ),
                (
                    "member",
                    models.ForeignKey(
                        "club.member", on_delete=models.PROTECT, related_name="vouchers"
                    ),
                ),
                ("fingerprint", models.CharField(max_length=64)),
                (
                    "created_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("confirmed_at", models.DateTimeField(null=True, blank=True)),
                (
                    "confirmed_by",
                    models.ForeignKey(
                        settings.AUTH_USER_MODEL,
                        on_delete=models.PROTECT,
                        related_name="+",
                        null=True,
                        blank=True,
                    ),
                ),
                ("submitted_on", models.DateField(null=True, blank=True)),
                ("reimbursed_on", models.DateField(null=True, blank=True)),
                ("rejected_on", models.DateField(null=True, blank=True)),
                ("submission_reference", models.CharField(max_length=100, blank=True)),
                (
                    "submitted_by",
                    models.ForeignKey(
                        settings.AUTH_USER_MODEL,
                        on_delete=models.PROTECT,
                        related_name="+",
                        null=True,
                        blank=True,
                    ),
                ),
                (
                    "resolved_by",
                    models.ForeignKey(
                        settings.AUTH_USER_MODEL,
                        on_delete=models.PROTECT,
                        related_name="+",
                        null=True,
                        blank=True,
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=["program", "fingerprint"], name="club_voucher_program_fingerprint"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(reimbursed_on__isnull=True)
                        | models.Q(rejected_on__isnull=True),
                        name="club_voucher_outcomes_exclusive",
                    ),
                ],
            },
        ),
    ]
