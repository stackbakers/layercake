"""Read-only import planning.

Orchestrates inventory, classification, grouping, capture-time selection and
deterministic destination allocation into a versioned ImportPlan. Planning
never writes to the source, the target or any persistent import state.
"""

from __future__ import annotations

import hashlib
import os
import subprocess

from mdma.config import EffectiveConfig
from mdma.grouping import classify_files, group_media
from mdma.inventory import check_overlap, check_target_ancestors, scan_tree
from mdma.metadata import BatchError, find_exiftool, hash_file, probe_files
from mdma.models import (
    ROLE_FALLBACK,
    ROLE_MEDIA,
    ROLE_SIDECAR,
    SEV_ERROR,
    SEV_PENDING,
    SEV_WARNING,
    STATUS_ERROR,
    STATUS_IDENTICAL,
    STATUS_PENDING,
    STATUS_PLANNED,
    STATUS_SUFFIXED,
    ImportPlan,
    Issue,
    Mapping,
    SourceDescriptor,
)
from mdma.naming import (
    allocate_group_body,
    compile_template,
    ext_of,
    group_hash,
    render_template,
    safe_relative_path,
    split_body_ext,
    stem_of,
)
from mdma.timepolicy import choose_capture_time, render_taken


def _detect_filesystem_uuid(root: str) -> str | None:
    """Best-effort filesystem UUID via findmnt/lsblk; None when unavailable."""
    for cmd in (
        ["findmnt", "-no", "UUID", "--target", root],
        ["lsblk", "-no", "UUID", "-d", root],
    ):
        try:
            proc = subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0:
            uuid = proc.stdout.decode("utf-8", "replace").strip()
            if uuid and uuid.lower() != "none":
                return uuid
    return None


def build_source_descriptor(root: bytes) -> SourceDescriptor:
    """Stable source key: filesystem UUID when available, else root identity."""
    root_str = root.decode("utf-8", "surrogateescape")
    uuid = _detect_filesystem_uuid(root_str)
    if uuid:
        source_key = hashlib.sha256(f"uuid:{uuid}".encode()).hexdigest()[:16]
        return SourceDescriptor(
            root=root,
            identity_method="filesystem-uuid",
            filesystem_uuid=uuid,
            source_key=source_key,
        )
    source_key = hashlib.sha256(b"root:" + root).hexdigest()[:16]
    return SourceDescriptor(
        root=root,
        identity_method="root-path",
        filesystem_uuid=None,
        source_key=source_key,
    )


def _hash_target_file(target_root: bytes, rel: bytes) -> str | None:
    """Hash an existing local target file; None when absent or unreadable."""
    full = target_root + b"/" + rel
    try:
        if os.path.islink(full) or not os.path.isfile(full):
            return None
        return hash_file(full)
    except OSError:
        return None


def _destination_symlink_component(target_root: bytes, dest_rel: bytes) -> bool:
    """True when any existing component of the destination path is a symlink."""
    if not os.path.isdir(target_root):
        return False
    probe = target_root
    for part in dest_rel.split(b"/"):
        probe = probe + b"/" + part
        if os.path.islink(probe):
            return True
    return False


