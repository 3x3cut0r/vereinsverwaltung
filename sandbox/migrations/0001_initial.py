from typing import ClassVar

from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True
    dependencies: ClassVar[list[tuple[str, str]]] = []
    operations = [
        migrations.CreateModel(
            name="Sample",
            fields=[
                ("code", models.SlugField(primary_key=True, serialize=False)),
                ("label", models.CharField(max_length=80)),
            ],
        ),
    ]
