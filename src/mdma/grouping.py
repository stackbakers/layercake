"""Deterministic media grouping and sidecar association.

Media files in the same directory sharing the exact original stem (matched
case-insensitively) form one group. Compound sidecars (``DSC0001.arw.xmp``)
attach to the exact media filename; plain sidecars (``DSC0001.xmp``) attach
to the unique stem group in the same directory. Known sidecars without an
unambiguous association stay visible as a fallback group under
``_sidecars/<source-key>/...`` and their unresolved association is reported.
Case-insensitive matching that yields multiple groups is ambiguous and is
never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from mdma.models import Group, Issue, SEV_WARNING
from mdma.registry import (
    MediaInfo,
    is_sidecar_extension,
    lookup_media,
    split_extension,
)


@dataclass
class Classification:
    """Refined per-entry classification produced from registry + metadata."""

    classification: str  # media | sidecar | unknown | unsupported
    media_kind: str | None = None
    note: str | None = None


@dataclass
class AssociationResult:
    groups: list[Group] = field(default_factory=list)
    fallback_sidecars: list[bytes] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)


def classify_files(files: dict[bytes, str | None]) -> dict[bytes, Classification]:
    """Classify inventoried regular files.

    ``files`` maps relative path -> ExifTool FileType or ``None`` when no
    metadata is available. The extension registry wins for known media so a
    metadata failure cannot silently exclude a known media file.
    """
    out: dict[bytes, Classification] = {}
    for rel, file_type in files.items():
        name = rel.rsplit(b"/", 1)[-1].decode("utf-8", "surrogateescape")
        media = lookup_media(name)
        if media is not None:
            out[rel] = Classification("media", media.kind)
            continue
        sidecar_ext = is_sidecar_extension(name)
        if sidecar_ext is not None:
            out[rel] = Classification("sidecar", None, sidecar_ext)
            continue
        if file_type:
            mime_like = (file_type or "").upper()
            if mime_like.startswith(("JPEG", "PNG", "TIFF", "WEBP", "GIF", "BMP", "HEIF", "AVIF")):
                out[rel] = Classification("media", "still", "extension-registry-miss")
                continue
            if mime_like in ("MP4", "MOV", "M4V", "AVI", "MKV", "M2TS", "MTS", "3GP"):
                out[rel] = Classification("media", "video", "extension-registry-miss")
                continue
            out[rel] = Classification("unsupported", None, f"file type {file_type}")
            continue
        out[rel] = Classification("unknown")
    return out


def group_media(
    classifications: dict[bytes, Classification],
    all_rel_paths: list[bytes],
) -> tuple[list[Group], list[bytes], list[Issue]]:
    """Build media groups and associate sidecars deterministically.

    Returns ``(groups, fallback_sidecar_paths, issues)``. Groups are ordered
    by their smallest member path so downstream allocation is stable.
    """
    media_files = sorted(
        (rel for rel, c in classifications.items() if c.classification == "media")
    )
    grouped: dict[tuple[bytes, str], list[bytes]] = {}
    kinds: dict[tuple[bytes, str], str] = {}
    for rel in media_files:
        if b"/" in rel:
            directory, filename = rel.rsplit(b"/", 1)
        else:
            directory, filename = b"", rel
        name = filename.decode("utf-8", "surrogateescape")
        info: MediaInfo | None = lookup_media(name)
        stem_lower = split_extension(name)[0].lower()
        key = (directory, stem_lower)
        grouped.setdefault(key, []).append(rel)
        if info is not None:
            kinds.setdefault(key, info.kind)
        elif classifications[rel].media_kind:
            kinds.setdefault(key, classifications[rel].media_kind or "still")

    group_for_member: dict[bytes, Group] = {}
    groups: list[Group] = []
    for key in sorted(grouped, key=lambda k: (k[0], k[1].encode("utf-8", "surrogateescape"))):
        members = sorted(grouped[key])
        g = Group(key=f"{key[0].decode('utf-8', 'surrogateescape')}/{key[1]}", members=members)
        g.sidecars = {}
        groups.append(g)
        for m in members:
            group_for_member[m] = g

    fallback: list[bytes] = []
    issues: list[Issue] = []
    sidecar_files = sorted(
        (rel for rel, c in classifications.items() if c.classification == "sidecar")
    )
    for rel in sidecar_files:
        if b"/" in rel:
            directory, filename = rel.rsplit(b"/", 1)
        else:
            directory, filename = b"", rel
        name = filename.decode("utf-8", "surrogateescape")
        stem, sidecar_ext = split_extension(name)
        dir_str = directory.decode("utf-8", "surrogateescape")

        # Compound form: <media-filename>.<sidecar-ext> (case-insensitive),
        # e.g. DSC0001.arw.xmp attaches to the exact file DSC0001.ARW.
        compound_matches: list[Group] = []
        for member in media_files:
            if b"/" in member:
                mdir, mfilename = member.rsplit(b"/", 1)
            else:
                mdir, mfilename = b"", member
            mname = mfilename.decode("utf-8", "surrogateescape")
            if mdir == directory and mname.lower() == stem.lower():
                g = group_for_member[member]
                if g not in compound_matches:
                    compound_matches.append(g)
        if len(compound_matches) == 1:
            compound_matches[0].sidecars[rel] = "compound"
            continue
        if len(compound_matches) > 1:
            issues.append(
                Issue(
                    severity=SEV_WARNING,
                    code="ambiguous-sidecar-association",
                    message=(
                        "compound sidecar matches multiple media files; kept under _sidecars"
                    ),
                    path=rel,
                )
            )
            fallback.append(rel)
            continue

        # Plain form: stem matches the unique stem group in this directory.
        stem_lower = stem.lower()
        candidates = [
            g
            for g in groups
            if g.key.startswith(dir_str + "/") and g.key.rsplit("/", 1)[1].lower() == stem_lower
        ]
        if len(candidates) == 1:
            candidates[0].sidecars[rel] = "plain"
            continue
        if len(candidates) > 1:
            issues.append(
                Issue(
                    severity=SEV_WARNING,
                    code="ambiguous-sidecar-association",
                    message=(
                        f"sidecar matches multiple media groups; kept under _sidecars "
                        f"({len(candidates)} candidate groups)"
                    ),
                    path=rel,
                )
            )
        else:
            issues.append(
                Issue(
                    severity=SEV_WARNING,
                    code="unresolved-sidecar-association",
                    message=(
                        f"known sidecar ({sidecar_ext}) has no unique associated media file; "
                        "kept under _sidecars"
                    ),
                    path=rel,
                )
            )
        fallback.append(rel)

    groups.sort(key=lambda g: min(g.members) if g.members else b"")
    return groups, fallback, issues