def plan_import(source_root: bytes, cfg: EffectiveConfig) -> ImportPlan:
    """Produce a complete read-only plan. Raises ValueError on unsafe inputs."""
    source_resolved = os.path.realpath(os.fsdecode(source_root)).encode(
        "utf-8", "surrogateescape"
    )
    target_root = os.fsencode(cfg.target.root) if cfg.target.root else b""

    issues: list[Issue] = []
    if target_root:
        target_resolved = os.path.realpath(os.fsdecode(target_root)).encode(
            "utf-8", "surrogateescape"
        )
        check_overlap(source_resolved, target_resolved)
        ancestor_issues = check_target_ancestors(os.fsencode(cfg.target.root))
        if any(i.code == "unsafe-target-symlink" for i in ancestor_issues):
            raise ValueError(
                "target path contains a symlink component; refusing to plan into it"
            )
        issues.extend(ancestor_issues)

    descriptor = build_source_descriptor(source_resolved)
    inv = scan_tree(source_resolved, cfg.exclude_globs)
    issues.extend(inv.issues)

    files = [e for e in inv.entries if e.classification == "file"]

    # --- metadata pass (read-only, bounded batches) ----------------------
    exiftool = find_exiftool()
    file_types: dict[bytes, str | None] = {e.rel_path: None for e in files}
    tag_maps: dict[bytes, dict] = {}
    paths = [source_resolved + b"/" + e.rel_path for e in files]
    rel_of = {source_resolved + b"/" + e.rel_path: e.rel_path for e in files}
    if exiftool is None:
        issues.append(
            Issue(
                severity=SEV_WARNING,
                code="exiftool-unavailable",
                message=(
                    "ExifTool is not installed; classification falls back to the "
                    "extension registry and no capture times are read"
                ),
            )
        )
    elif paths:
        try:
            probes = probe_files(exiftool, paths, cfg.batch_files, cfg.timeout_seconds)
        except BatchError as exc:
            issues.append(
                Issue(severity=SEV_WARNING, code="exiftool-batch-error", message=exc.message)
            )
            probes = {}
        for full, meta in probes.items():
            rel = rel_of[full]
            if meta.error:
                issues.append(
                    Issue(
                        severity=SEV_WARNING,
                        code="exiftool-file-error",
                        message=meta.error,
                        path=rel,
                    )
                )
                file_types[rel] = None
                continue
            file_types[rel] = meta.tags.get("FileType")
            tag_maps[rel] = meta.tags

    classifications = classify_files(file_types)
    for entry in files:
        refined = classifications[entry.rel_path]
        entry.classification = refined.classification
        entry.media_kind = refined.media_kind
        if refined.note:
            entry.note = refined.note

    groups, fallback_sidecars, assoc_issues = group_media(
        classifications, [e.rel_path for e in inv.entries]
    )
    issues.extend(assoc_issues)

    # --- capture times ----------------------------------------------------
    for group in groups:
        order = sorted(group.members)
        raws = [m for m in order if classifications[m].media_kind == "raw"]
        stills = [m for m in order if classifications[m].media_kind == "still"]
        videos = [m for m in order if classifications[m].media_kind == "video"]
        choices: dict[bytes, object] = {}
        base_choice = None
        for candidate in (*raws, *stills, *videos):
            kind = classifications[candidate].media_kind
            priority = cfg.video_priority if kind == "video" else cfg.photo_priority
            choice, warning = choose_capture_time(
                tag_maps.get(candidate),
                classifications[candidate].media_kind or "still",
                priority,
                cfg.quicktime_utc,
                cfg.timezone_policy,
                cfg.source_timezone,
                candidate,
                cfg.time_overrides,
            )
            choices[candidate] = choice
            if warning and not group.time_warning:
                group.time_warning = warning
            if choice is not None and base_choice is None:
                base_choice = choice
        for member in videos:
            if member in choices:
                continue
            choice, warning = choose_capture_time(
                tag_maps.get(member),
                "video",
                cfg.video_priority,
                cfg.quicktime_utc,
                cfg.timezone_policy,
                cfg.source_timezone,
                member,
                cfg.time_overrides,
            )
            choices[member] = choice
            if warning and not group.time_warning:
                group.time_warning = warning
        if base_choice is not None:
            for other in choices.values():
                if other is not None and other.value_iso != base_choice.value_iso:
                    group.time_warning = group.time_warning or (
                        "conflicting group timestamps; recorded choice uses "
                        f"{base_choice.tag}"
                    )
                    break
            group.base_time = base_choice
        else:
            group.undated = True
            issues.append(
                Issue(
                    severity=SEV_WARNING,
                    code="time-unresolved",
                    message=group.time_warning
                    or "no usable configured capture-time field",
                    path=group.members[0],
                )
            )

    # --- destination allocation -------------------------------------------
    tokens = compile_template(cfg.template)
    target_available = (
        bool(target_root) and cfg.target.kind == "local" and os.path.isdir(target_root)
    )
    selected_rels = {
        e.rel_path
        for e in inv.entries
        if e.classification in ("media", "sidecar")
    }
    full_of = {e.rel_path: source_resolved + b"/" + e.rel_path for e in inv.entries}

    member_hashes: dict[bytes, str | None] = {}
    entries_by_rel = {e.rel_path: e for e in inv.entries}
    for rel in sorted(selected_rels):
        try:
            digest = hash_file(full_of[rel])
        except OSError as exc:
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="unreadable-media",
                    message=f"selected file cannot be read for hashing: {exc.strerror}",
                    path=rel,
                )
            )
            member_hashes[rel] = None
            continue
        member_hashes[rel] = digest
        # Persist the computed source hash in the plan (design: entry
        # records the source hash when computed).
        if rel in entries_by_rel:
            entries_by_rel[rel].sha256 = digest

    mappings: list[Mapping] = []
    taken_bodies: set[bytes] = set()

    def undated_dest(rel: bytes) -> bytes:
        return safe_relative_path(
            f"_undated/{descriptor.source_key}/{rel.decode('utf-8', 'surrogateescape')}"
        )

    def fallback_dest(rel: bytes) -> bytes:
        return safe_relative_path(
            f"_sidecars/{descriptor.source_key}/{rel.decode('utf-8', 'surrogateescape')}"
        )

    def check_target_state(dest: bytes, source_hash: str | None) -> str:
        if not target_available:
            return STATUS_PENDING
        existing_hash = _hash_target_file(target_root, dest)
        if existing_hash is None:
            return STATUS_PLANNED
        if source_hash is not None and existing_hash == source_hash:
            return STATUS_IDENTICAL
        return STATUS_SUFFIXED

    def check_symlink(dest: bytes, source: bytes, status: str) -> str:
        if _destination_symlink_component(target_root, dest):
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="destination-symlink",
                    message="destination path contains an existing symlink",
                    path=source,
                )
            )
            return STATUS_ERROR
        return status

    for group in sorted(groups, key=lambda g: min(g.members)):
        primary = sorted(group.members)[0]
        ghash = group_hash(group.members, member_hashes)
        group.group_hash = ghash
        time_warnings = [group.time_warning] if group.time_warning else []

        if group.undated:
            group.dest_status = STATUS_PLANNED
            for member in sorted(group.members):
                dest = undated_dest(member)
                status = check_target_state(dest, member_hashes.get(member))
                if status == STATUS_SUFFIXED:
                    issues.append(
                        Issue(
                            severity=SEV_WARNING,
                            code="name-conflict-distinct-content",
                            message="undated destination exists with different content",
                            path=member,
                        )
                    )
                status = check_symlink(dest, member, status)
                mappings.append(
                    Mapping(
                        member,
                        dest,
                        group.key,
                        ROLE_FALLBACK,
                        status,
                        warnings=["no usable capture time; placed under _undated"],
                    )
                )
        else:
            taken = render_taken(group.base_time)
            # Render every member's template form first: allocation must
            # keep every member path free at the observed target, not just
            # the primary's.
            member_ext_chains: dict[bytes, bytes] = {}
            for member in sorted(group.members):
                name = member.rsplit(b"/", 1)[-1].decode("utf-8", "surrogateescape")
                member_rendered = render_template(
                    tokens,
                    taken,
                    stem_of(name),
                    ext_of(name),
                    descriptor.source_key,
                    member_hashes.get(member),
                )
                member_base = safe_relative_path(member_rendered)
                _mbody, m_ext_chain = split_body_ext(member_base)
                member_ext_chains[member] = m_ext_chain
            primary = sorted(group.members)[0]
            primary_name = primary.rsplit(b"/", 1)[-1].decode("utf-8", "surrogateescape")
            rendered = render_template(
                tokens,
                taken,
                stem_of(primary_name),
                ext_of(primary_name),
                descriptor.source_key,
                member_hashes.get(primary),
            )
            base_rel = safe_relative_path(rendered)
            body, ext_chain = split_body_ext(base_rel)

            def body_occupied_at_target(
                candidate_body: bytes,
                chains: list[bytes],
                *,
                group_members=group.members,
                member_chains=member_ext_chains,
                _hash_target_file=_hash_target_file,
                target_root=target_root,
            ) -> bool:
                """True when any member path at this body collides with
                different content already present at the target."""
                if not target_available:
                    return False
                for member in group_members:
                    dest = candidate_body + member_chains[member]
                    existing = _hash_target_file(target_root, dest)
                    if existing is None:
                        continue
                    if existing != member_hashes.get(member):
                        return True
                return False

            occupied: set[bytes] = set()
            if body_occupied_at_target(body, [ext_chain]):
                occupied.add(body)
            try:
                final_body, suffixed = allocate_group_body(
                    body,
                    list(member_ext_chains.values()),
                    occupied,
                    taken_bodies,
                    ghash,
                    body_occupied_at_target,
                )
            except ValueError as exc:
                issues.append(
                    Issue(severity=SEV_ERROR, code="allocation-exhausted", message=str(exc))
                )
                group.dest_status = STATUS_ERROR
                for member in sorted(group.members):
                    mappings.append(
                        Mapping(member, None, group.key, ROLE_MEDIA, STATUS_ERROR, [str(exc)])
                    )
                continue
            if suffixed:
                issues.append(
                    Issue(
                        severity=SEV_WARNING,
                        code="name-conflict-distinct-content",
                        message=(
                            "destination name already exists with different content; "
                            "a deterministic group suffix was allocated"
                        ),
                        path=primary,
                    )
                )
            group.dest_body = final_body
            group.dest_ext = ext_chain.decode("utf-8", "surrogateescape").lstrip(".")
            group.dest_status = STATUS_SUFFIXED if suffixed else STATUS_PLANNED
            taken_bodies.add(final_body)

            for member in sorted(group.members):
                member_dest = final_body + member_ext_chains[member]
                status = check_target_state(member_dest, member_hashes.get(member))
                if suffixed and status == STATUS_PLANNED:
                    status = STATUS_SUFFIXED
                status = check_symlink(member_dest, member, status)
                mappings.append(
                    Mapping(
                        member,
                        member_dest,
                        group.key,
                        ROLE_MEDIA,
                        status,
                        warnings=list(time_warnings),
                    )
                )

        for sidecar_rel in sorted(group.sidecars):
            kind, associated = group.sidecars[sidecar_rel]
            sidecar_name = sidecar_rel.rsplit(b"/", 1)[-1].decode("utf-8", "surrogateescape")
            sidecar_ext = sidecar_name.rsplit(".", 1)[-1].lower()
            if group.undated:
                dest = undated_dest(sidecar_rel)
            elif kind == "compound" and associated is not None:
                # Preserve the compound form of the *associated* media file:
                # IMG.JPG.xmp stays <body>.jpg.xmp even when the group's
                # primary member is a different format.
                associated_name = associated.rsplit(b"/", 1)[-1].decode(
                    "utf-8", "surrogateescape"
                )
                associated_ext = ext_of(associated_name)
                dest = (
                    group.dest_body
                    + b"."
                    + associated_ext.encode()
                    + b"."
                    + sidecar_ext.encode()
                )
            else:
                dest = group.dest_body + b"." + sidecar_ext.encode()
            status = check_target_state(dest, member_hashes.get(sidecar_rel))
            status = check_symlink(dest, sidecar_rel, status)
            mappings.append(Mapping(sidecar_rel, dest, group.key, ROLE_SIDECAR, status))

    for rel in sorted(fallback_sidecars):
        dest = fallback_dest(rel)
        status = check_target_state(dest, member_hashes.get(rel))
        status = check_symlink(dest, rel, status)
        issues.append(
            Issue(
                severity=SEV_WARNING,
                code="sidecar-fallback",
                message="associated under _sidecars because its media association is unresolved",
                path=rel,
            )
        )
        mappings.append(Mapping(rel, dest, None, ROLE_FALLBACK, status))

    mappings = _resolve_in_plan_collisions(mappings, issues)
    mappings.sort(key=lambda m: m.source_rel)

    for backend in cfg.unresolved_backends():
        issues.append(
            Issue(
                severity=SEV_PENDING,
                code="backend-unavailable",
                message=(
                    f"target kind {backend!r} has no backend in this change; "
                    "target-dependent checks are pending, not passed"
                ),
            )
        )
    if cfg.target.kind == "local" and not target_available:
        issues.append(
            Issue(
                severity=SEV_PENDING,
                code="target-uninitialized",
                message=(
                    "target root does not exist yet; initialization is pending "
                    "and nothing was created"
                ),
            )
        )

    return ImportPlan(
        effective_configuration=cfg.resolved(),
        source=descriptor,
        complete=inv.complete,
        entries=inv.entries,
        groups=groups,
        mappings=mappings,
        issues=issues,
    )


