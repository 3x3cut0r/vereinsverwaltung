"""Edit club branding and registration policy through the app-admin profile form."""

import re
from base64 import b64encode
from collections.abc import Iterator
from datetime import date
from io import BytesIO

import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from PIL import Image, PngImagePlugin

from config.club.models import ClubProfile, Member, Membership, Person

pytestmark = pytest.mark.django_db

PROFILE_URL = "/club/profile/"
OVERVIEW_URL = "/overview/"
PROFILE_LINK = rb'<a\b[^>]*\bhref=["\']/club/profile/["\'][^>]*>(.*?)</a>'
ORIGINAL = {"name": "Sportverein Morgenwiese", "short_name": "SVM"}
RENAMED = {"name": "Sportverein Abendwiese", "short_name": "SVA"}
DOMAIN = "morgenwiese.example"
PNG_URI = b"data:image/png;base64,"


def image_bytes(color: str) -> bytes:
    with Image.new("RGB", (32, 24), color) as image, BytesIO() as data:
        image.save(data, format="PNG")
        return data.getvalue()


def logo_upload(data: bytes) -> SimpleUploadedFile:
    return SimpleUploadedFile("club.png", data, content_type="image/png")


@pytest.fixture
def profile() -> ClubProfile:
    profile, _ = ClubProfile.objects.update_or_create(
        pk=1, defaults={**ORIGINAL, "fresh_marker": False, "logo_png": image_bytes("navy")}
    )
    return profile


@pytest.fixture
def administrator() -> User:
    user = User.objects.create_user(username="profile-admin")
    group, _ = Group.objects.get_or_create(name="administrator")
    user.groups.add(group)
    return user


@pytest.fixture(autouse=True)
def unchanged_member_records() -> Iterator[None]:
    person = Person.objects.create(first_name="Alex", last_name="Example")
    member = Member.objects.create(number="42", person=person)
    Membership.objects.create(member=member, start=date(2024, 1, 1))

    def snapshot() -> tuple[list[dict[str, object]], ...]:
        return (
            list(Person.objects.order_by("pk").values()),
            list(Member.objects.order_by("pk").values()),
            list(Membership.objects.order_by("pk").values()),
        )

    before = snapshot()
    yield
    assert snapshot() == before


def profile_snapshot() -> list[dict[str, object]]:
    return list(ClubProfile.objects.order_by("pk").values())


def edit_version(client: Client, profile: ClubProfile) -> object:
    response = client.get(PROFILE_URL)
    assert response.status_code == 200
    assert response.context is not None
    form = response.context["form"]
    assert {"name", "short_name", "logo", "remove_logo", "version"} <= form.fields.keys()
    assert form["name"].value() == profile.name
    assert form["short_name"].value() == profile.short_name
    version = form["version"].value()
    assert version is not None and version != ""
    return version


def test_configured_app_admin_sees_profile_link(
    client: Client, administrator: User, profile: ClubProfile
) -> None:
    client.force_login(administrator)

    response = client.get(OVERVIEW_URL)

    assert response.status_code == 200
    link = re.search(PROFILE_LINK, response.content, re.DOTALL)
    assert link is not None and b"Vereinsprofil" in link[1]


@pytest.mark.parametrize("role", ["membership", "no-role", "staff-superuser"])
@override_settings(ENVIRONMENT="dev")
def test_non_admin_has_no_link_and_cannot_access_profile_directly(
    client: Client, profile: ClubProfile, role: str
) -> None:
    profile.registration_domain = DOMAIN
    profile.registration_revision = 7
    profile.save(update_fields=["registration_domain", "registration_revision"])
    staff = role == "staff-superuser"
    user = User.objects.create_user(username="profile-viewer", is_staff=staff, is_superuser=staff)
    if role == "membership":
        group, _ = Group.objects.get_or_create(name=role)
        user.groups.add(group)
    client.force_login(user)
    before = profile_snapshot()

    overview = client.get(OVERVIEW_URL)
    read = client.get(PROFILE_URL)
    write = client.post(
        PROFILE_URL, {**RENAMED, "remove_logo": "on", "registration_domain": "other.example"}
    )

    assert overview.status_code == 200
    assert not re.search(PROFILE_LINK, overview.content, re.DOTALL)
    assert (read.status_code, write.status_code) == (403, 403)
    profile.refresh_from_db()
    assert (profile.registration_domain, profile.registration_revision) == (DOMAIN, 7)
    assert profile_snapshot() == before


