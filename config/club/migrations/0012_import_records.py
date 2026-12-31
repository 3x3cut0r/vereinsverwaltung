from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("club", "0011_vouchers"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="ImportRecord",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("source", models.CharField(max_length=100)),
                ("uid", models.CharField(max_length=100)),
                ("member", models.OneToOneField("club.member", on_delete=models.PROTECT)),
                (
                    "payer",
                    models.ForeignKey(
                        "club.person",
                        on_delete=models.PROTECT,
                        related_name="+",
                        null=True,
                        blank=True,
                    ),
                ),
                ("coverage", models.TextField(blank=True)),
                ("cutover", models.DateField()),
                ("fingerprint", models.CharField(max_length=64)),
                (
                    "created_by",
                    models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=["source", "uid"], name="club_importrecord_source_uid"
                    ),
                ],
            },
        ),
    ]
