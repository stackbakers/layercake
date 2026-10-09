"""Configuration parsing, precedence and validation (task 2.1)."""

from __future__ import annotations

import os

from mdma.config import ConfigError, default_config_path, load_config
from mdma.naming import DEFAULT_TEMPLATE
from tests.helpers import BaseCase


class ConfigCase(BaseCase):
    def profile_config(self, body: str) -> str:
        return self.write_config("version = 1\n" + body)

    def test_defaults_without_config_file(self) -> None:
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = self.root
        try:
            # Only the target root is configured; everything else is default.
            xdg_cfg_dir = os.path.join(self.root, "mdma")
            os.makedirs(xdg_cfg_dir)
            with open(os.path.join(xdg_cfg_dir, "config.toml"), "w") as fh:
                fh.write("[profiles.default.target]\nkind = 'local'\nroot = '/x'\n")
            cfg = load_config("default", None)
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old
        self.assertEqual(cfg.target.kind, "local")
        self.assertEqual(cfg.template, DEFAULT_TEMPLATE)
        self.assertFalse(cfg.quicktime_utc)
        self.assertEqual(cfg.batch_files, 200)

    def test_local_target_requires_root(self) -> None:
        old = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = self.root
        try:
            xdg_cfg_dir = os.path.join(self.root, "mdma")
            os.makedirs(xdg_cfg_dir, exist_ok=True)
            with open(os.path.join(xdg_cfg_dir, "config.toml"), "w") as fh:
                fh.write("[profiles.default.target]\nkind = 'local'\n")
            with self.assertRaisesRegex(ConfigError, "target.root"):
                load_config("default", None)
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old

    def test_missing_profile_is_an_error(self) -> None:
        self.profile_config("[profiles.a.target]\nkind = 'local'\nroot = '/x'\n")
        with self.assertRaisesRegex(ConfigError, "not found"):
            load_config("nope", self.path("config.toml"))

    def test_unknown_top_level_key_names_the_key(self) -> None:
        self.write_config("version = 1\nfortune = true\n")
        with self.assertRaisesRegex(ConfigError, "fortune"):
            load_config("default", self.path("config.toml"))

    def test_unknown_profile_key_names_the_key(self) -> None:
        self.profile_config(
            "[profiles.a.target]\nkind = 'local'\nroot = '/x'\ncolour = 'red'\n"
        )
        with self.assertRaisesRegex(ConfigError, "target.colour"):
            load_config("a", self.path("config.toml"))

    def test_invalid_type_names_the_key(self) -> None:
        self.profile_config("[profiles.a.transfer]\nbatch_files = 'many'\n")
        with self.assertRaisesRegex(ConfigError, "transfer.batch_files"):
            load_config("a", self.path("config.toml"))

    def test_invalid_template_is_a_configuration_error(self) -> None:
        self.profile_config("[profiles.a.naming]\ntemplate = '{taken:%{}}'\n")
        with self.assertRaisesRegex(ConfigError, "template"):
            load_config("a", self.path("config.toml"))

    def test_invalid_target_kind_is_an_error(self) -> None:
        self.profile_config("[profiles.a.target]\nkind = 'carrier-pigeon'\n")
        with self.assertRaisesRegex(ConfigError, "target.kind"):
            load_config("a", self.path("config.toml"))

    def test_ssh_requires_host(self) -> None:
        self.profile_config("[profiles.a.target]\nkind = 'ssh'\nroot = '/x'\n")
        with self.assertRaisesRegex(ConfigError, "target.host"):
            load_config("a", self.path("config.toml"))

    def test_nfs_requires_export_format(self) -> None:
        self.profile_config(
            "[profiles.a.target]\nkind = 'nfs'\nroot = '/mnt/archive'\n"
            "host = 'archive-host'\nserver_root = '/srv/archive'\n"
            "export = 'just-a-host'\n"
        )
        with self.assertRaisesRegex(ConfigError, "host:/path"):
            load_config("a", self.path("config.toml"))

    def test_nfs_requires_mount_ssh_and_server_root(self) -> None:
        self.profile_config("[profiles.a.target]\nkind = 'nfs'\nexport = 'server:/export'\n")
        with self.assertRaisesRegex(ConfigError, "target.root"):
            load_config("a", self.path("config.toml"))
        self.profile_config(
            "[profiles.a.target]\nkind = 'nfs'\nroot = '/mnt/archive'\n"
            "export = 'server:/export'\n"
        )
        with self.assertRaisesRegex(ConfigError, "target.host"):
            load_config("a", self.path("config.toml"))
        self.profile_config(
            "[profiles.a.target]\nkind = 'nfs'\nroot = '/mnt/archive'\n"
            "host = 'archive-host'\nexport = 'server:/export'\n"
        )
        with self.assertRaisesRegex(ConfigError, "server_root"):
            load_config("a", self.path("config.toml"))

    def test_nfs_relative_root_must_be_normalized(self) -> None:
        self.profile_config(
            "[profiles.a.target]\nkind = 'nfs'\nroot = '/mnt/archive'\n"
            "host = 'archive-host'\nserver_root = '/srv/archive'\n"
            "export = 'server:/export'\nrelative_root = '../escape'\n"
        )
        with self.assertRaisesRegex(ConfigError, "relative_root"):
            load_config("a", self.path("config.toml"))

    def test_nfs_target_resolves_with_a_backend(self) -> None:
        self.profile_config(
            "[profiles.a.target]\nkind = 'nfs'\nroot = '/mnt/archive'\n"
            "host = 'archive-host'\nserver_root = '/srv/archive'\n"
            "export = 'server:/export/media'\n"
        )
        cfg = load_config("a", self.path("config.toml"))
        self.assertEqual(cfg.unresolved_backends(), [])
        self.assertEqual(cfg.target.server_root, "/srv/archive")

    def test_convert_policy_requires_source_timezone(self) -> None:
        self.profile_config(
            "[profiles.a.target]\nkind = 'local'\nroot = '/x'\n"
            "[profiles.a.time]\ntimezone_policy = 'convert'\n"
        )
        with self.assertRaisesRegex(ConfigError, "source_timezone"):
            load_config("a", self.path("config.toml"))

    def test_unknown_timezone_is_an_error(self) -> None:
        self.profile_config("[profiles.a.time]\nsource_timezone = 'Mars/Olympus'\n")
        with self.assertRaisesRegex(ConfigError, "time zone"):
            load_config("a", self.path("config.toml"))

    def test_precedence_cli_over_profile_over_global(self) -> None:
        self.write_config(
            "version = 1\n"
            "[global.target]\n"
            'root = "/global/root"\n'
            "[global.naming]\n"
            'template = "global-{original_stem}.{ext}"\n'
            "[profiles.a.target]\n"
            'root = "/profile/root"\n'
        )
        cfg = load_config("a", self.path("config.toml"))
        self.assertEqual(cfg.target.root, "/profile/root")
        self.assertEqual(cfg.template, "global-{original_stem}.{ext}")
        cfg = load_config(
            "a",
            self.path("config.toml"),
            {"target": {"root": "/cli/root"}, "naming": {"template": "cli-{original_stem}.{ext}"}},
        )
        self.assertEqual(cfg.target.root, "/cli/root")
        self.assertEqual(cfg.template, "cli-{original_stem}.{ext}")

    def test_cli_override_visible_in_resolved_plan_config(self) -> None:
        self.write_config(self.local_profile("/profile/root"))
        cfg = load_config("test", self.path("config.toml"), {"target": {"root": "/cli/root"}})
        self.assertEqual(cfg.resolved()["target"]["root"], "/cli/root")

    def test_default_path_uses_xdg(self) -> None:
        old = os.environ.get("XDG_CONFIG_HOME")
        try:
            os.environ["XDG_CONFIG_HOME"] = "/xdg"
            self.assertEqual(str(default_config_path()), "/xdg/mdma/config.toml")
        finally:
            if old is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = old

    def test_time_override_validation(self) -> None:
        self.profile_config(
            "[[profiles.a.time.overrides]]\nmatch = 'x'\ntaken = 'not a date'\n"
        )
        with self.assertRaisesRegex(ConfigError, "taken"):
            load_config("a", self.path("config.toml"))