@pytest.mark.parametrize("inactive_admin", [False, True], ids=["anonymous", "inactive-admin"])
def test_anonymous_or_inactive_admin_is_sent_to_login(
    client: Client, administrator: User, profile: ClubProfile, inactive_admin: bool
) -> None:
    if inactive_admin:
        client.force_login(administrator)
        administrator.is_active = False
        administrator.save(update_fields=["is_active"])
    before = profile_snapshot()

    assert not re.search(PROFILE_LINK, client.get("/").content, re.DOTALL)
    for response in (client.get(PROFILE_URL), client.post(PROFILE_URL, RENAMED)):
        assert response.status_code == 302
        assert response["Location"] == f"/?next={PROFILE_URL}"
    assert profile_snapshot() == before


@pytest.mark.parametrize("fresh", [False, True], ids=["missing", "fresh"])
def test_unconfigured_profile_is_hidden_and_returns_404(
    client: Client, administrator: User, fresh: bool
) -> None:
    ClubProfile.objects.all().delete()
    if fresh:
        ClubProfile.objects.create(fresh_marker=True)
    client.force_login(administrator)
    before = profile_snapshot()

    overview = client.get(OVERVIEW_URL)
    assert overview.status_code == 200
    assert not re.search(PROFILE_LINK, overview.content, re.DOTALL)
    assert client.get(PROFILE_URL).status_code == 404
    assert client.post(PROFILE_URL, RENAMED).status_code == 404
    assert profile_snapshot() == before


@override_settings(ENVIRONMENT="dev")
def test_revoking_admin_blocks_an_already_open_form(
    client: Client, administrator: User, profile: ClubProfile
) -> None:
    client.force_login(administrator)
    version = edit_version(client, profile)
    administrator.groups.remove(Group.objects.get(name="administrator"))
    before = profile_snapshot()

    response = client.post(
        PROFILE_URL, {**RENAMED, "version": version, "registration_domain": DOMAIN}
    )
    assert response.status_code == 403
    assert client.get(PROFILE_URL).status_code == 403
    assert not re.search(PROFILE_LINK, client.get(OVERVIEW_URL).content, re.DOTALL)
    assert profile_snapshot() == before


def test_profile_post_requires_csrf(administrator: User, profile: ClubProfile) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(administrator)
    version = edit_version(client, profile)
    before = profile_snapshot()

    response = client.post(PROFILE_URL, {**RENAMED, "version": version, "remove_logo": "on"})

    assert response.status_code == 403
    assert profile_snapshot() == before


def test_rename_and_upload_render_in_branding_then_retain_and_remove_logo(
    administrator: User, profile: ClubProfile
) -> None:
    client = Client(enforce_csrf_checks=True)
    client.force_login(administrator)
    version = edit_version(client, profile)
    old_logo = bytes(profile.logo_png)
    token = client.cookies[settings.CSRF_COOKIE_NAME].value
    response = client.post(
        PROFILE_URL,
        {
            **RENAMED,
            "version": version,
            "logo": logo_upload(image_bytes("teal")),
            "csrfmiddlewaretoken": token,
        },
    )

    assert response.status_code == 302
    profile.refresh_from_db()
    assert (profile.name, profile.short_name) == (RENAMED["name"], RENAMED["short_name"])
    logo = bytes(profile.logo_png)
    assert logo != old_logo
    with Image.open(BytesIO(logo)) as image:
        assert image.format == "PNG"
        assert image.getpixel((0, 0)) == (0, 128, 128)
    login = Client().get("/")
    assert login.status_code == 200
    assert RENAMED["name"].encode() in login.content
    assert RENAMED["short_name"].encode() in client.get(OVERVIEW_URL).content
    uri = re.escape(PNG_URI + b64encode(logo))
    assert re.search(rb'<img\b[^>]*\bsrc=["\']' + uri + rb'["\']', login.content)

    for remove in (False, True):
        version = edit_version(client, profile)
        names = {"name": "Sportverein Sternwiese", "short_name": "SVS"}
        data = {**names, "version": version, "csrfmiddlewaretoken": token}
        if remove:
            data["remove_logo"] = "on"
        assert client.post(PROFILE_URL, data).status_code == 302
        profile.refresh_from_db()
        assert (profile.name, profile.short_name) == (names["name"], names["short_name"])
        assert bytes(profile.logo_png) == (b"" if remove else logo)
    assert PNG_URI not in Client().get("/").content


