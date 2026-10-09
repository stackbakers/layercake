"""Documented local-target preflight messages remain grounded in the code."""

from __future__ import annotations

import os
from unittest.mock import patch

from tests.helpers import BaseCase

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DocsTargetCase(BaseCase):
    def test_cli_preflight_errors_match_documentation(self) -> None:
        docs = open(os.path.join(REPO, "docs", "mdma-cli.md"), encoding="utf-8").read()
        normalized_docs = " ".join(docs.split())
        for message in (
            "target root must be an absolute path",
            "target path contains a symlink component",
            "target root is not a directory",
            "network-mounted target filesystem",
            "target lacks required durability capabilities:",
            "source is already claimed by another mdma process:",
        ):
            self.assertIn(message, normalized_docs)

        with patch("mdma.targets.filesystem_type", return_value="nfs4"):
            code, _out, err = self.run_cli("doctor", self.root)
        self.assertEqual(code, 2)
        self.assertIn("network-mounted target filesystem 'nfs4' is not supported", err)

    def test_target_command_requirements_are_documented(self) -> None:
        docs = open(os.path.join(REPO, "docs", "mdma-cli.md"), encoding="utf-8").read()
        normalized_docs = " ".join(docs.split())
        for phrase in (
            "mdma init-target TARGET",
            "mdma doctor TARGET",
            "stable target UUID",
            "does not create probes",
            "trusted archive root",
        ):
            self.assertIn(phrase, normalized_docs)

    def test_documented_copy_phases_match_backend_integration_cases(self) -> None:
        docs = open(os.path.join(REPO, "docs", "mdma-cli.md"), encoding="utf-8").read()
        normalized_docs = " ".join(docs.split())
        for phrase in (
            ".mdma/staging/<job-uuid>/<attempt-uuid>/data",
            "bounded 8 MiB default buffer",
            "no-replace hardlink",
            "not confirmed",
            "fresh full source hash",
            "archive/2026/media.bin",
            "same-size corruption",
        ):
            self.assertIn(phrase, normalized_docs)

    def test_nfs_target_requirements_are_documented(self) -> None:
        """NFS mappings, mount policy and recovery stay grounded in the code."""

        cli = open(os.path.join(REPO, "docs", "mdma-cli.md"), encoding="utf-8").read()
        normalized_cli = " ".join(cli.split())
        for phrase in (
            "NFS target requirements",
            "`root` is the absolute client mount path",
            "expected NFS export",
            "`server_root` is the absolute server-side root",
            "two-way challenge",
            "reads it back through SSH",
            "`soft` or `softerr` are rejected as unsupported",
            "never runs for `doctor`, `scan` or `import --dry-run`",
            "never writes below an unmounted mountpoint",
            "matches the source never replaces the server-side comparison",
            "supervised worker processes",
            "the cancellation remains pending",
            "unprivileged development container cannot mount NFS",
            "the controller itself issues no NFS syscall",
            "kernel mount identity (its mount ID) against the pinned mount",
            "rejected even when it shares the filesystem device",
            "must name the real mount point rather than a symlink to it",
            "never ranks stacked mounts by identifier or list order",
            "a path covered by more than one mount is refused as ambiguous",
            "an over-mounted parent hides the bound archive below it",
            "mounted for the first time on a previously unmounted parent directory",
            "no longer visible on the client and the binding is refused",
            "read-only `eligible` audit behaves the same way",
            "replaced mid-run stops the confirmation",
            "rolled back completely so a failed mount leaves no export entry",
        ):
            self.assertIn(phrase, normalized_cli)

        schema = open(
            os.path.join(REPO, "docs", "profile-schema.md"), encoding="utf-8"
        ).read()
        normalized_schema = " ".join(schema.split())
        for phrase in (
            "NFS target notes",
            "`server_root`",
            "`relative_root`",
            "the expected NFS export as the kernel reports it",
            "requires an `nfs`/`nfs4` filesystem with the exact configured export",
        ):
            self.assertIn(phrase, normalized_schema)

    def test_documented_nfs_example_profile_is_valid(self) -> None:
        """The profile schema documents a profile mdma accepts."""

        config = self.write_config(
            "version = 1\n"
            "[profiles.archive-nfs.target]\n"
            'kind = "nfs"\n'
            'root = "/mnt/archive"\n'
            'export = "nfs-server:/srv/archive"\n'
            'host = "archive-host"\n'
            'server_root = "/srv/archive"\n'
        )
        from mdma.config import load_config

        cfg = load_config("archive-nfs", config)
        self.assertEqual(cfg.target.kind, "nfs")
        self.assertEqual(cfg.target.root, "/mnt/archive")
        self.assertEqual(cfg.target.export, "nfs-server:/srv/archive")
        self.assertEqual(cfg.target.server_root, "/srv/archive")

    def test_audit_commands_are_documented(self) -> None:
        """Archive-audit commands stay grounded in the command documentation."""
        docs = open(os.path.join(REPO, "docs", "mdma-cli.md"), encoding="utf-8").read()
        normalized_docs = " ".join(docs.split())
        for phrase in (
            "mdma index-target --profile NAME",
            "mdma verify JOB_ID [--profile NAME] [--recover-state] [--json]",
            "mdma eligible SOURCE --profile NAME",
            "candidates, never evidence",
            "it never creates capture receipts by itself",
            "the importer falls back to copying to its planned destination",
            "through the normal target receipt protocol",
            "never inside `.mdma`",
            "never redirects or reselects the audited target",
            "re-validates the target receipts on every call",
            "status `recovered-incomplete`",
            "the automatic one performed by `eligible`",
            "durably recorded in the local journal",
            "lifted only when the same receipt parses successfully again",
            "and its mappings are confirmed present in",
            "A receipt that merely parses while a source-key filter skips importing it keeps the",
            "removing a damaged receipt keeps the job restricted",
            "the final source inventory taken at the end of the audit",
            "`inventory_changed_during_audit` reports a change",
            "reported as unrestricted success",
            "`recover_rejections` with `current: false`",
            "invalidates the whole group",
            "prevent an unrestricted whole-card claim",
            "observation at `checked_at`, not a lock on the future",
            "mdma neither deletes files nor offers a deletion command",
            "only a durable receipt paired with fresh verification does",
            "as `unstable` — unstable entries are never stored",
            "replaced` (different size",
            "corrupted` (same size, different bytes)",
        ):
            self.assertIn(phrase, normalized_docs)

    def test_recovery_documentation_matches_journal_fixtures(self) -> None:
        docs = open(os.path.join(REPO, "docs", "mdma-cli.md"), encoding="utf-8").read()
        normalized_docs = " ".join(docs.split())
        for phrase in (
            "mdma status JOB_ID --json",
            "mdma resume JOB_ID --json",
            "status` is deliberately historical",
            "after publication",
            "after receipt creation",
            "local journal commit",
            "during a partial transfer",
            "source inventory changed while the import was running",
            "mdma.progress-event",
        ):
            self.assertIn(phrase, normalized_docs)

    def test_ssh_target_requirements_are_documented(self) -> None:
        """SSH setup, mandatory utilities and trust assumptions stay documented."""
        docs = open(os.path.join(REPO, "docs", "mdma-cli.md"), encoding="utf-8").read()
        normalized_docs = " ".join(docs.split())
        for phrase in (
            "SSH target requirements",
            "StrictHostKeyChecking=yes",
            "BatchMode=yes",
            "No helper, daemon, Python, rsync or mdma installation is required",
            "queried by capability probes rather than trusted from a version label",
            "no helper automatically.",
            "complete server-side bytes are read back and hashed",
            "never target verification",
            "command-substitution text stay literal",
            "reported as indeterminate and never as success",
            "trusts the server account and the target directory owners",
        ):
            self.assertIn(phrase, normalized_docs)

    def test_profile_schema_marks_ssh_and_nfs_as_implemented(self) -> None:
        schema = open(
            os.path.join(REPO, "docs", "profile-schema.md"), encoding="utf-8"
        ).read()
        normalized = " ".join(schema.split())
        self.assertIn("`local`, `ssh` and `nfs` all have implemented backends", normalized)
        self.assertIn("ssh roots are absolute paths on the server", normalized)
        self.assertIn("passed to `ssh` unchanged", normalized)
        self.assertIn("nfs roots are the absolute client mount path", normalized)
