"""Read-only import planning.

Orchestrates inventory, classification, grouping, capture-time selection and
deterministic destination allocation into a versioned ImportPlan. Planning
never writes to the source, the target or any persistent import state.
"""

from __future__ import annotations

import errno
import hashlib
import os
import stat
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
    check_path_limits,
    compile_template,
    ext_of,
    group_hash,
    group_suffixes,
    render_template,
    safe_relative_path,
    source_suffix_candidates,
    split_body_ext,
    stem_of,
    strip_final_ext,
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


TARGET_MISSING = "missing"
TARGET_IDENTICAL = "identical"
TARGET_DIFFERENT = "different"
TARGET_DIRECTORY = "directory"
TARGET_SYMLINK = "symlink"
TARGET_UNREADABLE = "unreadable"
TARGET_INVALID = "invalid"  # cannot exist on this filesystem (e.g. ENAMETOOLONG)


def _target_state(target_root: bytes, rel: bytes, source_hash: str | None) -> str:
    """Classify the observed target entry at ``rel``.

    ``missing``, ``identical`` (same content as the source), ``different``
    (existing file with other content), ``directory`` (a directory can never
    be a writable file target), ``symlink``, ``unreadable`` (existence
    known, content not verifiable) and ``invalid`` (the path cannot exist on
    this filesystem, e.g. an over-long component) are kept strictly apart.
    """
    full = target_root + b"/" + rel
    try:
        st = os.lstat(full)
    except FileNotFoundError:
        return TARGET_MISSING
    except OSError as exc:
        if exc.errno in (errno.ENAMETOOLONG, errno.EINVAL):
            return TARGET_INVALID
        return TARGET_UNREADABLE
    if stat.S_ISDIR(st.st_mode):
        return TARGET_DIRECTORY
    if stat.S_ISLNK(st.st_mode):
        return TARGET_SYMLINK
    if not stat.S_ISREG(st.st_mode):
        return TARGET_UNREADABLE
    try:
        digest = hash_file(full)
    except OSError:
        return TARGET_UNREADABLE
    if source_hash and digest == source_hash:
        return TARGET_IDENTICAL
    return TARGET_DIFFERENT


def _target_blocks_allocation(state: str) -> bool:
    """States that make a candidate destination unusable for allocation.

    ``invalid`` is not blocking: such a path can never exist, and the
    final path validation rejects it explicitly at mapping time.
    """
    return state in (
        TARGET_DIFFERENT,
        TARGET_DIRECTORY,
        TARGET_SYMLINK,
        TARGET_UNREADABLE,
    )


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