def test_logo_upload_accepts_valid_png_at_one_mib(
    client: Client, administrator: User, profile: ClubProfile
) -> None:
    client.force_login(administrator)
    version = edit_version(client, profile)
    max_bytes = 1024 * 1024
    with Image.new("RGB", (32, 24), "teal") as image, BytesIO() as data:
        # An uncompressed text chunk controls file size without changing the pixels.
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Comment", "")
        image.save(data, format="PNG", pnginfo=metadata)
        padding_size = max_bytes - data.tell()
        data.seek(0)
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Comment", "x" * padding_size)
        image.save(data, format="PNG", pnginfo=metadata)
        upload = logo_upload(data.getvalue())
    assert upload.size == max_bytes

    response = client.post(PROFILE_URL, {**ORIGINAL, "version": version, "logo": upload})

    assert response.status_code == 302
    profile.refresh_from_db()
    with Image.open(BytesIO(bytes(profile.logo_png))) as image:
        assert image.format == "PNG"
        assert image.getpixel((0, 0)) == (0, 128, 128)


def test_replacing_and_removing_existing_logo_shows_error_without_saving(
    client: Client, administrator: User, profile: ClubProfile
) -> None:
    client.force_login(administrator)
    version = edit_version(client, profile)
    before = profile_snapshot()
    assert profile.logo_png

    response = client.post(
        PROFILE_URL,
        {
            **RENAMED,
            "version": version,
            "logo": logo_upload(image_bytes("teal")),
            "remove_logo": "on",
        },
    )

    error = "Lade ein neues Logo hoch oder entferne das alte Logo."
    assert response.status_code == 200
    assert response.context is not None
    assert response.context["form"].errors == {"logo": [error]}
    assert error.encode() in response.content
    assert profile_snapshot() == before


@pytest.mark.parametrize("invalid_field", ["logo", "name", "short_name"])
def test_invalid_profile_submit_has_field_error_and_no_partial_write(
    client: Client, administrator: User, profile: ClubProfile, invalid_field: str
) -> None:
    client.force_login(administrator)
    data: dict[str, object] = {
        **RENAMED,
        "version": edit_version(client, profile),
        "logo": logo_upload(image_bytes("teal")),
    }
    data[invalid_field] = {
        "logo": logo_upload(b"not an image"),
        "name": "   ",
        "short_name": "X" * 101,
    }[invalid_field]
    before = profile_snapshot()

    response = client.post(PROFILE_URL, data)

    assert response.context is not None
    assert invalid_field in response.context["form"].errors
    assert profile_snapshot() == before


def test_stale_form_cannot_overwrite_newer_names_or_logo(
    client: Client, administrator: User, profile: ClubProfile
) -> None:
    client.force_login(administrator)
    stale_version = edit_version(client, profile)
    current_version = edit_version(client, profile)
    winner = client.post(
        PROFILE_URL,
        {**RENAMED, "version": current_version, "logo": logo_upload(image_bytes("teal"))},
    )
    assert winner.status_code == 302
    before = profile_snapshot()

    response = client.post(
        PROFILE_URL, {**ORIGINAL, "version": stale_version, "logo": logo_upload(image_bytes("red"))}
    )

    assert response.status_code == 409
    assert profile_snapshot() == before


