import uuid

from django.conf import settings
from django.db import migrations, models

from config.club.models import setup_draft_expiry


class Migration(migrations.Migration):
    dependencies = [
        ("club", "0004_logo"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]
    operations = [
        migrations.CreateModel(
            name="SetupDraft",
            fields=[
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4, editable=False, primary_key=True, serialize=False
                    ),
                ),
                ("name", models.CharField(blank=True, max_length=200)),
                ("short_name", models.CharField(blank=True, max_length=100)),
                ("email", models.EmailField(blank=True, max_length=254)),
                (
                    "actor",
                    models.ForeignKey(
                        blank=True, null=True, on_delete=models.CASCADE, to=settings.AUTH_USER_MODEL
                    ),
                ),
                ("expires_at", models.DateTimeField(default=setup_draft_expiry)),
                ("approved", models.BooleanField(default=False)),
            ],
        ),
    ]
