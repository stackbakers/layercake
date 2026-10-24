"""Versioned ImportPlan, source and entry models.

JSON plans preserve raw POSIX paths losslessly: every path is stored as a
base64 field (``b64``) of the exact bytes, next to an escaped ``display``
form that is safe for terminals and never used for I/O.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field

from mdma import PLAN_SCHEMA, PLAN_VERSION

# Entry classifications
CLASS_FILE = "file"  # transient: before classification
CLASS_MEDIA = "media"
CLASS_SIDECAR = "sidecar"
CLASS_EXCLUDED = "excluded"
CLASS_UNREADABLE = "unreadable"
CLASS_SYMLINK = "symlink"
CLASS_MOUNT = "mount"
CLASS_UNKNOWN = "unknown"
CLASS_UNSUPPORTED = "unsupported"

# Mapping roles and statuses
ROLE_MEDIA = "media"
ROLE_SIDECAR = "sidecar"
ROLE_FALLBACK = "fallback"
STATUS_PLANNED = "planned"
STATUS_SUFFIXED = "collision-suffixed"
STATUS_IDENTICAL = "identical-exists"
STATUS_PENDING = "pending-target-check"
STATUS_ERROR = "error"

# Issue severities
SEV_ERROR = "error"
SEV_WARNING = "warning"
SEV_PENDING = "pending"


def encode_path(value: bytes) -> dict:
    """Lossless JSON representation of a raw path."""
    display = value.decode("utf-8", "backslashreplace")
    display = "".join(
        ch if ord(ch) >= 0x20 and ord(ch) != 0x7F else f"\\x{ord(ch):02x}"
        for ch in display
    )
    return {"b64": base64.b64encode(value).decode("ascii"), "display": display}


def decode_path(obj: dict) -> bytes:
    """Reconstruct raw path bytes from :func:`encode_path` output."""
    return base64.b64decode(obj["b64"])


@dataclass
class SourceDescriptor:
    """Identity of the import source, persisted for later reconciliation."""

    root: bytes
    identity_method: str  # filesystem-uuid | root-path
    filesystem_uuid: str | None
    source_key: str
    removable_observation: dict | None = None

    def to_json(self) -> dict:
        result = {
            "root": encode_path(self.root),
            "identity_method": self.identity_method,
            "filesystem_uuid": self.filesystem_uuid,
            "source_key": self.source_key,
        }
        if self.removable_observation is not None:
            result["removable_observation"] = self.removable_observation
        return result

    @classmethod
    def from_json(cls, obj: dict) -> SourceDescriptor:
        return cls(
            root=decode_path(obj["root"]),
            identity_method=obj["identity_method"],
            filesystem_uuid=obj["filesystem_uuid"],
            source_key=obj["source_key"],
            removable_observation=obj.get("removable_observation"),
        )


@dataclass
class InventoryEntry:
    """One inventoried source entry with a stat snapshot."""

    rel_path: bytes
    classification: str
    media_kind: str | None = None
    size: int | None = None
    mtime_ns: int | None = None
    mode: int | None = None
    sha256: str | None = None
    note: str | None = None

    def to_json(self) -> dict:
        return {
            "relative_path": encode_path(self.rel_path),
            "classification": self.classification,
            "media_kind": self.media_kind,
            "size": self.size,
            "mtime_ns": self.mtime_ns,
            "mode": self.mode,
            "sha256": self.sha256,
            "note": self.note,
        }

    @classmethod
    def from_json(cls, obj: dict) -> InventoryEntry:
        return cls(
            rel_path=decode_path(obj["relative_path"]),
            classification=obj["classification"],
            media_kind=obj["media_kind"],
            size=obj["size"],
            mtime_ns=obj["mtime_ns"],
            mode=obj["mode"],
            sha256=obj["sha256"],
            note=obj["note"],
        )


@dataclass
class TimeChoice:
    """Chosen capture time with provenance and certainty."""

    value_iso: str
    offset: str | None  # explicit UTC offset string, None for wall time
    tag: str
    raw: str
    certainty: str  # exact | wall | uncertain
    uncertainty: str | None = None

    def to_json(self) -> dict:
        return {
            "value": self.value_iso,
            "offset": self.offset,
            "tag": self.tag,
            "raw": self.raw,
            "certainty": self.certainty,
            "uncertainty": self.uncertainty,
        }

    @classmethod
    def from_json(cls, obj: dict) -> TimeChoice:
        return cls(
            value_iso=obj["value"],
            offset=obj["offset"],
            tag=obj["tag"],
            raw=obj["raw"],
            certainty=obj["certainty"],
            uncertainty=obj["uncertainty"],
        )


@dataclass
class Group:
    """An ordered set of media members plus their associated sidecars."""

    key: str  # JSON-safe deterministic identifier, never raw path text
    members: list[bytes] = field(default_factory=list)  # media rel paths
    label: bytes = b""  # "<dir>/<exact stem>" for human reference
    sidecars: dict[bytes, tuple[str, bytes | None]] = field(default_factory=dict)
    # ...existing fields...
    base_time: TimeChoice | None = None
    time_warning: str | None = None
    undated: bool = False
    fallback: bool = False  # sidecar-only fallback group
    group_hash: str | None = None
    dest_body: bytes | None = None  # destination body (no extension)
    dest_ext: str | None = None  # media extension (no dot)
    dest_status: str = STATUS_PENDING

    def to_json(self) -> dict:
        return {
            "key": self.key,
            "label": encode_path(self.label) if self.label else None,
            "members": [encode_path(m) for m in self.members],
            "sidecars": [
                {
                    "path": encode_path(p),
                    "kind": kind,
                    "associated": encode_path(assoc) if assoc is not None else None,
                }
                for p, (kind, assoc) in sorted(self.sidecars.items())
            ],
            "base_time": self.base_time.to_json() if self.base_time else None,
            "time_warning": self.time_warning,
            "undated": self.undated,
            "fallback": self.fallback,
            "group_hash": self.group_hash,
            "destination": {
                "body": encode_path(self.dest_body) if self.dest_body else None,
                "ext": self.dest_ext,
                "status": self.dest_status,
            },
        }

    @classmethod
    def from_json(cls, obj: dict) -> Group:
        dest = obj["destination"]
        return cls(
            key=obj["key"],
            members=[decode_path(m) for m in obj["members"]],
            label=decode_path(obj["label"]) if obj["label"] else b"",
            sidecars={
                decode_path(s["path"]): (
                    s["kind"],
                    decode_path(s["associated"]) if s["associated"] is not None else None,
                )
                for s in obj["sidecars"]
            },
            base_time=TimeChoice.from_json(obj["base_time"]) if obj["base_time"] else None,
            time_warning=obj["time_warning"],
            undated=obj["undated"],
            fallback=obj["fallback"],
            group_hash=obj["group_hash"],
            dest_body=decode_path(dest["body"]) if dest["body"] else None,
            dest_ext=dest["ext"],
            dest_status=dest["status"],
        )


@dataclass
class Mapping:
    """One planned source -> destination relationship."""

    source_rel: bytes
    dest_rel: bytes | None
    group_key: str | None
    role: str
    status: str
    warnings: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {
            "source": encode_path(self.source_rel),
            "destination": encode_path(self.dest_rel) if self.dest_rel else None,
            "group": self.group_key,
            "role": self.role,
            "status": self.status,
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_json(cls, obj: dict) -> Mapping:
        return cls(
            source_rel=decode_path(obj["source"]),
            dest_rel=decode_path(obj["destination"]) if obj["destination"] else None,
            group_key=obj["group"],
            role=obj["role"],
            status=obj["status"],
            warnings=list(obj["warnings"]),
        )


@dataclass
class Issue:
    severity: str
    code: str
    message: str
    path: bytes | None = None

    def to_json(self) -> dict:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "path": encode_path(self.path) if self.path is not None else None,
        }

    @classmethod
    def from_json(cls, obj: dict) -> Issue:
        return cls(
            severity=obj["severity"],
            code=obj["code"],
            message=obj["message"],
            path=decode_path(obj["path"]) if obj["path"] is not None else None,
        )


@dataclass
class ImportPlan:
    """Versioned, machine-readable plan. Production of a plan never writes."""

    effective_configuration: dict
    source: SourceDescriptor
    complete: bool = True  # whole-card coverage claimable?
    entries: list[InventoryEntry] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    mappings: list[Mapping] = field(default_factory=list)
    issues: list[Issue] = field(default_factory=list)
    schema: str = PLAN_SCHEMA
    version: int = PLAN_VERSION

    def to_json(self) -> dict:
        return {
            "schema": self.schema,
            "version": self.version,
            "effective_configuration": self.effective_configuration,
            "source": self.source.to_json(),
            "inventory_complete": self.complete,
            "inventory": [e.to_json() for e in self.entries],
            "groups": [g.to_json() for g in self.groups],
            "mappings": [m.to_json() for m in self.mappings],
            "issues": [i.to_json() for i in self.issues],
        }

    def to_json_bytes(self) -> bytes:
        import json

        # Strict UTF-8: if path data ever leaked as lone surrogates, this
        # raises instead of silently emitting invalid JSON.
        return (json.dumps(self.to_json(), indent=2, ensure_ascii=False) + "\n").encode(
            "utf-8"
        )

    @classmethod
    def from_json(cls, obj: dict) -> ImportPlan:
        if obj.get("schema") != PLAN_SCHEMA:
            raise ValueError(f"unknown plan schema: {obj.get('schema')!r}")
        if obj.get("version") != PLAN_VERSION:
            raise ValueError(f"unsupported plan version: {obj.get('version')!r}")
        return cls(
            effective_configuration=obj["effective_configuration"],
            source=SourceDescriptor.from_json(obj["source"]),
            complete=obj["inventory_complete"],
            entries=[InventoryEntry.from_json(e) for e in obj["inventory"]],
            groups=[Group.from_json(g) for g in obj["groups"]],
            mappings=[Mapping.from_json(m) for m in obj["mappings"]],
            issues=[Issue.from_json(i) for i in obj["issues"]],
        )