@pytest.mark.parametrize("environment", ["local", "ci", "dev"])
def test_omitting_registration_domain_preserves_policy(
    client: Client, administrator: User, profile: ClubProfile, environment: str
) -> None:
    profile.registration_domain = DOMAIN
    profile.registration_revision = 7
    profile.save(update_fields=["registration_domain", "registration_revision"])
    client.force_login(administrator)

    with override_settings(ENVIRONMENT=environment):
        page = client.get(PROFILE_URL)
        assert b'name="registration_domain"' in page.content
        assert DOMAIN.encode() in page.content
        response = client.post(PROFILE_URL, {**RENAMED, "version": edit_version(client, profile)})

    assert response.status_code == 302
    profile.refresh_from_db()
    assert profile.name == RENAMED["name"]
    assert (profile.registration_domain, profile.registration_revision) == (DOMAIN, 7)


@pytest.mark.parametrize("domains", [[DOMAIN, "other.example"], [DOMAIN, DOMAIN], [DOMAIN, ""]])
@override_settings(ENVIRONMENT="dev")
def test_repeated_registration_domain_has_field_error_and_no_partial_write(
    client: Client, administrator: User, profile: ClubProfile, domains: list[str]
) -> None:
    profile.registration_domain = DOMAIN
    profile.registration_revision = 7
    profile.save(update_fields=["registration_domain", "registration_revision"])
    client.force_login(administrator)
    before = profile_snapshot()

    response = client.post(
        PROFILE_URL,
        {
            **RENAMED,
            "version": edit_version(client, profile),
            "registration_domain": domains,
            "logo": logo_upload(image_bytes("teal")),
        },
    )

    error = "Gib die Registrierungsdomain nur einmal an."
    assert response.status_code == 200
    assert response.context is not None
    assert response.context["form"].errors == {"registration_domain": [error]}
    assert error.encode() in response.content
    assert profile_snapshot() == before


@pytest.mark.parametrize("environment", ["prod", "unknown"])
@pytest.mark.parametrize("submitted_domain", ["other.example", [DOMAIN, "other.example"]])
def test_registration_domain_is_hidden_and_ignores_forged_posts(
    client: Client,
    administrator: User,
    profile: ClubProfile,
    environment: str,
    submitted_domain: str | list[str],
) -> None:
    profile.registration_domain = DOMAIN
    profile.registration_revision = 7
    profile.save(update_fields=["registration_domain", "registration_revision"])
    client.force_login(administrator)

    with override_settings(ENVIRONMENT=environment):
        page = client.get(PROFILE_URL)
        assert b'name="registration_domain"' not in page.content
        assert DOMAIN.encode() not in page.content
        response = client.post(
            PROFILE_URL,
            {
                **RENAMED,
                "version": edit_version(client, profile),
                "registration_domain": submitted_domain,
                "registration_revision": 99,
            },
        )

    assert response.status_code == 302
    profile.refresh_from_db()
    assert profile.name == RENAMED["name"]
    assert (profile.registration_domain, profile.registration_revision) == (DOMAIN, 7)


@override_settings(ENVIRONMENT="dev")
def test_stale_form_is_rejected_after_clearing_and_restoring_registration_domain(
    client: Client, administrator: User, profile: ClubProfile
) -> None:
    client.force_login(administrator)
    response = client.post(
        PROFILE_URL,
        {
            **ORIGINAL,
            "version": edit_version(client, profile),
            "registration_domain": DOMAIN.upper(),
        },
    )
    assert response.status_code == 302
    profile.refresh_from_db()
    assert (profile.registration_domain, profile.registration_revision) == (DOMAIN, 1)
    stale_version = edit_version(client, profile)
    stale_data = {**RENAMED, "version": stale_version, "registration_domain": "other.example"}

    for domain, revision in ((DOMAIN, 1), ("", 2), (DOMAIN, 3)):
        response = client.post(
            PROFILE_URL,
            {**ORIGINAL, "version": edit_version(client, profile), "registration_domain": domain},
        )
        assert response.status_code == 302
        profile.refresh_from_db()
        assert (profile.registration_domain, profile.registration_revision) == (domain, revision)
        if revision > 1:
            before = profile_snapshot()
            assert client.post(PROFILE_URL, stale_data).status_code == 409
            assert profile_snapshot() == before
