"""Проверка полей личного профиля до записи в PostgreSQL."""
from __future__ import annotations

import base64
import io
import unicodedata

from PIL import Image

from .errors import validation

MAX_AVATAR_BYTES = 128 * 1024
MAX_ENCODED_LENGTH = ((MAX_AVATAR_BYTES + 2) // 3) * 4


def validate_avatar(value: str) -> None:
    message = "Передайте квадратный JPEG 256 × 256 до 128 КиБ в формате base64."
    if not isinstance(value, str) or len(value) > MAX_ENCODED_LENGTH:
        raise validation(message)
    try:
        raw = base64.b64decode(value, validate=True)
        if len(raw) > MAX_AVATAR_BYTES or base64.b64encode(raw).decode("ascii") != value:
            raise validation(message)
        if not raw.endswith(b"\xff\xd9"):
            raise validation(message)
        with Image.open(io.BytesIO(raw), formats=["JPEG"]) as image:
            if image.size != (256, 256):
                raise validation(message)
            image.load()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
        raise validation(message) from None


def validate_profile(body: dict) -> dict:
    if not body or body.keys() - {"display_name", "avatar_jpeg_base64"}:
        raise validation("Укажите ник или фото профиля.")
    changes = body.copy()
    name = body.get("display_name")
    if name is not None:
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise validation("Ник должен содержать от 1 до 40 символов.")
        name = name.strip()
        if any(unicodedata.category(char) in {"Cc", "Cs", "Zl", "Zp"} for char in name):
            raise validation("Введите ник в одну строку без управляющих символов.")
        changes["display_name"] = name
    if body.get("avatar_jpeg_base64") is not None:
        validate_avatar(body["avatar_jpeg_base64"])
    return changes
