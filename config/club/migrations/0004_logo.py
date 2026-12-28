from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("club", "0003_club_profile")]
    operations = [
        migrations.AddField(
            model_name="clubprofile",
            name="logo_png",
            field=models.BinaryField(default=bytes, blank=True),
        ),
        migrations.AddConstraint(
            model_name="clubprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(fresh_marker=False) | models.Q(logo_png=b""),
                name="club_clubprofile_no_marker_logo",
            ),
        ),
    ]
