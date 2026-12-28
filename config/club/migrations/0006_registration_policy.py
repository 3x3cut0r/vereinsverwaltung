from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("club", "0005_setup_draft")]
    operations = [
        migrations.AddField(
            model_name="clubprofile",
            name="registration_domain",
            field=models.CharField(max_length=253, blank=True, default=""),
        ),
        migrations.AddField(
            model_name="clubprofile",
            name="registration_revision",
            field=models.PositiveBigIntegerField(default=0),
        ),
        migrations.AddConstraint(
            model_name="clubprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(fresh_marker=False) | models.Q(registration_domain=""),
                name="club_clubprofile_no_marker_registration_domain",
            ),
        ),
    ]
