from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("club", "0012_import_records")]

    operations = [
        migrations.AddField(
            model_name="department",
            name="blsv_code",
            field=models.TextField(blank=True),
        ),
        migrations.AddField(
            model_name="person",
            name="title",
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name="person",
            name="name_suffix",
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name="person",
            name="gender",
            field=models.CharField(
                blank=True,
                choices=[("m", "Männlich"), ("w", "Weiblich"), ("d", "Divers")],
                max_length=1,
            ),
        ),
        migrations.AddField(
            model_name="person",
            name="birth_date",
            field=models.DateField(blank=True, null=True),
        ),
    ]
