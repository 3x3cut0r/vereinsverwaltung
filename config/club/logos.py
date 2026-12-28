from io import BytesIO
from struct import error as StructError

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.utils.translation import gettext as _
from PIL import Image, PngImagePlugin

from config.access import roles_for
from config.club.models import ClubProfile

_FORMATS = ("PNG", "JPEG")
_MAX_BYTES = 1024 * 1024
_MAX_AXIS = 1024
_THUMBNAIL_AXIS = 192


def _logo_png(data: bytes) -> bytes:
    if not isinstance(data, bytes) or not data:
        raise ValidationError(_("Das Logo muss ein PNG- oder JPEG-Bild sein."))
    if len(data) > _MAX_BYTES:
        raise ValidationError(_("Das Logo darf höchstens 1 MiB groß sein."))

    try:
        with Image.open(BytesIO(data), formats=_FORMATS) as image:
            if not (1 <= image.width <= _MAX_AXIS and 1 <= image.height <= _MAX_AXIS):
                raise ValidationError(_("Das Logo darf höchstens 1024 Pixel pro Seite messen."))
            if (
                image.format not in _FORMATS
                or getattr(image, "is_animated", False)
                or (
                    isinstance(image, PngImagePlugin.PngImageFile)
                    and image.get_format_mimetype() == "image/apng"
                )
            ):
                raise ValidationError(
                    _("Das Logo muss ein Einzelbild im PNG- oder JPEG-Format sein.")
                )
            image.verify()

        with Image.open(BytesIO(data), formats=_FORMATS) as image:
            image.load()
            mode = "RGB" if image.mode == "RGB" and "transparency" not in image.info else "RGBA"
            pixels = image.convert(mode)
    except (
        EOFError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
        IndexError,
        OSError,
        StructError,
        SyntaxError,
        ValueError,
    ) as exc:
        raise ValidationError(_("Das Logo ist kein gültiges PNG- oder JPEG-Bild.")) from exc

    longest = max(pixels.size)
    if longest > _THUMBNAIL_AXIS:
        size = (
            max(1, round(pixels.width * _THUMBNAIL_AXIS / longest)),
            max(1, round(pixels.height * _THUMBNAIL_AXIS / longest)),
        )
        pixels = pixels.resize(size, Image.Resampling.LANCZOS)

    # Copy pixels, including alpha, without carrying over the source image's metadata.
    clean = Image.new(pixels.mode, pixels.size)
    clean.paste(pixels)
    with BytesIO() as output:
        clean.save(output, format="PNG")
        return output.getvalue()


def uploaded_logo_png(upload: UploadedFile) -> bytes:
    size = upload.size
    if size is not None and size > _MAX_BYTES:
        raise ValidationError(_("Das Logo darf höchstens 1 MiB groß sein."))
    return _logo_png(upload.read(_MAX_BYTES + 1))


def require_profile_administrator(
    actor: AbstractBaseUser | AnonymousUser, *, lock: bool = False
) -> None:
    if not isinstance(actor, User) or actor.pk is None or actor._state.adding:
        raise PermissionDenied
    current_actor = User.objects.select_for_update().filter(pk=actor.pk).first() if lock else actor
    if current_actor is None or "administrator" not in roles_for(current_actor):
        raise PermissionDenied


@transaction.atomic
def set_logo(actor: User | AnonymousUser, data: bytes | None) -> None:
    """Set or clear the configured club's logo after checking the current administrator role."""
    # Profile writers lock the singleton before locking the actor.
    profile = ClubProfile.objects.select_for_update().filter(pk=1, fresh_marker=False).only("pk")
    locked_profile = profile.first()
    require_profile_administrator(actor, lock=True)
    logo_png = b"" if data is None else _logo_png(data)
    if locked_profile is None:
        raise ValidationError(_("Das Vereinsprofil ist nicht eingerichtet."))
    locked_profile.logo_png = logo_png
    locked_profile.save(update_fields=["logo_png"])
