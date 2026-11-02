"""Strict TOML configuration and profile precedence.

Loading order: ``$XDG_CONFIG_HOME/mdma/config.toml`` with fallback to
``~/.config/mdma/config.toml``. An explicit ``--config`` path must exist.

Precedence for every setting: explicit CLI option > selected profile >
``[global]`` table > built-in default. Unknown keys, invalid types, invalid
templates and invalid target combinations fail before any import activity.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from mdma import CONFIG_VERSION
from mdma.naming import DEFAULT_TEMPLATE, validate_template

TARGET_KINDS = ("local", "ssh", "nfs")
TIMEZONE_POLICIES = ("preserve", "convert")
PHOTO_TAGS = ("DateTimeOriginal", "CreateDate")
VIDEO_TAGS = ("DateTimeOriginal", "CreationDate", "MediaCreateDate", "CreateDate")

# type validators: name -> (parser, checker). Sections mirror the documented
# profile schema; see docs/profile-schema.md.
_SPEC: dict[str, dict[str, type | tuple]] = {
    "target": {
        "kind": "target_kind",
        "root": str,
        "host": str,
        "user": str,
        "port": "port",
        "export": str,
        "server_root": str,
        "relative_root": str,
    },
    "naming": {
        "template": "template",
    },
    "time": {
        "photo_priority": "photo_tags",
        "video_priority": "video_tags",
        "quicktime_utc": bool,
        "timezone_policy": "tz_policy",
        "source_timezone": "tz_name",
        "overrides": "time_overrides",
    },
    "rules": {
        "exclude_globs": "str_list",
    },
    "transfer": {
        "batch_files": "pos_int",
        "timeout_seconds": "pos_num",
    },
    "device": {
        "automation": bool,
        "filesystem_uuid": str,
        "reader_serial": str,
        "auto_import": bool,
        "auto_unmount": bool,
    },
}

_DEFAULTS: dict[str, dict[str, object]] = {
    "target": {
        "kind": "local",
        "root": "",
        "host": "",
        "user": "",
        "port": 22,
        "export": "",
        "server_root": "",
        "relative_root": "",
    },
    "naming": {"template": DEFAULT_TEMPLATE},
    "time": {
        "photo_priority": list(PHOTO_TAGS),
        "video_priority": list(VIDEO_TAGS),
        "quicktime_utc": False,
        "timezone_policy": "preserve",
        "source_timezone": "",
        "overrides": [],
    },
    "rules": {"exclude_globs": []},
    "transfer": {"batch_files": 200, "timeout_seconds": 30.0},
    "device": {
        "automation": False,
        "filesystem_uuid": "",
        "reader_serial": "",
        "auto_import": False,
        "auto_unmount": False,
    },
}


class ConfigError(Exception):
    """Raised for any invalid configuration. CLI maps this to exit code 2."""


def _check_type(section: str, key: str, value: object, spec: object) -> object:
    where = f"{section}.{key}"
    if spec is bool:
        if not isinstance(value, bool):
            raise ConfigError(f"{where}: expected boolean, got {type(value).__name__}")
        return value
    if spec is str:
        if not isinstance(value, str):
            raise ConfigError(f"{where}: expected string, got {type(value).__name__}")
        return value
    if spec == "port":
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 65535:
            raise ConfigError(f"{where}: expected integer in 1..65535")
        return value
    if spec == "pos_int":
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            raise ConfigError(f"{where}: expected positive integer")
        return value
    if spec == "pos_num":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise ConfigError(f"{where}: expected positive number")
        return value
    if spec == "str_list":
        if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            raise ConfigError(f"{where}: expected list of strings")
        return list(value)
    if spec == "target_kind":
        if value not in TARGET_KINDS:
            raise ConfigError(
                f"{where}: unknown target kind {value!r} "
                f"(expected one of {', '.join(TARGET_KINDS)})"
            )
        return value
    if spec == "tz_policy":
        if value not in TIMEZONE_POLICIES:
            raise ConfigError(f"{where}: unknown policy {value!r} (expected preserve or convert)")
        return value
    if spec == "tz_name":
        if not isinstance(value, str):
            raise ConfigError(f"{where}: expected string")
        if value:
            from zoneinfo import ZoneInfo

            try:
                ZoneInfo(value)
            except Exception as exc:
                raise ConfigError(f"{where}: unknown time zone {value!r}") from exc
        return value
    if spec == "template":
        if not isinstance(value, str):
            raise ConfigError(f"{where}: expected string")
        validate_template(value, ConfigError)
        return value
    if spec == "photo_tags" or spec == "video_tags":
        allowed = PHOTO_TAGS if spec == "photo_tags" else VIDEO_TAGS
        if not isinstance(value, list) or not all(v in allowed for v in value):
            raise ConfigError(f"{where}: expected a non-repeating list from {', '.join(allowed)}")
        return list(value)
    if spec == "time_overrides":
        return _check_time_overrides(section, key, value)
    raise ConfigError(f"{where}: internal specification error")  # pragma: no cover


def _check_time_overrides(section: str, key: str, value: object) -> list[dict]:
    where = f"{section}.{key}"
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected list of tables")
    out: list[dict] = []
    allowed = {"match", "taken", "offset"}
    for i, item in enumerate(value):
        if not isinstance(item, dict):
            raise ConfigError(f"{where}[{i}]: expected table")
        unknown = set(item) - allowed
        if unknown:
            raise ConfigError(f"{where}[{i}]: unknown key(s) {', '.join(sorted(unknown))}")
        if not isinstance(item.get("match"), str) or not item["match"]:
            raise ConfigError(f"{where}[{i}].match: expected non-empty string (regular expression)")
        if not isinstance(item.get("taken"), str) or not item["taken"]:
            raise ConfigError(
                f"{where}[{i}].taken: expected non-empty string (YYYY-MM-DD HH:MM:SS)"
            )
        try:
            from mdma.timepolicy import parse_exif_datetime

            parse_exif_datetime(item["taken"])
        except ValueError as exc:
            raise ConfigError(f"{where}[{i}].taken: {exc}") from exc
        offset = item.get("offset", "")
        if not isinstance(offset, str):
            raise ConfigError(f"{where}[{i}].offset: expected string like +HH:MM")
        if offset:
            from mdma.timepolicy import parse_offset

            if parse_offset(offset) is None:
                raise ConfigError(f"{where}[{i}].offset: expected +HH:MM or -HH:MM")
        out.append({"match": item["match"], "taken": item["taken"], "offset": offset})
    return out


def _validate_section(dst: dict, section: str, data: object) -> None:
    if not isinstance(data, dict):
        raise ConfigError(f"[{section}]: expected table")
    spec = _SPEC[section]
    dst.setdefault(section, {})
    for key, value in data.items():
        if key not in spec:
            raise ConfigError(f"unknown configuration key: {section}.{key}")
        dst[section][key] = _check_type(section, key, value, spec[key])


def _merge_section(base: dict, override: dict) -> dict:
    out = dict(base)
    out.update(override)
    return out


@dataclass
class Target:
    kind: str
    root: str
    host: str
    user: str
    port: int
    export: str
    server_root: str = ""
    relative_root: str = ""

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "root": self.root,
            "host": self.host,
            "user": self.user,
            "port": self.port,
            "export": self.export,
            "server_root": self.server_root,
            "relative_root": self.relative_root,
        }


@dataclass
class EffectiveConfig:
    """Resolved configuration after precedence application."""

    target: Target
    template: str
    photo_priority: list[str]
    video_priority: list[str]
    quicktime_utc: bool
    timezone_policy: str
    source_timezone: str
    time_overrides: list[dict]
    exclude_globs: list[str]
    batch_files: int
    timeout_seconds: float
    device_automation: bool
    profile: str

    def resolved(self) -> dict:
        """Documented representation embedded into every plan."""
        return {
            "profile": self.profile,
            "target": self.target.to_dict(),
            "naming": {"template": self.template},
            "time": {
                "photo_priority": list(self.photo_priority),
                "video_priority": list(self.video_priority),
                "quicktime_utc": self.quicktime_utc,
                "timezone_policy": self.timezone_policy,
                "source_timezone": self.source_timezone,
                "overrides": [dict(o) for o in self.time_overrides],
            },
            "rules": {"exclude_globs": list(self.exclude_globs)},
            "transfer": {
                "batch_files": self.batch_files,
                "timeout_seconds": self.timeout_seconds,
            },
            "device": {"automation": self.device_automation},
        }

    def unresolved_backends(self) -> list[str]:
        """Target kinds reserved by the schema but without a backend yet."""
        if self.target.kind in ("local", "ssh", "nfs"):
            return []
        return [self.target.kind]


def _effective(
    profile_name: str, global_data: dict, profile_data: dict, cli: dict
) -> EffectiveConfig:
    merged: dict[str, dict] = {}
    for section in _SPEC:
        base = dict(_DEFAULTS[section])
        base = _merge_section(base, global_data.get(section, {}))
        base = _merge_section(base, profile_data.get(section, {}))
        base = _merge_section(base, cli.get(section, {}))
        merged[section] = base

    target = Target(
        kind=merged["target"]["kind"],
        root=merged["target"]["root"],
        host=merged["target"]["host"],
        user=merged["target"]["user"],
        port=merged["target"]["port"],
        export=merged["target"]["export"],
        server_root=merged["target"]["server_root"],
        relative_root=merged["target"]["relative_root"],
    )
    if target.kind in ("local", "ssh") and not target.root:
        raise ConfigError(f"target.root is required for target kind {target.kind!r}")
    if target.kind in ("local", "ssh") and (target.server_root or target.relative_root):
        raise ConfigError(
            f"target.server_root and target.relative_root are only valid for target kind 'nfs'"
        )
    if target.kind == "ssh" and not target.host:
        raise ConfigError("target.host is required for target kind 'ssh'")
    if target.kind == "nfs":
        if not target.root:
            raise ConfigError("target.root is required for target kind 'nfs' (mount path)")
        if not target.root.startswith("/"):
            raise ConfigError("target.root for kind 'nfs' must be an absolute mount path")
        if not target.export:
            raise ConfigError("target.export is required for target kind 'nfs' (format host:/path)")
        if ":/" not in target.export:
            raise ConfigError("target.export for kind 'nfs' must look like host:/path")
        if not target.host:
            raise ConfigError("target.host is required for target kind 'nfs' (ssh host alias)")
        if not target.server_root:
            raise ConfigError(
                "target.server_root is required for target kind 'nfs' (absolute server path)"
            )
        if not target.server_root.startswith("/"):
            raise ConfigError("target.server_root for kind 'nfs' must be an absolute path")
        if target.relative_root:
            parts = target.relative_root.split("/")
            if (
                target.relative_root.startswith("/")
                or any(part in ("", ".", "..") for part in parts)
            ):
                raise ConfigError(
                    "target.relative_root for kind 'nfs' must be a normalized "
                    "relative path without '.', '..' or empty components"
                )
    if merged["time"]["timezone_policy"] == "convert" and not merged["time"]["source_timezone"]:
        raise ConfigError("time.source_timezone is required when time.timezone_policy is 'convert'")

    return EffectiveConfig(
        target=target,
        template=merged["naming"]["template"],
        photo_priority=list(merged["time"]["photo_priority"]),
        video_priority=list(merged["time"]["video_priority"]),
        quicktime_utc=merged["time"]["quicktime_utc"],
        timezone_policy=merged["time"]["timezone_policy"],
        source_timezone=merged["time"]["source_timezone"],
        time_overrides=list(merged["time"]["overrides"]),
        exclude_globs=list(merged["rules"]["exclude_globs"]),
        batch_files=merged["transfer"]["batch_files"],
        timeout_seconds=float(merged["transfer"]["timeout_seconds"]),
        device_automation=merged["device"]["automation"],
        profile=profile_name,
    )


def _load_table(raw: bytes | None, origin: str) -> tuple[dict, dict]:
    """Return (global_section, profiles) from raw TOML bytes."""
    if raw is None:
        return {}, {}
    try:
        doc = tomllib.loads(raw.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{origin}: config file is not valid UTF-8") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{origin}: invalid TOML: {exc}") from exc

    version = doc.get("version", CONFIG_VERSION)
    if version != CONFIG_VERSION:
        raise ConfigError(f"{origin}: unsupported configuration version {version!r}")

    known_top = {"version", "global", "profiles"}
    unknown = set(doc) - known_top
    if unknown:
        raise ConfigError(f"{origin}: unknown configuration key(s): {', '.join(sorted(unknown))}")

    global_data: dict = {}
    raw_global = doc.get("global", {})
    if not isinstance(raw_global, dict):
        raise ConfigError(f"{origin}: [global] must be a table")
    for section, value in raw_global.items():
        if section not in _SPEC:
            raise ConfigError(f"{origin}: unknown configuration section: global.{section}")
        _validate_section(global_data, section, value)

    profiles: dict = {}
    raw_profiles = doc.get("profiles", {})
    if not isinstance(raw_profiles, dict):
        raise ConfigError(f"{origin}: [profiles] must be a table of tables")
    for name, pdata in raw_profiles.items():
        if not isinstance(pdata, dict):
            raise ConfigError(f"{origin}: profile {name!r} must be a table")
        pvalidated: dict = {}
        for section, value in pdata.items():
            if section not in _SPEC:
                raise ConfigError(
                    f"{origin}: unknown configuration section: profiles.{name}.{section}"
                )
            _validate_section(pvalidated, section, value)
        profiles[name] = pvalidated
    return global_data, profiles


def default_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        return Path(xdg) / "mdma" / "config.toml"
    return Path.home() / ".config" / "mdma" / "config.toml"


@dataclass(frozen=True)
class AutomationProfile:
    name: str
    filesystem_uuid: str
    reader_serial: str
    auto_unmount: bool

    def matches(self, device) -> bool:
        return bool(device.uuid) and device.uuid == self.filesystem_uuid and (
            not self.reader_serial or device.reader_serial == self.reader_serial
        )


def load_configured_device_profiles(config_path: str | Path | None = None, *, automation_only=False) -> list[AutomationProfile]:
    """Load explicitly source-bound profiles, optionally restricting automatic starts."""
    path = Path(config_path) if config_path is not None else default_config_path()
    if not path.exists():
        if config_path is not None:
            raise ConfigError(f"configuration file not found: {path}")
        return []
    global_data, profiles = _load_table(path.read_bytes(), str(path))
    result = []
    for name, data in profiles.items():
        device = data.get("device", {})
        if automation_only and not device.get("auto_import", False):
            continue
        filesystem_uuid = device.get("filesystem_uuid", "")
        if not filesystem_uuid and not device.get("auto_import", False):
            continue
        if not filesystem_uuid or filesystem_uuid != filesystem_uuid.strip():
            raise ConfigError(f"profiles.{name}.device.filesystem_uuid: required for auto_import")
        _effective(name, global_data, data, {})
        result.append(
            AutomationProfile(
                name, filesystem_uuid, device.get("reader_serial", ""),
                device.get("auto_unmount", False),
            )
        )
    return result


def load_automation_profiles(config_path: str | Path | None = None) -> list[AutomationProfile]:
    """Return explicitly opted-in profiles; global defaults never authorize a source."""
    return load_configured_device_profiles(config_path, automation_only=True)


def matching_automation_profile(
    device, profiles: list[AutomationProfile]
) -> AutomationProfile | None:
    """Reject ambiguous matches, including an unrestricted and a reader-specific profile."""
    matches = [profile for profile in profiles if profile.matches(device)]
    if len(matches) > 1:
        raise ConfigError("ambiguous automatic profiles: " + ", ".join(p.name for p in matches))
    return matches[0] if matches else None


def load_config(
    profile_name: str,
    config_path: str | Path | None = None,
    cli_overrides: dict | None = None,
) -> EffectiveConfig:
    """Load, validate and resolve configuration. Raises ConfigError."""
    path = Path(config_path) if config_path is not None else default_config_path()
    raw: bytes | None = None
    origin = str(path)
    if path.exists():
        raw = path.read_bytes()
    elif config_path is not None:
        raise ConfigError(f"configuration file not found: {path}")

    global_data, profiles = _load_table(raw, origin)

    if profile_name not in profiles:
        if profiles or raw is not None:
            raise ConfigError(f"profile {profile_name!r} not found in {origin}")
        if profile_name != "default":
            raise ConfigError(
                f"profile {profile_name!r} not found (no configuration file at {origin})"
            )

    return _effective(
        profile_name, global_data, profiles.get(profile_name, {}), cli_overrides or {}
    )
