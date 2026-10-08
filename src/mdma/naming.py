"""Destination naming: template expansion, path safety and collision allocation.

Only the documented fields ``taken``, ``original_stem``, ``ext``,
``source_key`` and ``sha256`` are permitted, plus a fixed set of numeric
strftime directives. No attribute access, no evaluation, no arbitrary Python
formatting. Rendered paths must stay inside the target root.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from mdma.registry import split_extension

DEFAULT_TEMPLATE = "{taken:%Y/%m/%d}/{taken:%Y-%m-%dT%H-%M-%S}_{original_stem}.{ext}"

ALLOWED_FIELDS = frozenset({"taken", "original_stem", "ext", "source_key", "sha256"})
# Numeric / locale-independent strftime directives only, so plans are
# identical on every host.
ALLOWED_DIRECTIVES = frozenset("YmdHMSyjfm%")


class TemplateError(ValueError):
    """Invalid or unsafe template. CLI maps this to a configuration error."""


@dataclass(frozen=True)
class _Token:
    literal: str = ""
    field: str = ""
    fmt: str = ""


def validate_template(template: str, error_cls=TemplateError) -> None:
    """Validate template grammar without rendering. Raises ``error_cls``."""
    compile_template(template, error_cls)


def compile_template(template: str, error_cls=TemplateError) -> list[_Token]:
    tokens: list[_Token] = []
    literal: list[str] = []
    i = 0
    while i < len(template):
        ch = template[i]
        if ch == "{":
            end = template.find("}", i)
            if end == -1:
                raise error_cls(f"template: unbalanced '{{' at position {i}")
            expr = template[i + 1 : end]
            if "{" in expr or "}" in expr:
                raise error_cls(f"template: nested braces are not allowed: {expr!r}")
            field_name, sep, fmt = expr.partition(":")
            if field_name not in ALLOWED_FIELDS:
                raise error_cls(
                    f"template: unknown field {field_name!r} "
                    f"(allowed: {', '.join(sorted(ALLOWED_FIELDS))})"
                )
            if sep and field_name != "taken":
                raise error_cls(f"template: field {field_name!r} does not take a format")
            if sep:
                _validate_date_format(fmt, error_cls)
            if literal:
                tokens.append(_Token(literal="".join(literal)))
                literal.clear()
            tokens.append(_Token(field=field_name, fmt=fmt))
            i = end + 1
        elif ch == "}":
            raise error_cls(f"template: unbalanced '}}' at position {i}")
        else:
            literal.append(ch)
            i += 1
    if literal:
        tokens.append(_Token(literal="".join(literal)))
    return tokens


def _validate_date_format(fmt: str, error_cls) -> None:
    i = 0
    while i < len(fmt):
        ch = fmt[i]
        if ch == "%":
            if i + 1 >= len(fmt):
                raise error_cls(f"template: dangling '%' in date format {fmt!r}")
            directive = fmt[i + 1]
            if directive not in ALLOWED_DIRECTIVES:
                raise error_cls(
                    f"template: unsupported date directive %{directive} "
                    f"(allowed: {', '.join('%' + c for c in sorted(ALLOWED_DIRECTIVES))})"
                )
            i += 2
        elif ch in "{}":
            raise error_cls("template: braces are not allowed inside a date format")
        else:
            i += 1


def stem_of(filename: str) -> str:
    """``original_stem``: filename without the final extension only."""
    return split_extension(filename)[0]


def ext_of(filename: str) -> str:
    """``ext``: final extension, lowercase, without the dot."""
    return split_extension(filename)[1]


def render_template(
    tokens: list[_Token],
    taken,
    original_stem: str,
    ext: str,
    source_key: str,
    sha256: str | None,
    error_cls=TemplateError,
) -> str:
    out: list[str] = []
    for tok in tokens:
        if tok.literal:
            out.append(tok.literal)
            continue
        if tok.field == "taken":
            if taken is None:
                raise error_cls("template uses 'taken' but no capture time was chosen")
            out.append(taken.strftime(tok.fmt) if tok.fmt else taken.strftime("%Y-%m-%dT%H-%M-%S"))
        elif tok.field == "original_stem":
            out.append(original_stem)
        elif tok.field == "ext":
            out.append(ext)
        elif tok.field == "source_key":
            out.append(source_key)
        elif tok.field == "sha256":
            if not sha256:
                raise error_cls("template uses 'sha256' but the source hash is unavailable")
            out.append(sha256)
    return "".join(out)


def safe_relative_path(rendered: str, error_cls=ValueError) -> bytes:
    """Reject absolute paths, parent components and oversized parts.

    Returns the raw ``bytes`` relative path. ``rendered`` may contain any
    filename data; it is treated as data, never executed.
    """
    if rendered.startswith("/"):
        raise error_cls(f"template renders an absolute path: {rendered!r}")
    parts = rendered.split("/")
    for part in parts:
        if part == "":
            raise error_cls(f"template renders an empty path component: {rendered!r}")
        if part in (".", ".."):
            raise error_cls(f"template renders a parent/self component: {rendered!r}")
        if "\x00" in part:
            raise error_cls("template renders a NUL byte")
        if len(part.encode("utf-8", "surrogateescape")) > 255:
            raise error_cls(f"path component exceeds 255 bytes: {part!r}")
    full = "/".join(parts)
    if len(full.encode("utf-8", "surrogateescape")) > 4096:
        raise error_cls("rendered path exceeds 4096 bytes")
    return full.encode("utf-8", "surrogateescape")


def split_body_ext(dest_rel: bytes) -> tuple[bytes, bytes]:
    """Split a path into ``(body, .ext-chain)`` at the final extension.

    The extension is defined by the *last* dot of the final component (as in
    :func:`mdma.registry.split_extension`), so hidden files keep their stem:
    ``.IMG.ARW`` -> ``(.IMG, .ARW)`` while ``.hidden`` has no extension. The
    split keeps the extension chain attached, so an inserted collision
    suffix never lands inside a multi-dot extension.
    """
    slash = dest_rel.rfind(b"/")
    head, tail = dest_rel[: slash + 1], dest_rel[slash + 1 :]
    dot = tail.rfind(b".")
    if dot <= 0:
        return dest_rel, b""
    return head + tail[:dot], tail[dot:]


def strip_final_ext(ext_chain: bytes) -> bytes:
    """Remove the final extension segment from an extension chain.

    ``.v2.arw`` -> ``.v2`` (plain sidecars of multi-dot media keep the
    inner segments); ``.arw`` -> ````.
    """
    head, _sep, _tail = ext_chain.rpartition(b".")
    return head


def check_path_limits(dest_rel: bytes) -> None:
    """Validate a *final* destination path (after suffix/sidecar extension).

    Raises ``ValueError`` for absolute paths, parent/self components, NUL
    bytes, components over 255 bytes or total paths over 4096 bytes. The
    base render is validated earlier; this catches suffix and sidecar
    extensions pushing a component over the limit.
    """
    if dest_rel.startswith(b"/"):
        raise ValueError(f"destination is an absolute path: {dest_rel!r}")
    for part in dest_rel.split(b"/"):
        if part in (b"", b".", b".."):
            raise ValueError(f"destination has an empty/self/parent component: {dest_rel!r}")
        if b"\x00" in part:
            raise ValueError("destination contains a NUL byte")
        if len(part) > 255:
            raise ValueError(f"destination component exceeds 255 bytes: {part!r}")
    if len(dest_rel) > 4096:
        raise ValueError("destination path exceeds 4096 bytes")


def source_suffix_candidates(source_rel: bytes):
    """Deterministic per-source suffixes for standalone collision handling.

    Yields nothing for the unsuffixed form; then 12-character digests of the
    source path, extendable through the full digest.
    """
    digest = hashlib.sha256(source_rel).hexdigest()
    for n in range(12, len(digest) + 1):
        yield b"_" + digest[:n].encode("ascii")


def group_hash(members: list[bytes], member_hashes: dict[bytes, str | None]) -> str:
    """SHA-256 over a canonical length-prefixed ordered member sequence.

    Members are sorted by original-relative-path bytes; each entry is the
    length-prefixed path followed by a hash-present flag and the 32-byte
    digest. Content identity never relies on hash prefixes.
    """
    h = hashlib.sha256()
    for rel in sorted(members):
        digest = member_hashes.get(rel)
        h.update(len(rel).to_bytes(8, "big"))
        h.update(rel)
        if digest:
            h.update((1).to_bytes(1, "big"))
            h.update(bytes.fromhex(digest))
        else:
            h.update((0).to_bytes(1, "big"))
    return h.hexdigest()


def allocate_group_body(
    base_body: bytes,
    ext_chains: list[bytes],
    occupied: set[bytes],
    taken_bodies: set[bytes],
    ghash: str,
    body_occupied=None,
) -> tuple[bytes, bool]:
    """Return the final body for a group, extending the hash as needed.

    A candidate body is free only when it is unused in this plan
    (``taken_bodies``), not allocated to distinct target content
    (``occupied``), and — via the optional ``body_occupied`` callback — free
    at the observed target for *every* destination form derived from it
    (``body + ext_chain`` for media members and sidecars alike). The first
    free body is unsuffixed; otherwise a 12-character group-hash suffix is
    used and extended through the full digest if necessary. A full-digest
    collision with different contents is an explicit error.
    """
    for body in candidate_bodies(base_body, ghash):
        if body in occupied or body in taken_bodies:
            continue
        if body_occupied is not None and body_occupied(body):
            continue
        return body, body != base_body
    raise ValueError(
        "full-digest collision between distinct contents; refusing to allocate a name"
    )


def group_suffixes(ghash: str):
    """Yield the unsuffixed form, then growing group-hash suffixes.

    Shared by media-body allocation and undated group allocation so both
    resolve conflicts with the identical scheme.
    """
    yield b""
    for n in range(12, len(ghash) + 1):
        yield b"_" + ghash[:n].encode("ascii")


def candidate_bodies(base_body: bytes, ghash: str):
    """Yield the unsuffixed body, then bodies with growing hash suffixes."""
    for suffix in group_suffixes(ghash):
        yield base_body + suffix


def allocate_suffix(
    base_body: bytes,
    base_ext: bytes,
    occupied: set[bytes],
    taken_bodies: set[bytes],
    ghash: str,
) -> tuple[bytes, bool]:
    """Single-file form of :func:`allocate_group_body` (kept for callers
    that plan exactly one destination form)."""
    del base_ext
    return allocate_group_body(base_body, [b""], occupied, taken_bodies, ghash)
