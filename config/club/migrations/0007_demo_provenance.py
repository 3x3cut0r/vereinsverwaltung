from django.apps.registry import Apps
from django.db import migrations, models
from django.db.backends.base.schema import BaseDatabaseSchemaEditor


def discard_demo_drafts(apps: Apps, schema_editor: BaseDatabaseSchemaEditor) -> None:
    drafts = apps.get_model("club", "SetupDraft")._default_manager.using(
        schema_editor.connection.alias
    )
    drafts.exclude(demo_key="", demo_version="").delete()


class Migration(migrations.Migration):
    dependencies = [("club", "0006_registration_policy")]
    operations = [
        migrations.AddField(
            model_name="clubprofile",
            name="demo_key",
            field=models.CharField(max_length=100, default="", blank=True, editable=False),
        ),
        migrations.AddField(
            model_name="clubprofile",
            name="demo_version",
            field=models.CharField(max_length=100, default="", blank=True, editable=False),
        ),
        migrations.AddField(
            model_name="clubprofile",
            name="demo_inventory",
            field=models.JSONField(default=dict, blank=True, editable=False),
        ),
        migrations.AddField(
            model_name="setupdraft",
            name="demo_key",
            field=models.CharField(max_length=100, default="", blank=True, editable=False),
        ),
        migrations.AddField(
            model_name="setupdraft",
            name="demo_version",
            field=models.CharField(max_length=100, default="", blank=True, editable=False),
        ),
        migrations.AddConstraint(
            model_name="clubprofile",
            constraint=models.CheckConstraint(
                condition=models.Q(demo_key="", demo_version="", demo_inventory={})
                | (
                    models.Q(fresh_marker=False, demo_inventory__contains={})
                    & ~models.Q(demo_key="")
                    & ~models.Q(demo_version="")
                    & ~models.Q(demo_inventory={})
                ),
                name="club_clubprofile_demo_provenance",
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, reverse_code=discard_demo_drafts),
    ]
