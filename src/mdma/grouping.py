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

from mdma.models import SEV_WARNING, Group, Issue
from mdma.registry import (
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


def _split_dir_name(rel: bytes) -> tuple[bytes, bytes]:
    if b"/" in rel:
        return rel.rsplit(b"/", 1)
    return b"", rel


def _group_key(directory: bytes, stem: str) -> str:
    """JSON-safe, deterministic group key (never embeds raw path text)."""
    import hashlib

    digest = hashlib.sha256(directory + b"\x00" + stem.encode("utf-8", "surrogateescape"))
    return "g" + digest.hexdigest()[:16]


def group_media(
    classifications: dict[bytes, Classification],
    all_rel_paths: list[bytes],
) -> tuple[list[Group], list[bytes], list[Issue]]:
    """Build media groups and associate sidecars deterministically.

    Groups unite same-directory media sharing the *exact* original stem.
    Compound sidecars attach to the exact media filename in the same
    directory; plain sidecars attach to the unique same-directory stem group
    matched case-insensitively. Case-insensitive matching that yields
    multiple candidates is ambiguous and never guessed; such sidecars stay
    separately preserved under ``_sidecars``. Returns ``(groups,
    fallback_sidecar_paths, issues)`` ordered by smallest member path.
    """
    media_files = sorted(
        (rel for rel, c in classifications.items() if c.classification == "media")
    )
    grouped: dict[tuple[bytes, str], list[bytes]] = {}
    for rel in media_files:
        directory, filename = _split_dir_name(rel)
        name = filename.decode("utf-8", "surrogateescape")
        stem = split_extension(name)[0]  # exact stem, case preserved
        grouped.setdefault((directory, stem), []).append(rel)

    group_for_member: dict[bytes, Group] = {}
    groups: list[Group] = []
    for (directory, stem) in sorted(
        grouped, key=lambda k: (k[0], k[1].encode("utf-8", "surrogateescape"))
    ):
        members = sorted(grouped[(directory, stem)])
        g = Group(
            key=_group_key(directory, stem),
            members=members,
            label=directory + b"/" + stem.encode("utf-8", "surrogateescape"),
        )
        groups.append(g)
        for m in members:
            group_for_member[m] = g

    fallback: list[bytes] = []
    issues: list[Issue] = []
    sidecar_files = sorted(
        (rel for rel, c in classifications.items() if c.classification == "sidecar")
    )
    for rel in sidecar_files:
        directory, filename = _split_dir_name(rel)
        name = filename.decode("utf-8", "surrogateescape")
        stem, sidecar_ext = split_extension(name)

        # Compound form: <media-filename>.<sidecar-ext>, matched
        # case-insensitively against the exact media filename in the same
        # directory, e.g. DSC0001.arw.xmp attaches to DSC0001.ARW.
        compound_members = [
            member
            for member in media_files
            if _split_dir_name(member)[0] == directory
            and _split_dir_name(member)[1].decode("utf-8", "surrogateescape").lower()
            == stem.lower()
        ]
        if len(compound_members) == 1:
            group_for_member[compound_members[0]].sidecars[rel] = ("compound", compound_members[0])
            continue
        if len(compound_members) > 1:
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

        # Plain form: unique stem group in the SAME directory (exact parent
        # directory equality), matched case-insensitively.
        stem_lower = stem.lower()
        candidates = [
            g
            for g in groups
            if _split_dir_name(g.label)[0] == directory
            and _split_dir_name(g.label)[1].decode("utf-8", "surrogateescape").lower()
            == stem_lower
        ]
        if len(candidates) == 1:
            candidates[0].sidecars[rel] = ("plain", None)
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