def plan_import(source_root: bytes, cfg: EffectiveConfig, phase_callback=None) -> ImportPlan:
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
    if phase_callback:
        phase_callback('source_hashing')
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

    def check_target_state(dest: bytes, source: bytes, source_hash: str | None) -> str:
        """Map the observed target state of a destination to a status.

        ``missing`` -> planned, ``identical`` -> identical-exists,
        ``different`` -> collision-suffixed, ``directory`` -> explicit
        error, ``symlink`` -> explicit error, ``unreadable`` -> the check
        stays pending instead of silently claiming a free destination.
        """
        if not target_available:
            return STATUS_PENDING
        state = _target_state(target_root, dest, source_hash)
        if state in (TARGET_MISSING, TARGET_INVALID):
            # ``invalid`` paths cannot exist; the final path validation
            # rejects them explicitly.
            return STATUS_PLANNED
        if state == TARGET_IDENTICAL:
            return STATUS_IDENTICAL
        if state == TARGET_DIRECTORY:
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="destination-is-directory",
                    message="destination path exists as a directory; it can never be written",
                    path=source,
                )
            )
            return STATUS_ERROR
        if state == TARGET_SYMLINK:
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="destination-symlink",
                    message="destination path contains an existing symlink",
                    path=source,
                )
            )
            return STATUS_ERROR
        if state == TARGET_UNREADABLE:
            issues.append(
                Issue(
                    severity=SEV_PENDING,
                    code="target-state-unreadable",
                    message="destination exists but its content cannot be verified",
                    path=source,
                )
            )
            return STATUS_PENDING
        return STATUS_SUFFIXED

    def resolve_standalone_conflict(
        dest: bytes, source: bytes, source_hash: str | None
    ) -> tuple[bytes, str]:
        """Give a stand-alone selected file (undated media, fallback or
        attached sidecar) a conflict-free destination.

        When the destination is occupied by different content, a
        deterministic per-source digest suffix (12 characters, extendable)
        is inserted before the final extension chain. Identical content
        keeps the destination.
        """
        if not target_available:
            return dest, STATUS_PENDING
        state = _target_state(target_root, dest, source_hash)
        if state in (TARGET_MISSING, TARGET_INVALID):
            return dest, STATUS_PLANNED
        if state == TARGET_IDENTICAL:
            return dest, STATUS_IDENTICAL
        if state in (TARGET_SYMLINK, TARGET_UNREADABLE):
            # Reuse the shared mapping-state logic (emits the explicit
            # issue for each case).
            return dest, check_target_state(dest, source, source_hash)
        # TARGET_DIFFERENT and TARGET_DIRECTORY both need a new name: the
        # existing entry can never equal the planned content.
        if _destination_symlink_component(target_root, dest):
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="destination-symlink",
                    message="destination path contains an existing symlink",
                    path=source,
                )
            )
            return dest, STATUS_ERROR
        body, ext_chain = split_body_ext(dest)
        saw_symlink = False
        for suffix in source_suffix_candidates(source):
            candidate = body + suffix + ext_chain
            try:
                check_path_limits(candidate)
            except ValueError as exc:
                issues.append(
                    Issue(
                        severity=SEV_ERROR,
                        code="destination-path-invalid",
                        message=str(exc),
                        path=source,
                    )
                )
                return dest, STATUS_ERROR
            if _destination_symlink_component(target_root, candidate):
                saw_symlink = True
                continue
            state = _target_state(target_root, candidate, source_hash)
            if state == TARGET_MISSING:
                issues.append(
                    Issue(
                        severity=SEV_WARNING,
                        code="name-conflict-distinct-content",
                        message=(
                            "destination is already occupied by different content "
                            "or a directory; a deterministic source suffix was allocated"
                        ),
                        path=source,
                    )
                )
                return candidate, STATUS_SUFFIXED
            if state == TARGET_IDENTICAL:
                return candidate, STATUS_IDENTICAL
        issues.append(
            Issue(
                severity=SEV_ERROR,
                code="destination-symlink" if saw_symlink else "allocation-exhausted",
                message=(
                    "destination path contains an existing symlink"
                    if saw_symlink
                    else "no conflict-free destination could be allocated for this file"
                ),
                path=source,
            )
        )
        return dest, STATUS_ERROR

    def finalize(dest: bytes | None, source: bytes, status: str) -> tuple[bytes | None, str]:
        """Validate the final destination path (P2: suffix/sidecar forms may
        exceed path limits even when the base render was valid).

        Error mappings carry no destination.
        """
        if status == STATUS_ERROR:
            return None, STATUS_ERROR
        if dest is None:
            return None, status
        try:
            check_path_limits(dest)
        except ValueError as exc:
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="destination-path-invalid",
                    message=str(exc),
                    path=source,
                )
            )
            return None, STATUS_ERROR
        return dest, status

    def check_symlink(
        dest: bytes | None, source: bytes, status: str
    ) -> tuple[bytes | None, str]:
        """Flag an existing symlink component in the destination path.

        Error mappings carry no destination, so a rejected mapping can never
        look plannable.
        """
        if dest is None:
            return None, status
        if _destination_symlink_component(target_root, dest):
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code="destination-symlink",
                    message="destination path contains an existing symlink",
                    path=source,
                )
            )
            return None, STATUS_ERROR
        return dest, status

    def sidecar_ext_bytes(sidecar_rel: bytes) -> bytes:
        name = sidecar_rel.rsplit(b"/", 1)[-1].decode("utf-8", "surrogateescape")
        return name.rsplit(".", 1)[-1].lower().encode()

    for group in sorted(groups, key=lambda g: min(g.members)):
        primary = sorted(group.members)[0]
        ghash = group_hash(group.members, member_hashes)
        group.group_hash = ghash
        time_warnings = [group.time_warning] if group.time_warning else []

        if group.undated:
            # Undated groups resolve collisions at group level so members
            # and sidecars keep one shared suffix and their naming
            # relationship (IMG.ARW + IMG.ARW.xmp stay related).
            member_body_chain: dict[bytes, tuple[bytes, bytes]] = {}
            for member in sorted(group.members):
                member_body_chain[member] = split_body_ext(undated_dest(member))
            primary = sorted(group.members)[0]
            undated_group_sidecars = tuple(sorted(group.sidecars.items()))

            def undated_forms(
                suffix: bytes,
                *,
                body_chain=member_body_chain,
                sidecars=undated_group_sidecars,
                primary_member=primary,
                hashes=member_hashes,
            ) -> list[tuple[bytes, bytes, str | None]]:
                forms: list[tuple[bytes, bytes, str | None]] = [
                    (body + suffix + chain, member, hashes.get(member))
                    for member, (body, chain) in sorted(body_chain.items())
                ]
                for rel, (kind, assoc) in sidecars:
                    ext = sidecar_ext_bytes(rel)
                    if kind == "compound" and assoc is not None:
                        a_body, a_chain = body_chain[assoc]
                        dest = a_body + suffix + a_chain + b"." + ext
                    else:
                        p_body, p_chain = body_chain[primary_member]
                        dest = p_body + suffix + strip_final_ext(p_chain) + b"." + ext
                    forms.append((dest, rel, hashes.get(rel)))
                return forms

            chosen_suffix: bytes | None = None
            chosen_forms: list[tuple[bytes, bytes, str | None]] = []
            saw_symlink = False
            path_error: str | None = None
            if target_available:
                for suffix in group_suffixes(ghash):
                    forms = undated_forms(suffix)
                    try:
                        for dest, _source, _hash in forms:
                            check_path_limits(dest)
                    except ValueError as exc:
                        path_error = str(exc)
                        continue
                    if any(
                        _destination_symlink_component(target_root, dest)
                        for dest, _source, _hash in forms
                    ):
                        saw_symlink = True
                        continue
                    blocked = False
                    for dest, _source, source_hash in forms:
                        state = _target_state(target_root, dest, source_hash)
                        if _target_blocks_allocation(state):
                            blocked = True
                            break
                    if blocked:
                        continue
                    chosen_suffix, chosen_forms = suffix, forms
                    break
            else:
                chosen_suffix, chosen_forms = b"", undated_forms(b"")

            if chosen_suffix is None:
                issues.append(
                    Issue(
                        severity=SEV_ERROR,
                        code="destination-symlink" if saw_symlink else "allocation-exhausted",
                        message=(
                            "destination path contains an existing symlink"
                            if saw_symlink
                            else path_error
                            or "no conflict-free destination could be allocated for this group"
                        ),
                        path=primary,
                    )
                )
                group.dest_status = STATUS_ERROR
                for member in sorted(group.members) + sorted(group.sidecars):
                    mappings.append(
                        Mapping(member, None, group.key, ROLE_FALLBACK, STATUS_ERROR)
                    )
                continue

            if chosen_suffix:
                issues.append(
                    Issue(
                        severity=SEV_WARNING,
                        code="name-conflict-distinct-content",
                        message=(
                            "undated destination is already occupied; a deterministic "
                            "group suffix was allocated for all members and sidecars"
                        ),
                        path=primary,
                    )
                )
                group.dest_status = STATUS_SUFFIXED
            else:
                group.dest_status = STATUS_PLANNED
            for dest, source, source_hash in chosen_forms:
                if chosen_suffix:
                    status = STATUS_SUFFIXED
                else:
                    status = check_target_state(dest, source, source_hash)
                dest, status = finalize(dest, source, status)
                if status != STATUS_ERROR:
                    dest, status = check_symlink(dest, source, status)
                role = ROLE_SIDECAR if source in group.sidecars else ROLE_FALLBACK
                warnings = []
                if source in group.members:
                    warnings = ["no usable capture time; placed under _undated"]
                mappings.append(
                    Mapping(source, dest, group.key, role, status, warnings=warnings)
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

            def sidecar_chain(
                sidecar_rel: bytes,
                kind: str,
                associated: bytes | None,
                *,
                chains=member_ext_chains,
                primary_member=primary,
            ) -> bytes:
                """Destination chain appended to the group body.

                Compound sidecars keep the full extension chain of their
                associated media file (``shoot.v2.ARW.xmp`` stays
                ``<body>.v2.arw.xmp``); plain sidecars replace the final
                extension of the resolved media name (``<body>.v2.xmp``).
                """
                ext = sidecar_ext_bytes(sidecar_rel)
                if kind == "compound" and associated is not None:
                    return chains[associated] + b"." + ext
                return strip_final_ext(chains[primary_member]) + b"." + ext

            group_sidecars = tuple(sorted(group.sidecars.items()))

            def body_occupied_at_target(
                candidate_body: bytes,
                *,
                members=group.members,
                chains=member_ext_chains,
                sidecars=group_sidecars,
                sidecar_chain_fn=sidecar_chain,
                hashes=member_hashes,
                root=target_root,
            ) -> bool:
                """True when any media *or sidecar* destination form at this
                body is blocked at the target by different content, a
                directory, a symlink or an unverifiable entry."""
                if not target_available:
                    return False
                forms: list[tuple[bytes, bytes]] = [
                    (candidate_body + chains[member], member) for member in members
                ]
                forms += [
                    (candidate_body + sidecar_chain_fn(rel, kind, assoc), rel)
                    for rel, (kind, assoc) in sidecars
                ]
                for dest, source in forms:
                    state = _target_state(root, dest, hashes.get(source))
                    if _target_blocks_allocation(state):
                        return True
                return False

            try:
                final_body, suffixed = allocate_group_body(
                    body,
                    list(member_ext_chains.values()),
                    set(),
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
                            "a destination form of this group is already occupied at "
                            "the target (different content, directory, symlink or "
                            "unverifiable entry); a deterministic group suffix was "
                            "allocated"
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
                status = check_target_state(member_dest, member, member_hashes.get(member))
                if suffixed and status == STATUS_PLANNED:
                    status = STATUS_SUFFIXED
                member_dest, status = finalize(member_dest, member, status)
                if status != STATUS_ERROR:
                    member_dest, status = check_symlink(member_dest, member, status)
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
            if group.undated:
                # Undated groups already emitted their sidecar mappings
                # (group-level allocation, shared suffix).
                continue
            kind, associated = group.sidecars[sidecar_rel]
            base = group.dest_body + sidecar_chain(sidecar_rel, kind, associated)
            dest, status = resolve_standalone_conflict(
                base, sidecar_rel, member_hashes.get(sidecar_rel)
            )
            dest, status = finalize(dest, sidecar_rel, status)
            if status != STATUS_ERROR:
                dest, status = check_symlink(dest, sidecar_rel, status)
            mappings.append(Mapping(sidecar_rel, dest, group.key, ROLE_SIDECAR, status))

    for rel in sorted(fallback_sidecars):
        dest, status = resolve_standalone_conflict(
            fallback_dest(rel), rel, member_hashes.get(rel)
        )
        dest, status = finalize(dest, rel, status)
        if status != STATUS_ERROR:
            dest, status = check_symlink(dest, rel, status)
        issues.append(
            Issue(
                severity=SEV_WARNING,
                code="sidecar-fallback",
                message="associated under _sidecars because its media association is unresolved",
                path=rel,
            )
        )
        mappings.append(Mapping(rel, dest, None, ROLE_FALLBACK, status))

    ordered_groups: list[tuple[str, str, dict[bytes, bytes | None]]] = [
        (
            group.key,
            group.group_hash or group_hash(group.members, member_hashes),
            {
                rel: assoc
                for rel, (_kind, assoc) in sorted(group.sidecars.items())
            },
        )
        for group in groups
    ]
    if fallback_sidecars:
        ordered_groups.append((None, "", {}))  # type: ignore[arg-type]
    mappings = _resolve_in_plan_collisions(
        mappings, issues, target_root, target_available, member_hashes, ordered_groups
    )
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
    if cfg.target.kind in ("ssh", "nfs"):
        issues.append(
            Issue(
                severity=SEV_PENDING,
                code="target-state-pending-remote",
                message=(
                    "remote target state is not inspected during planning; "
                    "destination states are verified fresh during import"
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


def _resolve_in_plan_collisions(
    mappings: list[Mapping],
    issues: list[Issue],
    target_root: bytes,
    target_available: bool,
    hashes: dict[bytes, str | None],
    ordered_groups: list[tuple[str, str, dict[bytes, bytes | None]]],
) -> list[Mapping]:
    """Deterministically resolve duplicate in-plan destinations.

    Duplicates arise when distinct sources resolve to one destination (for
    example case-variant extensions, a lowercased ``{ext}`` or hidden-name
    collisions). Resolution is group-aware and origin-aware:

    * A group first tries one shared suffix for *all* its forms, so media and
      their sidecars keep a common name.
    * If forms of the same group still coincide (two members whose extension
      chains are identical after lowercasing), each *origin* is differentiated
      with a source-derived suffix. Compound sidecars share the origin of
      their associated media file and inherit its suffix; the suffix is
      inserted at the origin's body position, never inside the extension.

    Every candidate goes through the same path, symlink and target checks as
    the rest of the allocation; unresolvable forms become explicit errors.
    """
    by_key: dict[str | None, list[Mapping]] = {}
    for mapping in mappings:
        by_key.setdefault(mapping.group_key, []).append(mapping)

    claimed: dict[bytes, Mapping] = {}
    saw_symlink = False
    path_error: str | None = None
    blocked_by_target = False

    def usable(dest: bytes, source: bytes) -> tuple[bool, bool]:
        """(usable, identical) for a candidate destination."""
        nonlocal saw_symlink, path_error, blocked_by_target
        try:
            check_path_limits(dest)
        except ValueError as exc:
            path_error = str(exc)
            return False, False
        if dest in claimed:
            return False, False
        if not target_available:
            return True, False
        if _destination_symlink_component(target_root, dest):
            saw_symlink = True
            return False, False
        state = _target_state(target_root, dest, hashes.get(source))
        if state in (
            TARGET_DIFFERENT,
            TARGET_DIRECTORY,
            TARGET_SYMLINK,
            TARGET_UNREADABLE,
        ):
            blocked_by_target = True
            return False, False
        return True, state == TARGET_IDENTICAL

    def insert_suffix(dest: bytes, anchor_body: bytes, suffix: bytes) -> bytes | None:
        """Insert ``suffix`` at the anchor body position, never inside the
        extension (``X.arw.xmp`` + ``_h`` with anchor ``X`` -> ``X_h.arw.xmp``)."""
        if not dest.startswith(anchor_body):
            return None
        return anchor_body + suffix + dest[len(anchor_body) :]

    def claim(
        mapping: Mapping, dest: bytes, identical: bool, suffixed: bool = True
    ) -> None:
        mapping.dest_rel = dest
        if identical:
            mapping.status = STATUS_IDENTICAL
        elif suffixed:
            mapping.status = STATUS_SUFFIXED
        claimed[dest] = mapping

    def try_place(candidates) -> list[tuple[Mapping, bytes, bool]] | None:
        """All-or-nothing placement of ``(mapping, dest, source)`` candidates."""
        checked: list[tuple[Mapping, bytes, bool]] = []
        for mapping, dest, source in candidates:
            if dest is None:
                return None
            good, identical = usable(dest, source)
            if not good:
                return None
            checked.append((mapping, dest, identical))
        if len({dest for _m, dest, _i in checked}) != len(checked):
            return None
        return checked

    for key, ghash, assoc_map in ordered_groups:
        group_mappings = sorted(by_key.pop(key, []), key=lambda m: m.source_rel)
        if not group_mappings:
            continue
        # A failed mapping remains an explicit error, but must not suppress
        # collision checks for other valid files in the same group.
        group_mappings = [m for m in group_mappings if m.dest_rel is not None]
        if not group_mappings:
            continue

        identity_of: dict[bytes, bytes] = {}
        for mapping in group_mappings:
            identity = mapping.source_rel
            associated = assoc_map.get(mapping.source_rel)
            if mapping.role == ROLE_SIDECAR and associated is not None:
                identity = associated  # compound sidecars follow their media
            identity_of[mapping.source_rel] = identity

        # Anchor body of the whole group: the first media member's body.
        media_anchor = next(
            (m for m in group_mappings if m.role == ROLE_MEDIA), group_mappings[0]
        )
        group_anchor_body = split_body_ext(media_anchor.dest_rel)[0]

        # --- stage A: one shared suffix keeps the whole group coherent ------
        placed = False
        for suffix in group_suffixes(ghash):
            candidates = [
                (
                    m,
                    insert_suffix(m.dest_rel, group_anchor_body, suffix),
                    m.source_rel,
                )
                for m in group_mappings
            ]
            checked = try_place(candidates)
            if checked is None:
                continue
            if suffix == b"":
                for mapping, dest, _identical in checked:
                    claimed[dest] = mapping  # nothing collided; keep as derived
            else:
                for mapping, dest, identical in checked:
                    claim(mapping, dest, identical)
                issues.append(
                    Issue(
                        severity=SEV_WARNING,
                        code="in-plan-name-collision",
                        message=(
                            "group destination collides within the plan; one shared "
                            "deterministic suffix was allocated for all members"
                        ),
                        path=group_mappings[0].source_rel,
                    )
                )
            placed = True
            break
        if placed:
            continue

        # --- stage B: differentiate origins, sidecars follow their media ----
        identities: list[bytes] = []
        for mapping in group_mappings:
            identity = identity_of[mapping.source_rel]
            if identity not in identities:
                identities.append(identity)
        exhausted: list[Mapping] = []
        for identity in identities:
            identity_mappings = [
                m for m in group_mappings if identity_of[m.source_rel] == identity
            ]
            anchor = next(
                (m for m in identity_mappings if m.source_rel == identity),
                identity_mappings[0],
            )
            anchor_body = split_body_ext(anchor.dest_rel)[0]
            done = False
            for suffix in (b"", *source_suffix_candidates(identity)):
                candidates = [
                    (
                        m,
                        insert_suffix(m.dest_rel, anchor_body, suffix),
                        m.source_rel,
                    )
                    for m in identity_mappings
                ]
                checked = try_place(candidates)
                if checked is None:
                    continue
                for mapping, dest, identical in checked:
                    claim(mapping, dest, identical, suffixed=bool(suffix))
                if suffix:
                    issues.append(
                        Issue(
                            severity=SEV_WARNING,
                            code="in-plan-name-collision",
                            message=(
                                "destination collides within the plan; a "
                                "deterministic suffix was allocated"
                            ),
                            path=identity_mappings[0].source_rel,
                        )
                    )
                done = True
                break
            if not done:
                exhausted.extend(identity_mappings)
        for mapping in exhausted:
            if saw_symlink:
                code = "destination-symlink"
                message = "destination path contains an existing symlink"
            elif path_error and not blocked_by_target:
                # The decisive structural blocker was the path length; the
                # duplicate at the original name is inherent to a collision.
                code = "destination-path-invalid"
                message = path_error
            else:
                code = "allocation-exhausted"
                message = (
                    "no conflict-free destination could be allocated for this file"
                )
            issues.append(
                Issue(
                    severity=SEV_ERROR,
                    code=code,
                    message=message,
                    path=mapping.source_rel,
                )
            )
            mapping.dest_rel, mapping.status = None, STATUS_ERROR
    return mappings
