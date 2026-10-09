"""Fresh audits, deletion eligibility and receipt-based state recovery.

Covers the archive-audit tasks 2.1, 2.2, 2.3, 3.1, 3.2 and 3.3: verify reads
complete current destination bytes, eligible requires durable receipts plus
fresh verification of every current group member, recovery imports only
supported well-formed receipts, and no index entry or historical receipt ever
authorizes eligibility by itself.
"""

from __future__ import annotations

import hashlib
import json
import os
import unittest
import uuid
from unittest.mock import patch

from mdma.local_target import initialize_local_target
from mdma.models import encode_path
from mdma.source_claim import SourceClaim
from mdma.state import StateStore
from mdma.targets import LocalTargetBackend, TargetError
from tests.helpers import BaseCase, write

MEDIA = b"card media bytes 0001"
CORRUPT = b"card media bytes XXX1"
SIDECAR = b"<xmp>sidecar</xmp>"
TAKEN = (
    "[[profiles.test.time.overrides]]\n"
    r"match = '[^/]+\.ARW'" + "\n"
    'taken = "2026-10-07 14:23:51"\n'
    'offset = "+02:00"\n'
)


def encode(value: bytes) -> dict:
    return encode_path(value)


class AuditCase(BaseCase):
    def store(self) -> StateStore:
        return StateStore(os.path.join(self.root, "state-home", "mdma", "state.sqlite3"))

    def state_db(self) -> str:
        return os.path.join(self.root, "state-home", "mdma", "state.sqlite3")

    def environment(self) -> dict[str, str]:
        runtime = self.path("runtime")
        os.makedirs(runtime, mode=0o700, exist_ok=True)
        return {
            "XDG_STATE_HOME": self.path("state-home"),
            "XDG_RUNTIME_DIR": runtime,
        }

    def make_target(self, name: str = "target") -> str:
        target = self.path(name)
        os.makedirs(target)
        initialize_local_target(target)
        return target

    def config(self, target: str) -> str:
        return self.write_config(self.local_profile(target, extra=TAKEN))

    def setup_import(
        self, files: dict[str, bytes] | None = None, target: str | None = None
    ) -> tuple[str, str, str]:
        target = target or self.make_target()
        files = files or {"card/DSC0001.ARW": MEDIA, "card/DSC0001.ARW.xmp": SIDECAR}
        src = self.make_source(files)
        cfg = self.config(target)
        with patch.dict(os.environ, self.environment()):
            code, out, err = self.run_cli(
                "import", src, "--profile", "test", "--config", cfg, "--json"
            )
        self.assertEqual(err, "")
        result = json.loads(out)
        self.assertEqual(result["status"], "completed", out)
        return result["job_id"], src, target

    def run_json(self, *args: str) -> tuple[int, dict, str]:
        with patch.dict(os.environ, self.environment()):
            code, out, err = self.run_cli(*args)
        payload = json.loads(out) if out.strip() else {}
        return code, payload, err

    # ------------------------------------------------------------------
    # Task 2.1: verify JOB
    # ------------------------------------------------------------------

    def test_verify_reports_current_files_as_verified(self) -> None:
        job_id, src, target = self.setup_import()
        code, result, err = self.run_json("verify", job_id, "--json")
        self.assertEqual(err, "")
        self.assertEqual(code, 0)
        self.assertEqual(result["schema"], "mdma.verify-result")
        self.assertFalse(result["historical"])
        self.assertTrue(result["current"])
        self.assertEqual(result["counts"], {"verified": 2})
        self.assertIn("checked_at", result)
        for entry in result["files"]:
            self.assertEqual(entry["status"], "verified")
            self.assertEqual(entry["observed"]["sha256"], entry["expected"]["sha256"])

    def test_verify_detects_same_size_corruption_with_preserved_mtime(self) -> None:
        job_id, src, target = self.setup_import()
        media = os.path.join(target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw")
        before_stat = os.stat(media)
        with open(media, "r+b") as stream:
            stream.write(CORRUPT)
        os.utime(media, ns=(before_stat.st_atime_ns, before_stat.st_mtime_ns))
        self.assertEqual(os.stat(media).st_size, before_stat.st_size)
        self.assertEqual(os.stat(media).st_mtime_ns, before_stat.st_mtime_ns)

        receipts_before = self.receipt_bytes(target)

        code, result, err = self.run_json("verify", job_id, "--json")
        self.assertEqual(code, 3)
        self.assertEqual(result["counts"], {"corrupted": 1, "verified": 1})
        self.assertFalse(result["current"])
        # Historical receipts are never rewritten by an audit.
        self.assertEqual(self.receipt_bytes(target), receipts_before)

    def test_verify_reports_missing_replaced_and_unreadable(self) -> None:
        media_name = "2026/10/07/2026-10-07T14-23-51_DSC0001.arw"
        job_id, src, target = self.setup_import()

        os.unlink(os.path.join(target, media_name))
        code, result, _ = self.run_json("verify", job_id, "--json")
        self.assertEqual(code, 3)
        self.assertEqual(result["counts"], {"missing": 1, "verified": 1})

        # Replaced by a different image: size differs from the evidence.
        replaced = os.path.join(target.encode(), media_name.encode())
        write(replaced, b"completely different replacement bytes")
        code, result, _ = self.run_json("verify", job_id, "--json")
        self.assertEqual(code, 3)
        self.assertEqual(result["counts"], {"replaced": 1, "verified": 1})

        if os.geteuid() == 0:
            self.skipTest("running as root: chmod 000 does not block root")
        os.chmod(replaced, 0o000)
        try:
            code, result, _ = self.run_json("verify", job_id, "--json")
            self.assertEqual(code, 3)
            self.assertEqual(result["counts"].get("unreadable"), 1)
        finally:
            os.chmod(replaced, 0o644)

    def test_verify_rejects_foreign_target_identity(self) -> None:
        job_id, src, target = self.setup_import()
        other = self.make_target("other-target")
        code, _result, err = self.run_json(
            "verify", job_id, "--profile", "test", "--config", self.config(other),
            "--json",
        )
        self.assertEqual(code, 2)
        self.assertIn("different target identity", err)
        # The genuine target still verifies.
        code, result, err = self.run_json(
            "verify", job_id, "--profile", "test", "--config", self.config(target),
            "--json",
        )
        self.assertEqual(code, 0)
        self.assertTrue(result["current"])

    def test_verify_records_observations_in_local_journal(self) -> None:
        job_id, src, target = self.setup_import()
        media = os.path.join(target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw")
        with open(media, "r+b") as stream:
            stream.write(CORRUPT)
        self.run_json("verify", job_id, "--json")

        from mdma.audit import latest_observations

        latest = latest_observations(self.store(), job_id)
        destinations = {
            payload["destination_path"]["display"]: payload for payload in latest.values()
        }
        corrupted = destinations["2026/10/07/2026-10-07T14-23-51_DSC0001.arw"]
        self.assertEqual(corrupted["status"], "corrupted")

        connection = self.store().connect()
        try:
            rows = connection.execute(
                "SELECT count(*) FROM audit_observations WHERE job_id=?", (job_id,)
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(rows[0], 2)

    # ------------------------------------------------------------------
    # Tasks 3.1 / 3.2: recovery and receipt validation
    # ------------------------------------------------------------------

    def receipt_bytes(self, target: str) -> dict[str, bytes]:
        out: dict[str, bytes] = {}
        receipt_root = os.path.join(target, ".mdma", "receipts")
        for directory, _subdirs, names in os.walk(receipt_root):
            for name in sorted(names):
                path = os.path.join(directory, name)
                out[os.path.relpath(path, receipt_root)] = open(path, "rb").read()
        return out

    def test_recover_state_after_local_database_loss(self) -> None:
        job_id, src, target = self.setup_import()
        # Corrupt the destination *before* the audit so recovery must not
        # silently bless historical evidence.
        media = os.path.join(target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw")
        with open(media, "r+b") as stream:
            stream.write(CORRUPT)

        os.unlink(self.state_db())
        code, _result, err = self.run_json("verify", job_id, "--json")
        self.assertEqual(code, 2)
        self.assertIn("--recover-state", err)

        code, result, err = self.run_json(
            "verify", job_id, "--profile", "test", "--config", self.config(target),
            "--recover-state", "--json",
        )
        self.assertEqual(err, "")
        self.assertTrue(result["recovered"])
        # Mappings are recovered, but the audit still reports the truth.
        self.assertEqual(result["counts"], {"corrupted": 1, "verified": 1})
        self.assertEqual(code, 3)
        # With state rebuilt, the plain form works again.
        code, result, _ = self.run_json("verify", job_id, "--json")
        self.assertEqual(result["recovered"], False)
        self.assertEqual(code, 3)

    def test_recovery_rejects_malformed_unsafe_and_foreign_receipts(self) -> None:
        target = self.make_target()
        job_id = str(uuid.uuid4())
        receipt_dir = os.path.join(target, ".mdma", "receipts", job_id, "badgroup")
        os.makedirs(receipt_dir)

        def receipt_file(name: str, payload: bytes) -> None:
            write(os.path.join(receipt_dir.encode(), name.encode()), payload)

        receipt_file("not-json.json", b"{definitely not json")
        receipt_file(
            "unsupported-schema.json",
            json.dumps({"schema": "other.schema", "version": 1}).encode(),
        )
        receipt_file(
            "unsupported-version.json",
            json.dumps({"schema": "mdma.group-receipt", "version": 99}).encode(),
        )
        base_receipt = {
            "schema": "mdma.group-receipt",
            "version": 1,
            "job_id": job_id,
            "group_id": "g0",
            "target_uuid": "00000000-0000-0000-0000-00000000000f",
            "source_descriptor": {
                "root": encode(b"/card"),
                "identity_method": "root-path",
                "filesystem_uuid": None,
                "source_key": "abc123",
            },
            "effective_config": {
                "target": {"kind": "local", "root": "/x"},
                "rules": {"exclude_globs": []},
            },
            "members": [
                {
                    "source_path": encode(b"card/DSC0001.ARW"),
                    "destination_path": encode(b"../escape.arw"),
                    "size": 3,
                    "sha256": hashlib.sha256(b"abc").hexdigest(),
                    "verified_at": "2026-01-01T00:00:00+00:00",
                }
            ],
            "receipt_created_at": "2026-01-01T00:00:00+00:00",
        }
        receipt_file("unsafe-path.json", json.dumps(base_receipt).encode())
        foreign = dict(base_receipt)
        foreign["group_id"] = "g1"
        receipt_file("foreign-target.json", json.dumps(foreign).encode())

        code, _result, err = self.run_json(
            "verify", job_id, "--profile", "test",
            "--config", self.config(target), "--recover-state",
        )
        self.assertEqual(code, 2)
        self.assertIn("no supported receipt", err)
        # Nothing was imported into local state.
        connection = self.store().connect()
        try:
            for table in ("jobs", "groups", "inventory_entries", "receipts"):
                count = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                self.assertEqual(count, 0, table)
        finally:
            connection.close()

    def test_recorded_configuration_is_never_used_to_redirect(self) -> None:
        target = self.make_target()
        # A decoy archive elsewhere holds byte-identical content at the
        # recorded relative path. Recorded configuration must never redirect
        # the audit there.
        decoy_root = self.path("decoy-archive")
        write(
            os.path.join(decoy_root.encode(), b"decoy/DSC0001.ARW"),
            MEDIA,
        )
        job_id = str(uuid.uuid4())
        diagnosis_target_uuid = json.load(
            open(os.path.join(target, ".mdma", "target.json"))
        )["target_uuid"]
        receipt = {
            "schema": "mdma.group-receipt",
            "version": 1,
            "job_id": job_id,
            "group_id": "gdecoy",
            "target_uuid": diagnosis_target_uuid,
            "source_descriptor": {
                "root": encode(b"/card"),
                "identity_method": "root-path",
                "filesystem_uuid": None,
                "source_key": "abc123",
            },
            "effective_config": {
                "target": {"kind": "local", "root": decoy_root},
                "rules": {"exclude_globs": []},
            },
            "members": [
                {
                    "source_path": encode(b"card/DSC0001.ARW"),
                    "destination_path": encode(b"decoy/DSC0001.ARW"),
                    "size": len(MEDIA),
                    "sha256": hashlib.sha256(MEDIA).hexdigest(),
                    "verified_at": "2026-01-01T00:00:00+00:00",
                }
            ],
            "receipt_created_at": "2026-01-01T00:00:00+00:00",
        }
        receipt_dir = os.path.join(target, ".mdma", "receipts", job_id, "gkey")
        os.makedirs(receipt_dir)
        write(
            os.path.join(receipt_dir.encode(), b"attempt.json"),
            (json.dumps(receipt) + "\n").encode(),
        )

        code, result, err = self.run_json(
            "verify", job_id, "--profile", "test", "--config", self.config(target),
            "--recover-state", "--json",
        )
        self.assertEqual(err, "")
        self.assertTrue(result["recovered"])
        # The audit read the configured target, where the path is missing;
        # the decoy archive was never consulted and stays untouched.
        self.assertEqual(result["counts"], {"missing": 1})
        self.assertEqual(code, 3)
        self.assertTrue(
            os.path.exists(os.path.join(decoy_root, "decoy", "DSC0001.ARW"))
        )

    # ------------------------------------------------------------------
    # Tasks 2.2 / 2.3: eligible
    # ------------------------------------------------------------------

    def test_eligible_after_fully_verified_import(self) -> None:
        job_id, src, target = self.setup_import()

        def manifest(root: str) -> dict[str, bytes]:
            out: dict[str, bytes] = {}
            for directory, subdirs, names in os.walk(root):
                subdirs[:] = [d for d in subdirs if d != ".mdma"]
                for name in names:
                    path = os.path.join(directory, name)
                    with open(path, "rb") as stream:
                        out[os.path.relpath(path, root)] = stream.read()
            return out

        source_before = manifest(src)
        target_before = manifest(target)
        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(err, "")
        self.assertEqual(code, 0)
        # The audit is read-only: source and archive media are unchanged.
        self.assertEqual(manifest(src), source_before)
        self.assertEqual(manifest(target), target_before)
        self.assertEqual(result["schema"], "mdma.eligibility-result")
        self.assertIn("checked_at", result)
        self.assertEqual(len(result["eligible"]), 2)
        self.assertEqual(result["ineligible"], [])
        self.assertEqual(result["unresolved"], [])
        self.assertTrue(result["whole_card_covered"])
        for entry in result["eligible"]:
            self.assertIsNotNone(entry["target_path"])
            self.assertEqual(entry["sha256"], hashlib.sha256(
                MEDIA if entry["source_path"]["display"].endswith(".ARW") else SIDECAR
            ).hexdigest())
            self.assertIsNotNone(entry["evidence"]["job_id"])

    def test_incomplete_group_blocks_every_member(self) -> None:
        job_id, src, target = self.setup_import()
        sidecar = os.path.join(
            target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw.xmp"
        )
        os.unlink(sidecar)
        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(code, 3)
        self.assertEqual(result["eligible"], [])
        self.assertEqual(len(result["ineligible"]), 2)
        for entry in result["ineligible"]:
            self.assertTrue(entry["reasons"])

    def test_unavailable_target_offers_nothing_as_eligible(self) -> None:
        job_id, src, target = self.setup_import()
        os.rename(target, target + ".moved")
        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(code, 2)
        self.assertEqual(result, {})
        self.assertIn("error", err.lower())

    def test_reused_card_path_gets_no_eligibility_from_prior_receipt(self) -> None:
        job_id, src, target = self.setup_import()
        media = os.path.join(src, "card", "DSC0001.ARW")
        with open(media, "wb") as stream:
            stream.write(b"a totally different new image")
        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(code, 3)
        self.assertEqual(result["eligible"], [])
        by_source = {
            entry["source_path"]["display"]: entry for entry in result["ineligible"]
        }
        self.assertTrue(by_source["card/DSC0001.ARW"]["reasons"])
        self.assertTrue(by_source["card/DSC0001.ARW.xmp"]["reasons"])

    def test_changed_source_path_requires_new_import_receipt(self) -> None:
        job_id, src, target = self.setup_import()
        os.rename(
            os.path.join(src, "card", "DSC0001.ARW"),
            os.path.join(src, "card", "DSC0999.ARW"),
        )
        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(code, 3)
        self.assertEqual(result["eligible"], [])
        by_source = {
            entry["source_path"]["display"]: entry for entry in result["ineligible"]
        }
        self.assertTrue(by_source["card/DSC0999.ARW"]["reasons"])

    def test_additional_sidecar_requires_receipt_covering_current_group(self) -> None:
        job_id, src, target = self.setup_import(
            {"card/DSC0001.ARW": MEDIA}
        )
        write(os.path.join(src.encode(), b"card/DSC0001.ARW.xmp"), SIDECAR)
        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(code, 3)
        self.assertEqual(result["eligible"], [])
        by_source = {
            entry["source_path"]["display"]: entry for entry in result["ineligible"]
        }
        self.assertTrue(by_source["card/DSC0001.ARW"]["reasons"])
        self.assertTrue(by_source["card/DSC0001.ARW.xmp"]["reasons"])

    def test_replaced_identical_target_requires_current_persistence(self) -> None:
        job_id, src, target = self.setup_import()
        from mdma.audit import eligible_source
        from mdma.config import load_config

        cfg = load_config("test", self.config(target))

        def failing_sync(self_backend, relative_path):
            raise TargetError("synchronization with the archive failed")

        with patch.object(LocalTargetBackend, "sync_existing", failing_sync):
            result = eligible_source(
                self.store(),
                LocalTargetBackend(cfg.target.root),
                os.fsencode(src),
                cfg,
            )
        self.assertEqual(result["eligible"], [])
        self.assertEqual(len(result["ineligible"]), 2)
        for entry in result["ineligible"]:
            self.assertTrue(
                any("failed current verification" in reason for reason in entry["reasons"])
            )

    def test_unknown_files_stay_outstanding_not_eligible_claim(self) -> None:
        job_id, src, target = self.setup_import(
            {"card/DSC0001.ARW": MEDIA, "card/README.TXT": b"notes"}
        )
        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(code, 4)
        self.assertEqual(len(result["eligible"]), 1)
        outstanding = result["unresolved"][0]
        self.assertEqual(outstanding["source_path"]["display"], "card/README.TXT")
        # Non-media stays outstanding whether the registry or ExifTool
        # classifies it; either way it blocks a whole-card claim.
        self.assertIn(outstanding["classification"], ("unknown", "unsupported"))
        self.assertFalse(result["whole_card_covered"])

    def test_eligible_holds_the_source_claim(self) -> None:
        job_id, src, target = self.setup_import()
        with patch.dict(os.environ, self.environment()):
            with SourceClaim(os.fsencode(src)):
                code, _result, err = self.run_json(
                    "eligible", src, "--profile", "test", "--config",
                    self.config(target), "--json",
                )
        self.assertEqual(code, 3)
        self.assertIn("source is already claimed", err)

    def test_eligible_recovers_receipts_after_state_loss(self) -> None:
        job_id, src, target = self.setup_import()
        os.unlink(self.state_db())
        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(err, "")
        self.assertEqual(code, 0)
        self.assertEqual(len(result["eligible"]), 2)
        self.assertEqual(result["recover_rejections"], [])

    def test_source_change_during_audit_blocks_the_whole_group(self) -> None:
        """Members verified earlier are re-checked before the group is approved."""
        job_id, src, target = self.setup_import()
        from mdma import audit as audit_module
        from mdma.audit import eligible_source
        from mdma.config import load_config

        cfg = load_config("test", self.config(target))
        media = os.path.join(src, "card", "DSC0001.ARW")
        original = audit_module.verify_existing_candidate

        def mutate_after_verify(backend, source_path, destination_path, *args, **kwargs):
            result = original(backend, source_path, destination_path, *args, **kwargs)
            # Mutate the image while the sidecar is being verified: the
            # earlier member's evidence must not survive the audit.
            with open(media, "r+b") as stream:
                stream.write(b"mutated during the audit!!")
            return result

        with patch.object(
            audit_module, "verify_existing_candidate", mutate_after_verify
        ):
            result = eligible_source(
                self.store(),
                LocalTargetBackend(cfg.target.root),
                os.fsencode(src),
                cfg,
            )
        self.assertEqual(result["eligible"], [])
        self.assertEqual(len(result["ineligible"]), 2)
        self.assertFalse(result["whole_card_covered"])
        reasons = " | ".join(
            reason for entry in result["ineligible"] for reason in entry["reasons"]
        )
        self.assertIn("source changed while the audit was running", reasons)

    def test_group_membership_change_during_audit_blocks_the_group(self) -> None:
        job_id, src, target = self.setup_import()
        from mdma import audit as audit_module
        from mdma.audit import eligible_source
        from mdma.config import load_config

        cfg = load_config("test", self.config(target))
        original = audit_module.verify_existing_candidate
        new_member = os.path.join(src, "card", "DSC0001.MP4")

        def add_member_during_verify(backend, source_path, destination_path, *args, **kwargs):
            # A new same-stem media file appears during the audit: the
            # audited group membership is no longer the current grouping.
            with open(new_member, "wb") as stream:
                stream.write(b"a video recorded onto the card mid-audit")
            return original(backend, source_path, destination_path, *args, **kwargs)

        with patch.object(
            audit_module, "verify_existing_candidate", add_member_during_verify
        ):
            result = eligible_source(
                self.store(),
                LocalTargetBackend(cfg.target.root),
                os.fsencode(src),
                cfg,
            )
        self.assertEqual(result["eligible"], [])
        reasons = " | ".join(
            reason for entry in result["ineligible"] for reason in entry["reasons"]
        )
        self.assertIn("group membership changed while the audit was running", reasons)

    def test_unknown_file_during_audit_blocks_whole_card_claim(self) -> None:
        """The whole-card claim reflects the final inventory, not the initial one."""
        job_id, src, target = self.setup_import()
        from mdma import audit as audit_module
        from mdma.audit import eligible_source
        from mdma.config import load_config

        cfg = load_config("test", self.config(target))
        original = audit_module.verify_existing_candidate

        def add_notes_during_verify(backend, source_path, destination_path, *args, **kwargs):
            with open(os.path.join(src, "card", "new-notes.txt"), "wb") as stream:
                stream.write(b"appeared during the audit")
            return original(backend, source_path, destination_path, *args, **kwargs)

        with patch.object(
            audit_module, "verify_existing_candidate", add_notes_during_verify
        ):
            result = eligible_source(
                self.store(),
                LocalTargetBackend(cfg.target.root),
                os.fsencode(src),
                cfg,
            )
        # The audited group stays individually eligible, but the final
        # inventory sees the new unknown file.
        self.assertEqual(len(result["eligible"]), 2)
        self.assertEqual(result["ineligible"], [])
        displays = [entry["source_path"]["display"] for entry in result["unresolved"]]
        self.assertIn("card/new-notes.txt", displays)
        self.assertTrue(result["inventory_changed_during_audit"])
        self.assertFalse(result["whole_card_covered"])

    def test_partial_recovery_persists_across_repeated_calls(self) -> None:
        job_id, src, target = self.setup_import(
            {
                "card/a/DSC0001.ARW": b"first image bytes",
                "card/b/DSC0001.ARW": b"second image bytes",
            }
        )
        self.corrupt_one_receipt(target, job_id)
        os.unlink(self.state_db())
        recover_args = (
            "verify", job_id, "--profile", "test", "--config", self.config(target),
            "--recover-state", "--json",
        )

        code, first, err = self.run_json(*recover_args)
        self.assertEqual(err, "")
        self.assertEqual(code, 3)
        self.assertFalse(first["current"])
        self.assertEqual(len(first["recover_rejections"]), 1)

        # The identical second call must not lose the rejection just because
        # the job now exists locally.
        code, second, err = self.run_json(*recover_args)
        self.assertEqual(err, "")
        self.assertEqual(code, 3)
        self.assertFalse(second["current"])
        self.assertEqual(len(second["recover_rejections"]), 1)

        # A plain verify also keeps reporting the partially recovered state.
        code, third, err = self.run_json("verify", job_id, "--json")
        self.assertEqual(code, 3)
        self.assertFalse(third["current"])
        self.assertTrue(
            any("partially" in item for item in third["recover_rejections"])
        )

    def test_eligible_recovery_marker_survives_into_verify(self) -> None:
        """The automatic recovery inside eligible must persist partial state."""
        job_id, src, target = self.setup_import(
            {
                "card/a/DSC0001.ARW": b"first image bytes",
                "card/b/DSC0001.ARW": b"second image bytes",
            }
        )
        self.corrupt_one_receipt(target, job_id)
        os.unlink(self.state_db())

        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(len(result["recover_rejections"]), 1)
        self.assertEqual(code, 3)

        # The shared recovery path recorded the partial state, so a plain
        # verify cannot claim current success over unobserved evidence.
        code, result, err = self.run_json("verify", job_id, "--json")
        self.assertEqual(code, 3)
        self.assertFalse(result["current"])
        self.assertTrue(result["recover_rejections"])
        self.assertTrue(
            any("partially" in item for item in result["recover_rejections"])
        )

    def test_removed_receipt_does_not_lift_the_recovery_lock(self) -> None:
        """Only a successfully restored receipt lifts the recovery restriction."""
        job_id, src, target = self.setup_import(
            {
                "card/a/DSC0001.ARW": b"first image bytes",
                "card/b/DSC0001.ARW": b"second image bytes",
            }
        )
        receipt_root = os.path.join(target, ".mdma", "receipts", job_id)
        receipts = []
        for directory, _subdirs, names in os.walk(receipt_root):
            for name in sorted(names):
                receipts.append(os.path.join(directory, name))
        self.assertEqual(len(receipts), 2)
        with open(receipts[1], "rb") as stream:
            original = stream.read()
        with open(receipts[1], "r+b") as stream:
            stream.write(b"{corrupted receipt payload")
        os.unlink(self.state_db())
        recover_args = (
            "verify", job_id, "--profile", "test", "--config", self.config(target),
            "--recover-state", "--json",
        )

        code, first, err = self.run_json(*recover_args)
        self.assertEqual(err, "")
        self.assertEqual(code, 3)
        self.assertFalse(first["current"])

        # Removing the damaged receipt does not restore the missing mapping;
        # the durably recorded rejection keeps the job restricted.
        os.unlink(receipts[1])
        code, second, err = self.run_json(*recover_args)
        self.assertEqual(err, "")
        self.assertEqual(code, 3)
        self.assertFalse(second["current"])
        self.assertTrue(second["recover_rejections"])
        self.assertEqual(second["counts"], {"verified": 1})

        # Restoring a valid receipt at the same path lifts the restriction
        # and recovers the second file.
        with open(receipts[1], "wb") as stream:
            stream.write(original)
        code, third, err = self.run_json(*recover_args)
        self.assertEqual(err, "")
        self.assertEqual(code, 0)
        self.assertTrue(third["current"])
        self.assertEqual(third["counts"], {"verified": 2})
        self.assertEqual(third["recover_rejections"], [])

    def test_source_filter_does_not_lift_rejection_without_restoration(self) -> None:
        """A parsed but source-filtered receipt never deletes its rejection."""
        job_id, src, target = self.setup_import(
            {
                "card/a/DSC0001.ARW": b"first image bytes",
                "card/b/DSC0001.ARW": b"second image bytes",
            }
        )
        other_root = self.path("other-source")
        write(os.path.join(other_root.encode(), b"other/IMG_0001.ARW"), b"unrelated media")
        receipt_root = os.path.join(target, ".mdma", "receipts", job_id)
        receipts = []
        for directory, _subdirs, names in os.walk(receipt_root):
            for name in sorted(names):
                receipts.append(os.path.join(directory, name))
        self.assertEqual(len(receipts), 2)
        with open(receipts[1], "rb") as stream:
            original = stream.read()
        with open(receipts[1], "r+b") as stream:
            stream.write(b"{corrupted receipt payload")
        os.unlink(self.state_db())
        recover_args = (
            "verify", job_id, "--profile", "test", "--config", self.config(target),
            "--recover-state", "--json",
        )

        # Partial recovery records the rejection durably.
        code, first, err = self.run_json(*recover_args)
        self.assertEqual(err, "")
        self.assertEqual(code, 3)
        self.assertFalse(first["current"])

        # The receipt is repaired, but an eligible run for a DIFFERENT
        # source parses it without importing its mappings: the recorded
        # rejection must survive because the mappings stay absent.
        with open(receipts[1], "wb") as stream:
            stream.write(original)
        code, _result, err = self.run_json(
            "eligible", other_root, "--profile", "test",
            "--config", self.config(target), "--json",
        )
        self.assertEqual(err, "")
        self.assertEqual(code, 3)
        connection = self.store().connect()
        try:
            open_rejections = connection.execute(
                "SELECT count(*) FROM recovery_rejections WHERE job_id=?", (job_id,)
            ).fetchone()[0]
            status = connection.execute(
                "SELECT status FROM jobs WHERE job_id=?", (job_id,)
            ).fetchone()[0]
            entries = connection.execute(
                "SELECT count(*) FROM inventory_entries WHERE job_id=?", (job_id,)
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(open_rejections, 1)
        self.assertEqual(status, "recovered-incomplete")
        self.assertEqual(entries, 1)

        # Removing the repaired receipt again must not yield current success
        # over the still-missing mappings.
        os.unlink(receipts[1])
        code, third, err = self.run_json(*recover_args)
        self.assertEqual(err, "")
        self.assertEqual(code, 3)
        self.assertFalse(third["current"])
        self.assertTrue(third["recover_rejections"])
        self.assertEqual(third["counts"], {"verified": 1})

    def corrupt_one_receipt(self, target: str, job_id: str) -> None:
        receipt_root = os.path.join(target, ".mdma", "receipts", job_id)
        receipts = []
        for directory, _subdirs, names in os.walk(receipt_root):
            for name in sorted(names):
                receipts.append(os.path.join(directory, name))
        self.assertEqual(len(receipts), 2)
        with open(receipts[1], "r+b") as stream:
            stream.write(b"{corrupted receipt payload")

    def test_partial_recovery_does_not_report_unrestricted_success(self) -> None:
        job_id, src, target = self.setup_import(
            {
                "card/a/DSC0001.ARW": b"first image bytes",
                "card/b/DSC0001.ARW": b"second image bytes",
            }
        )
        self.corrupt_one_receipt(target, job_id)
        os.unlink(self.state_db())

        code, result, err = self.run_json(
            "verify", job_id, "--profile", "test", "--config", self.config(target),
            "--recover-state", "--json",
        )
        self.assertEqual(err, "")
        self.assertEqual(code, 3)
        self.assertTrue(result["recovered"])
        self.assertFalse(result["current"])
        self.assertEqual(len(result["recover_rejections"]), 1)
        self.assertEqual(result["counts"], {"verified": 1})
        self.assertTrue(
            any("receipt recovery rejected" in issue for issue in result["issues"])
        )

    def test_eligible_surfaces_recovery_rejections(self) -> None:
        job_id, src, target = self.setup_import(
            {
                "card/a/DSC0001.ARW": b"first image bytes",
                "card/b/DSC0001.ARW": b"second image bytes",
            }
        )
        self.corrupt_one_receipt(target, job_id)
        os.unlink(self.state_db())

        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(len(result["recover_rejections"]), 1)
        # The intact group stays individually eligible, but no unrestricted
        # whole-card claim is made while receipts were rejected.
        self.assertEqual(len(result["eligible"]), 1)
        self.assertFalse(result["whole_card_covered"])
        self.assertEqual(code, 3)

    def test_index_and_old_receipt_alone_never_authorize(self) -> None:
        job_id, src, target = self.setup_import()
        # Fresh index of the archive.
        self.run_json(
            "index-target", "--profile", "test", "--config", self.config(target), "--json"
        )
        # The destination content is silently corrupted afterwards.
        media = os.path.join(target, "2026", "10", "07", "2026-10-07T14-23-51_DSC0001.arw")
        stat_before = os.stat(media)
        with open(media, "r+b") as stream:
            stream.write(CORRUPT)
        os.utime(media, ns=(stat_before.st_atime_ns, stat_before.st_mtime_ns))
        # Local state is lost, so only the index and the old receipt remain.
        os.unlink(self.state_db())

        code, result, err = self.run_json(
            "eligible", src, "--profile", "test", "--config", self.config(target), "--json"
        )
        self.assertEqual(code, 3)
        self.assertEqual(result["eligible"], [])
        reasons = " | ".join(
            reason for entry in result["ineligible"] for reason in entry["reasons"]
        )
        self.assertIn("does not match the current source bytes", reasons)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
