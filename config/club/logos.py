from io import BytesIO
from struct import error as StructError

from django.contrib.auth.models import AnonymousUser, User
from django.core.exceptions import PermissionDenied, ValidationError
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
            rgba = image.convert("RGBA")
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

    longest = max(rgba.size)
    if longest > _THUMBNAIL_AXIS:
        size = (
            max(1, round(rgba.width * _THUMBNAIL_AXIS / longest)),
            max(1, round(rgba.height * _THUMBNAIL_AXIS / longest)),
        )
        rgba = rgba.resize(size, Image.Resampling.LANCZOS)

    # Copy pixels, including alpha, without carrying over the source image's metadata.
    clean = Image.new("RGBA", rgba.size)
    clean.paste(rgba)
    with BytesIO() as output:
        clean.save(output, format="PNG")
        return output.getvalue()


@transaction.atomic
def set_logo(actor: User | AnonymousUser, data: bytes | None) -> None:
    """Set or clear the configured club's logo after checking the current administrator role."""
    if not isinstance(actor, User) or actor.pk is None or actor._state.adding:
        raise PermissionDenied
    current_actor = User.objects.select_for_update().filter(pk=actor.pk).first()
    if current_actor is None or "administrator" not in roles_for(current_actor):
        raise PermissionDenied

    logo_png = b"" if data is None else _logo_png(data)
    if not ClubProfile.objects.filter(pk=1, fresh_marker=False).update(logo_png=logo_png):
        raise ValidationError(_("Das Vereinsprofil ist nicht eingerichtet."))
