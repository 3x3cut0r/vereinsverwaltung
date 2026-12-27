from django.db import migrations, models

_NONBLANK_NAME = "[^\t-\r\x1c-\x20\x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"


class Migration(migrations.Migration):
    dependencies = [("club", "0002_members")]
    operations = [
        migrations.CreateModel(
            name="ClubProfile",
            fields=[
                ("id", models.IntegerField(default=1, primary_key=True, serialize=False)),
                ("name", models.CharField(blank=True, max_length=200)),
                ("short_name", models.CharField(blank=True, max_length=100)),
                ("fresh_marker", models.BooleanField(default=False)),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(pk=1), name="club_clubprofile_singleton"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(fresh_marker=True, name="", short_name="")
                        | models.Q(
                            fresh_marker=False,
                            name__regex=_NONBLANK_NAME,
                            short_name__regex=_NONBLANK_NAME,
                        ),
                        name="club_clubprofile_valid_names",
                    ),
                ],
            },
        ),
    ]
