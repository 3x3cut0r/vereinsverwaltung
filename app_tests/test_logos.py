"""Validate and persist club logos independently of member data and media files."""

import re
from base64 import b64encode
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Protocol, cast

import pytest
from django.contrib.auth.models import AnonymousUser, Group, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import BinaryField
from django.test import Client
from PIL import Image
from PIL.PngImagePlugin import PngImageFile, PngInfo

from config.club.logos import set_logo
from config.club.models import ClubProfile, Member, Membership, Person

pytestmark = pytest.mark.django_db

MAX_UPLOAD_BYTES = 1024 * 1024
PNG_URI_PREFIX = b"data:image/png;base64,"


class MediaRootSettings(Protocol):
    MEDIA_ROOT: Path


@pytest.fixture
def profile() -> ClubProfile:
    result, _ = ClubProfile.objects.update_or_create(
        pk=1,
        defaults={"name": "Sportverein Morgenwiese", "short_name": "SVM", "fresh_marker": False},
    )
    return result


@pytest.fixture
def administrator() -> User:
    user = User.objects.create_user(username="logo-admin")
    group, _ = Group.objects.get_or_create(name="administrator")
    user.groups.add(group)
    return user


def image_bytes(
    image_format: str = "PNG", size: tuple[int, int] = (32, 24), **options: object
) -> bytes:
    with Image.new("RGB", size, "navy") as image, BytesIO() as output:
        image.save(output, format=image_format, **options)
        return output.getvalue()


def png_with_byte_length(length: int) -> bytes:
    metadata = PngInfo()
    metadata.add_text("Padding", "")
    padding = length - len(image_bytes(pnginfo=metadata))
    metadata = PngInfo()
    metadata.add_text("Padding", "x" * padding)
    data = image_bytes(pnginfo=metadata)
    assert len(data) == length
    return data


def stored_logo(profile: ClubProfile) -> bytes:
    profile.refresh_from_db()
    return bytes(profile.logo_png)


def test_logo_field_defaults_to_empty_bytes(profile: ClubProfile) -> None:
    field = ClubProfile._meta.get_field("logo_png")
    assert isinstance(field, BinaryField)
    default = field.get_default()
    assert isinstance(default, bytes)
    assert default == b""
    assert stored_logo(profile) == b""


@pytest.mark.parametrize("image_format", ["PNG", "JPEG"])
def test_administrator_can_store_normalized_png(
    profile: ClubProfile, administrator: User, image_format: str
) -> None:
    if image_format == "PNG":
        metadata = PngInfo()
        metadata.add_text("Description", "synthetic metadata")
        data = image_bytes("PNG", (1024, 512), pnginfo=metadata)
    else:
        exif = Image.Exif()
        exif[270] = "synthetic metadata"
        data = image_bytes("JPEG", (512, 1024), exif=exif)

    assert set_logo(administrator, data) is None

    logo = stored_logo(profile)
    assert logo != data
    with Image.open(BytesIO(logo)) as output:
        output.load()
        assert output.format == "PNG"
        assert 0 < output.width <= 192
        assert 0 < output.height <= 192
        assert not output.info
        assert not output.getexif()


def test_accepts_png_at_upload_byte_limit(profile: ClubProfile, administrator: User) -> None:
    assert set_logo(administrator, png_with_byte_length(MAX_UPLOAD_BYTES)) is None
    assert stored_logo(profile)


def test_fresh_administrator_grant_allows_replacement(
    profile: ClubProfile, administrator: User
) -> None:
    set_logo(administrator, image_bytes())
    before = stored_logo(profile)
    assert before
    candidate = User.objects.create_user(username="logo-new-admin")
    actor = User.objects.prefetch_related("groups").get(pk=candidate.pk)
    assert not list(actor.groups.all())
    candidate.groups.add(Group.objects.get(name="administrator"))

    assert set_logo(actor, image_bytes(size=(16, 16))) is None

    after = stored_logo(profile)
    assert after and after != before


