from django.core.exceptions import ValidationError

MAX_PHOTO_BYTES = 2 * 1024 * 1024
ALLOWED_PHOTO_FORMATS = {"JPEG", "PNG", "WEBP"}


def validate_profile_photo(file):
    from PIL import Image

    if file.size > MAX_PHOTO_BYTES:
        raise ValidationError("Photo must be 2 MB or smaller.")
    try:
        file.seek(0)
        with Image.open(file) as img:
            fmt = img.format
            img.verify()
    except Exception as exc:
        raise ValidationError("Upload a valid image file.") from exc
    finally:
        file.seek(0)
    if fmt not in ALLOWED_PHOTO_FORMATS:
        raise ValidationError("Only JPEG, PNG or WebP images are allowed.")
