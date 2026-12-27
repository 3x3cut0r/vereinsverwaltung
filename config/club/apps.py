from django.apps import AppConfig
from django.apps.registry import Apps
from django.db import router
from django.db.migrations import Migration
from django.db.models.signals import post_migrate

# Initial migrations distinguish a fresh database from an upgrade to the profile schema.
FRESH_INSTALL_MIGRATIONS = {
    ("auth", "0001_initial"),
    ("contenttypes", "0001_initial"),
    ("sessions", "0001_initial"),
    ("club", "0001_initial"),
    ("club", "0003_club_profile"),
}


def create_fresh_club_profile(
    *,
    using: str,
    apps: Apps | None = None,
    plan: list[tuple[Migration, bool]] | None = None,
    **kwargs: object,
) -> None:
    if not plan or apps is None or any(backwards for _, backwards in plan):
        return

    planned_migrations = {(migration.app_label, migration.name) for migration, _ in plan}
    if not FRESH_INSTALL_MIGRATIONS.issubset(planned_migrations):
        return

    try:
        profile = apps.get_model("club", "ClubProfile")
    except LookupError:
        return

    if router.allow_migrate(using, "club", model_name="clubprofile", model=profile):
        profile._default_manager.using(using).get_or_create(
            pk=1, defaults={"fresh_marker": True, "name": "", "short_name": ""}
        )


class ClubConfig(AppConfig):
    name = "config.club"

    def ready(self) -> None:
        post_migrate.connect(create_fresh_club_profile, sender=self)