@pytest.mark.parametrize(
    "case",
    [
        "empty",
        "not-an-image",
        "truncated-jpeg",
        "unsupported-bmp",
        "animated-png",
        "too-wide",
        "too-tall",
        "too-many-bytes",
    ],
)
def test_invalid_upload_does_not_replace_logo(
    profile: ClubProfile, administrator: User, case: str
) -> None:
    set_logo(administrator, image_bytes())
    before = stored_logo(profile)
    assert before

    match case:
        case "empty":
            data = b""
        case "not-an-image":
            data = b"not an image"
        case "truncated-jpeg":
            data = image_bytes("JPEG", (128, 128))[:-16]
        case "unsupported-bmp":
            data = image_bytes("BMP")
        case "animated-png":
            with Image.new("RGB", (32, 24), "orange") as frame:
                data = image_bytes(save_all=True, append_images=[frame], duration=100)
            with Image.open(BytesIO(data)) as animation:
                assert cast(PngImageFile, animation).is_animated
        case "too-wide":
            data = image_bytes(size=(1025, 1))
        case "too-tall":
            data = image_bytes(size=(1, 1025))
        case "too-many-bytes":
            data = png_with_byte_length(MAX_UPLOAD_BYTES + 1)
        case _:
            pytest.fail(f"Unknown upload case: {case}")

    with pytest.raises(ValidationError):
        set_logo(administrator, data)

    assert stored_logo(profile) == before


@pytest.mark.parametrize(
    "role", ["anonymous", "unassigned", "membership", "staff-superuser", "inactive", "revoked"]
)
def test_only_current_active_administrator_can_replace_or_remove_logo(
    profile: ClubProfile, administrator: User, role: str
) -> None:
    set_logo(administrator, image_bytes())
    before = stored_logo(profile)
    assert before
    actor: User | AnonymousUser
    if role == "anonymous":
        actor = AnonymousUser()
    elif role in {"inactive", "revoked"}:
        actor = User.objects.prefetch_related("groups").get(pk=administrator.pk)
        assert any(group.name == "administrator" for group in actor.groups.all())
        if role == "revoked":
            administrator.groups.clear()
        else:
            User.objects.filter(pk=administrator.pk).update(is_active=False)
    else:
        actor = User.objects.create_user(
            username="logo-non-admin",
            is_staff=role == "staff-superuser",
            is_superuser=role == "staff-superuser",
        )
        if role == "membership":
            group, _ = Group.objects.get_or_create(name="membership")
            actor.groups.add(group)

    for data in (image_bytes(size=(16, 16)), None):
        with pytest.raises(PermissionDenied):
            set_logo(actor, data)
        assert stored_logo(profile) == before


def test_login_logo_survives_rename_without_touching_members_or_media(
    profile: ClubProfile,
    administrator: User,
    client: Client,
    settings: MediaRootSettings,
    tmp_path: Path,
) -> None:
    settings.MEDIA_ROOT = tmp_path
    existing_file = tmp_path / "existing.txt"
    existing_file.write_bytes(b"existing storage content")
    person = Person.objects.create(first_name="Alex", last_name="Example")
    member = Member.objects.create(number="42", person=person)
    Membership.objects.create(member=member, start=date(2024, 1, 1))

    def member_records() -> tuple[list[dict[str, object]], ...]:
        return (
            list(Person.objects.order_by("pk").values()),
            list(Member.objects.order_by("pk").values()),
            list(Membership.objects.order_by("pk").values()),
        )

    def assert_no_side_effects() -> None:
        assert member_records() == before
        assert set(tmp_path.rglob("*")) == {existing_file}
        assert existing_file.read_bytes() == b"existing storage content"

    before = member_records()
    response = client.get("/")
    assert response.status_code == 200
    assert PNG_URI_PREFIX not in response.content
    assert set_logo(administrator, image_bytes()) is None
    logo = stored_logo(profile)
    assert logo
    uri = PNG_URI_PREFIX + b64encode(logo)
    image_tag = rb"<img\b[^>]*\s+src\s*=\s*([\"'])" + re.escape(uri) + rb"\1"

    response = client.get("/")
    assert response.status_code == 200
    assert re.search(image_tag, response.content)
    assert_no_side_effects()

    profile.name = "Sportverein Abendwiese"
    profile.short_name = "SVA"
    profile.save()

    response = client.get("/")
    assert response.status_code == 200
    assert b"Sportverein Abendwiese" in response.content
    assert re.search(image_tag, response.content)
    assert stored_logo(profile) == logo
    assert_no_side_effects()

    assert set_logo(administrator, None) is None
    assert stored_logo(profile) == b""
    response = client.get("/")
    assert response.status_code == 200
    assert PNG_URI_PREFIX not in response.content
    assert_no_side_effects()
