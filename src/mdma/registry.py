"""Versioned media extension registry and sidecar rules.

The registry is intentionally explicit and version-controlled. Additional
image/video types may be recognized through ExifTool MIME/type results, but a
known extension never loses its classification because metadata parsing
failed.
"""

from __future__ import annotations

from dataclasses import dataclass

# kind: raw | still | video
MEDIA_EXTENSIONS: dict[str, str] = {
    "arw": "raw",
    "dng": "raw",
    "nef": "raw",
    "cr2": "raw",
    "cr3": "raw",
    "raf": "raw",
    "rw2": "raw",
    "orf": "raw",
    "pef": "raw",
    "srw": "raw",
    "jpg": "still",
    "jpeg": "still",
    "tif": "still",
    "tiff": "still",
    "png": "still",
    "heif": "still",
    "heic": "still",
    "avif": "still",
    "webp": "still",
    "gif": "still",
    "bmp": "still",
    "mp4": "video",
    "mov": "video",
    "m4v": "video",
    "mts": "video",
    "m2ts": "video",
    "avi": "video",
    "mkv": "video",
}

# Known sidecar extensions. Arbitrary XML is deliberately NOT a sidecar:
# camera-specific XML rules are only added with fixture-backed evidence.
SIDECAR_EXTENSIONS: frozenset[str] = frozenset({"xmp", "srt", "thm", "scr"})

# QuickTime tags whose timezone semantics are device dependent.
QUICKTIME_TAGS: frozenset[str] = frozenset({"MediaCreateDate", "CreationDate", "CreateDate"})


def split_extension(filename: str) -> tuple[str, str]:
    """Split ``filename`` at the final dot only.

    Returns ``(stem, ext_without_dot_lowercase)``. A leading dot (hidden file
    with no other dot) yields an empty extension.
    """
    dot = filename.rfind(".")
    if dot <= 0:
        return filename, ""
    return filename[:dot], filename[dot + 1 :].lower()


@dataclass(frozen=True)
class MediaInfo:
    kind: str
    ext: str


def lookup_media(filename: str) -> MediaInfo | None:
    """Return media info when the filename has a known media extension."""
    stem, ext = split_extension(filename)
    if ext and stem:
        kind = MEDIA_EXTENSIONS.get(ext)
        if kind is not None:
            return MediaInfo(kind=kind, ext=ext)
    return None


def is_sidecar_extension(filename: str) -> str | None:
    """Return the known sidecar extension of ``filename`` or ``None``."""
    stem, ext = split_extension(filename)
    if ext and stem and ext in SIDECAR_EXTENSIONS:
        return ext
    return None


def compound_sidecar_name(media_filename: str, sidecar_ext: str) -> str:
    """Compound form: media filename plus the sidecar extension.

    ``DSC0001.ARW`` + ``xmp`` -> ``DSC0001.arw.xmp`` (comparison is
    case-insensitive against the actual file name).
    """
    return f"{media_filename}.{sidecar_ext}"