def _resolve_in_plan_collisions(mappings: list[Mapping], issues: list[Issue]) -> list[Mapping]:
    """Deterministically split duplicate in-plan destinations between mappings.

    Group media bodies are unique by allocation; this pass protects sidecar,
    undated and fallback mappings (e.g. case-variant sidecar names) with a
    12-character digest of the source path.
    """
    claimed: dict[bytes, Mapping] = {}
    for mapping in sorted(mappings, key=lambda m: m.source_rel):
        if mapping.dest_rel is None:
            continue
        owner = claimed.get(mapping.dest_rel)
        if owner is None:
            claimed[mapping.dest_rel] = mapping
            continue
        digest = hashlib.sha256(mapping.source_rel).hexdigest()[:12]
        slash = mapping.dest_rel.rfind(b"/")
        head, tail = mapping.dest_rel[: slash + 1], mapping.dest_rel[slash + 1 :]
        dot = tail.find(b".")
        if dot <= 0:
            new_tail = tail + b"_" + digest.encode("ascii")
        else:
            new_tail = tail[:dot] + b"_" + digest.encode("ascii") + tail[dot:]
        mapping.dest_rel = head + new_tail
        mapping.status = STATUS_SUFFIXED
        issues.append(
            Issue(
                severity=SEV_WARNING,
                code="in-plan-name-collision",
                message=(
                    "two selected files resolve to one destination; "
                    "suffix allocated deterministically"
                ),
                path=mapping.source_rel,
            )
        )
        claimed[mapping.dest_rel] = mapping
    return mappings
