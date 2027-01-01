from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("club", "0016_age_timing")]

    operations = [
        migrations.AddField(
            model_name="agetiming",
            name="child_switch",
            field=models.BooleanField(default=False),
        ),
    ]
