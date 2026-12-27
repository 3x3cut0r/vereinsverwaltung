from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor


def seed_note_fields(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    note_field = apps.get_model("club", "NoteField")
    note_field.objects.using(schema_editor.connection.alias).bulk_create(
        [
            note_field(label="Allgemeine Notiz", restricted=False),
            note_field(label="Beitrags-Notiz", restricted=True),
            note_field(label="zwischenzeitlich ausgetreten", restricted=False),
        ]
    )


class Migration(migrations.Migration):
    dependencies = [("club", "0001_initial")]
    operations = [
        migrations.CreateModel(
            name="Person",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("first_name", models.CharField(max_length=100)),
                ("last_name", models.CharField(max_length=100)),
            ],
        ),
        migrations.CreateModel(
            name="Member",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("number", models.CharField(max_length=64, unique=True)),
                ("revision", models.PositiveBigIntegerField(default=1)),
                ("person", models.OneToOneField(on_delete=models.CASCADE, to="club.person")),
            ],
        ),
        migrations.CreateModel(
            name="Membership",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("start", models.DateField()),
                ("notice", models.DateField(blank=True, null=True)),
                ("end", models.DateField(blank=True, null=True)),
                (
                    "member",
                    models.ForeignKey(
                        on_delete=models.CASCADE, related_name="periods", to="club.member"
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="Affiliation",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("start", models.DateField()),
                ("end", models.DateField(blank=True, null=True)),
                ("end_at_club_exit", models.BooleanField(default=False)),
                ("department", models.ForeignKey(on_delete=models.PROTECT, to="club.department")),
                (
                    "membership",
                    models.ForeignKey(
                        on_delete=models.CASCADE,
                        related_name="affiliations",
                        to="club.membership",
                    ),
                ),
            ],
        ),
        migrations.CreateModel(
            name="NoteField",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("label", models.CharField(max_length=100, unique=True)),
                ("restricted", models.BooleanField(default=False)),
            ],
        ),
        migrations.CreateModel(
            name="MemberNote",
            fields=[
                ("id", models.BigAutoField(primary_key=True, serialize=False)),
                ("text", models.TextField()),
                ("member", models.ForeignKey(on_delete=models.CASCADE, to="club.member")),
                ("field", models.ForeignKey(on_delete=models.PROTECT, to="club.notefield")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=["member", "field"], name="club_membernote_member_field"
                    )
                ],
            },
        ),
        migrations.RunPython(seed_note_fields, migrations.RunPython.noop),
    ]
