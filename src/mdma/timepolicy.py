"""Capture-time selection: priorities, provenance and timezone policies.

Camera wall time is preserved by default; a timezone is never inferred from
the import host. QuickTime timestamps are treated as camera wall time with
recorded uncertainty unless ``quicktime_utc`` is explicitly enabled.
``FileModifyDate`` is never used as a capture time.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from mdma.models import TimeChoice
from mdma.registry import QUICKTIME_TAGS

_DT_RE = re.compile(
    r"^(\d{4})[:-](\d{2})[:-](\d{2})[ T](\d{2}):(\d{2}):(\d{2})"
    r"(?:[.,](\d{1,9}))?"
    r"(?:\s*([+-]\d{2}):?(\d{2})|(Z))?$"
)


def parse_offset(text: str) -> str | None:
    """Validate a ``+HH:MM``/``-HH:MM`` offset string; return canonical form."""
    m = re.fullmatch(r"([+-])(\d{2}):?(\d{2})", text.strip())
    if not m:
        return None
    sign, hh, mm = m.group(1), int(m.group(2)), int(m.group(3))
    if hh > 23 or mm > 59:
        return None
    return f"{sign}{hh:02d}:{mm:02d}"


def parse_exif_datetime(raw: str) -> tuple[datetime, str | None]:
    """Parse an ExifTool datetime string.

    Returns ``(naive_or_aware_datetime, canonical_offset_or_None)``. Raises
    ``ValueError`` for impossible or unparseable values.
    """
    text = raw.strip()
    m = _DT_RE.match(text)
    if not m:
        raise ValueError(f"unparseable datetime: {raw!r}")
    year, month, day, hour, minute, second = (int(m.group(i)) for i in range(1, 7))
    micro_raw = m.group(7)
    micro = int(micro_raw.ljust(6, "0")[:6]) if micro_raw else 0
    try:
        dt = datetime(year, month, day, hour, minute, second, micro)
    except ValueError as exc:
        raise ValueError(f"impossible datetime: {raw!r} ({exc})") from exc
    offset = None
    if m.group(10) == "Z":
        # A trailing Z is an explicit UTC designator, not decoration.
        offset = "+00:00"
        dt = dt.replace(tzinfo=UTC)
    elif m.group(8) is not None:
        offset = parse_offset(f"{m.group(8)}:{m.group(9)}")
        if offset is None:
            raise ValueError(f"invalid UTC offset in {raw!r}")
        sign = 1 if offset[0] == "+" else -1
        td = timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6])) * sign
        dt = dt.replace(tzinfo=timezone(td))
    return dt, offset


class TimeResolutionError(ValueError):
    """A wall time cannot be resolved without guessing; caller falls back to
    ``_undated`` with a warning."""


def _resolve_override(override: dict) -> tuple[datetime, str | None]:
    dt, offset = parse_exif_datetime(override["taken"])
    if override.get("offset"):
        canonical = parse_offset(override["offset"])
        if canonical is None:
            raise TimeResolutionError(f"invalid override offset {override['offset']!r}")
        sign = 1 if canonical[0] == "+" else -1
        td = timedelta(hours=int(canonical[1:3]), minutes=int(canonical[4:6])) * sign
        dt = dt.replace(tzinfo=timezone(td))
        offset = canonical
    return dt, offset


def apply_time_overrides(
    rel_path: bytes, overrides: list[dict]
) -> tuple[datetime, str | None] | None:
    """Device overrides apply by filename when metadata yields nothing."""
    name = rel_path.rsplit(b"/", 1)[-1]
    try:
        name_str = os_fsdecode(name)
    except Exception:  # pragma: no cover - fsdecode rarely fails
        return None
    for override in overrides:
        if re.fullmatch(override["match"], name_str):
            return _resolve_override(override)
    return None


def os_fsdecode(value: bytes) -> str:
    return value.decode("utf-8", "surrogateescape")


def _companion_offset(tags: dict[str, str], tag: str) -> str | None:
    """Explicit EXIF offset tag accompanying a datetime tag, if any."""
    if tag == "DateTimeOriginal":
        candidate = tags.get("OffsetTimeOriginal") or tags.get("OffsetTime")
    elif tag in ("CreateDate",):
        candidate = tags.get("OffsetTimeDigitized") or tags.get("OffsetTime")
    else:
        return None
    if not candidate:
        return None
    return parse_offset(str(candidate))


def _companion_subsecond(tags: dict[str, str], tag: str) -> int | None:
    """Subsecond tag accompanying a datetime tag, as microseconds."""
    if tag == "DateTimeOriginal":
        candidate = tags.get("SubSecTimeOriginal")
    elif tag in ("CreateDate", "CreationDate"):
        candidate = tags.get("SubSecCreateDate")
    else:
        return None
    if not candidate:
        return None
    digits = re.match(r"\s*(\d{1,6})", str(candidate))
    if not digits:
        return None
    return int(digits.group(1).ljust(6, "0")[:6])


def choose_capture_time(
    tags: dict[str, str] | None,
    media_kind: str,
    priorities: list[str],
    quicktime_utc: bool,
    timezone_policy: str,
    source_timezone: str,
    rel_path: bytes,
    time_overrides: list[dict],
) -> tuple[TimeChoice | None, str | None]:
    """Choose a capture time for one media file.

    Returns ``(TimeChoice, warning)``; ``TimeChoice`` is ``None`` when the
    media is undated and must fall back to ``_undated``.
    """
    warning: str | None = None
    chosen: TimeChoice | None = None

    if tags:
        for tag in priorities:
            raw = tags.get(tag)
            if not raw:
                continue
            try:
                dt, offset = parse_exif_datetime(raw)
            except ValueError as exc:
                warning = f"{tag} present but unusable ({exc})"
                continue
            if offset is None:
                companion = _companion_offset(tags, tag)
                if companion:
                    sign = 1 if companion[0] == "+" else -1
                    td = (
                        timedelta(hours=int(companion[1:3]), minutes=int(companion[4:6]))
                        * sign
                    )
                    dt = dt.replace(tzinfo=timezone(td))
                    offset = companion
            if dt.microsecond == 0:
                subsecond = _companion_subsecond(tags, tag)
                if subsecond:
                    dt = dt.replace(microsecond=subsecond)
            uncertainty = None
            certainty = "exact" if offset else "wall"
            # QuickTime tags only carry device-dependent timezone semantics
            # in video containers; an EXIF CreateDate of a still keeps its
            # wall-time meaning without QuickTime uncertainty.
            if media_kind == "video" and tag in QUICKTIME_TAGS and not offset:
                if quicktime_utc:
                    dt = dt.replace(tzinfo=UTC)
                    offset = "+00:00"
                    certainty = "exact"
                    uncertainty = None
                else:
                    certainty = "uncertain"
                    uncertainty = "quicktime-offset-unknown"
            if not offset and timezone_policy == "convert":
                tz = ZoneInfo(source_timezone)
                naive = dt.replace(tzinfo=None)
                fold0 = naive.replace(fold=0, tzinfo=tz)
                fold1 = naive.replace(fold=1, tzinfo=tz)
                roundtrip = fold0.astimezone(UTC).astimezone(tz)
                if roundtrip.replace(tzinfo=None) != naive:
                    return None, (
                        f"nonexistent local time skipped by DST ({source_timezone}); "
                        "falling back to _undated"
                    )
                if fold0.utcoffset() != fold1.utcoffset():
                    return None, (
                        f"ambiguous local time during DST fold ({source_timezone}); "
                        "falling back to _undated"
                    )
                dt = fold0
                offset = fold0.strftime("%z")[:3] + ":" + fold0.strftime("%z")[3:]
                certainty = "exact"
            chosen = TimeChoice(
                value_iso=dt.replace(tzinfo=None).isoformat(sep=" "),
                offset=offset,
                tag=tag,
                raw=raw,
                certainty=certainty,
                uncertainty=uncertainty,
            )
            break

    if chosen is None:
        override = apply_time_overrides(rel_path, time_overrides)
        if override is not None:
            dt, offset = override
            chosen = TimeChoice(
                value_iso=dt.replace(tzinfo=None).isoformat(sep=" "),
                offset=offset,
                tag="override",
                raw="device/profile override",
                certainty="exact" if offset else "wall",
                uncertainty=None,
            )
    return chosen, warning


def render_taken(choice: TimeChoice) -> datetime:
    """Build the datetime used for template rendering.

    Naive (wall) values render exactly as recorded regardless of host
    timezone; offset-aware values render in their own offset.
    """
    dt = datetime.fromisoformat(choice.value_iso)
    if choice.offset:
        sign = 1 if choice.offset[0] == "+" else -1
        td = timedelta(hours=int(choice.offset[1:3]), minutes=int(choice.offset[4:6])) * sign
        return dt.replace(tzinfo=timezone(td))
    return dt
