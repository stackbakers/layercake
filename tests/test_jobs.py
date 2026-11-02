"""Saved-plan import runs recover through persistence boundaries."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from unittest.mock import patch

from mdma.config import load_config
from mdma.jobs import copy_verified_file, create_job, job_status, resume_job
from mdma.local_target import initialize_local_target
from mdma.models import ImportPlan
from mdma.planner import plan_import
from mdma.source_claim import claim_source
from mdma.state import StateStore
from mdma.targets import LocalTargetBackend
from mdma.transfer import VerificationError
from tests.helpers import BaseCase


class SimulatedProcessDeath(BaseException):
    """Bypasses ordinary per-file error handling like an abrupt process exit."""


class JobRecoveryCase(BaseCase):
    def setUp(self) -> None:
        super().setUp()
        self.filesystem_patch = patch("mdma.targets.filesystem_type", return_value="ext4")
        self.filesystem_patch.start()
        self.addCleanup(self.filesystem_patch.stop)
        self.target = self.path("target")
        os.mkdir(self.target)
        initialize_local_target(self.target)
        self.backend = LocalTargetBackend(self.target)
        self.store = StateStore(self.path("state", "state.sqlite3"))
        self.source_root = self.make_source(
            {
                "DCIM/DSC0001.ARW": b"raw image content",
                "DCIM/DSC0001.ARW.xmp": b"sidecar metadata",
            }
        )
        self.config_path = self.write_config(self.local_profile(self.target))
        with patch("mdma.state.filesystem_type", return_value="ext4"):
            config = load_config("test", self.config_path)
            plan = plan_import(os.fsencode(self.source_root), config)
        self.plan = plan
        self.job_id = create_job(self.store, self.backend, self.plan)

    def assert_backend_failure(self, result, code, operation, outcome="failed"):
        matches = [error for error in result.backend_errors
                   if (error["code"], error["operation"], error["outcome"])
                   == (code, operation, outcome)]
        self.assertTrue(matches, result.backend_errors)
        self.assertTrue(any(error["message"] in issue
                            for error in matches for issue in result.issues))

    def test_saved_plan_import_confirms_selected_group_and_status_is_historical(self) -> None:
        result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "completed")
        self.assertEqual(result.selected_media_confirmed, 2)
        self.assertEqual(result.selected_media_total, 2)
        self.assertTrue(result.whole_card_covered)
        self.assertTrue(result.last_verified_at)
        status = job_status(self.store, self.job_id)
        self.assertTrue(status["historical"])
        self.assertEqual(status["last_verified_at"], result.last_verified_at)

    def test_progress_callback_receives_events_during_import(self) -> None:
        events = []
        statuses = []

        def observe(event):
            events.append({**event, "issues": list(event["issues"])})
            statuses.append(job_status(self.store, self.job_id)["status"])
            event["issues"].append("consumer mutation")

        result = resume_job(self.store, self.backend, self.job_id, progress=observe)

        self.assertEqual(events, result.progress_events)
        self.assertEqual(events[0]["phase"], "reconciling")
        self.assertEqual(events[-1]["outcome"], "completed")
        self.assertIn("running", statuses[:-1])
        self.assertTrue(all("consumer mutation" not in e["issues"]
                            for e in result.progress_events))

    def test_phase_observations_precede_verification_and_durable_receipts(self) -> None:
        events = []
        hash_phases = []
        original_hash = self.backend.hash
        def hash_target(*args, **kwargs):
            if events:
                hash_phases.append((events[-1]['phase'],
                                    any(event['phase'] == 'group-confirmed' for event in events)))
            return original_hash(*args, **kwargs)
        from mdma.jobs import confirm_group
        def confirm(*args, **kwargs):
            self.assertEqual(events[-1]['phase'], 'finalizing')
            self.assertIsNone(events[-1]['outcome'])
            return confirm_group(*args, **kwargs)
        with patch.object(self.backend, 'hash', side_effect=hash_target), \
             patch('mdma.jobs.confirm_group', side_effect=confirm):
            result = resume_job(self.store, self.backend, self.job_id, progress=events.append)
        self.assertEqual(result.status, 'completed')
        self.assertTrue(any(phase == 'target_verification' for phase, _ in hash_phases))
        final_hash_phases = [phase for phase, confirmed in hash_phases if confirmed]
        self.assertTrue(final_hash_phases)
        self.assertTrue(all(phase == 'target_verification' for phase in final_hash_phases), final_hash_phases)
        confirmed_index = next(i for i, event in enumerate(events) if event['phase'] == 'group-confirmed')
        self.assertIn('source_hashing', [event['phase'] for event in events[confirmed_index + 1:]])
        self.assertIn('target_verification', [event['phase'] for event in events[confirmed_index + 1:]])
        verification = next(event for event in events if event['phase'] == 'target_verification')
        self.assertIsNone(verification['phase_bytes_completed'])
        self.assertIsNone(verification['phase_bytes_total'])
        self.assertIn('source_hashing', [event['phase'] for event in events])
        self.assertIn('copying', [event['phase'] for event in events])

    def test_cooperative_cancellation_after_copy_resumes_without_false_confirmation(self) -> None:
        class Cancelled(Exception):
            pass

        requested = False

        def copy_then_request(*args, **kwargs):
            nonlocal requested
            result = copy_verified_file(*args, **kwargs)
            requested = True
            return result

        def check_cancel():
            if requested:
                raise Cancelled()

        with patch('mdma.jobs.copy_verified_file', side_effect=copy_then_request):
            with self.assertRaises(Cancelled):
                resume_job(self.store, self.backend, self.job_id, cancellation_check=check_cancel)
        self.assertNotEqual(job_status(self.store, self.job_id)['status'], 'completed')
        self.assertEqual(resume_job(self.store, self.backend, self.job_id).status, 'completed')

    def test_resume_after_publication_before_local_file_confirmation(self) -> None:
        crashed = False

        def publish_then_crash(*args, **kwargs):
            nonlocal crashed
            result = copy_verified_file(*args, **kwargs)
            if not crashed:
                crashed = True
                raise SimulatedProcessDeath("after publication")
            return result

        with patch("mdma.jobs.copy_verified_file", side_effect=publish_then_crash):
            with self.assertRaises(SimulatedProcessDeath):
                resume_job(self.store, self.backend, self.job_id)

        recovered = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(recovered.status, "completed")
        connection = self.store.connect()
        try:
            states = [
                row[0]
                for row in connection.execute(
                    "SELECT state FROM transfers WHERE job_id=?", (self.job_id,)
                )
            ]
        finally:
            connection.close()
        self.assertIn("transferring", states)
        self.assertIn("verified", states)
        self.assertFalse(
            os.path.exists(os.path.join(self.target, ".mdma", "staging", self.job_id))
        )

    def test_interrupted_partial_transfer_restarts_in_a_fresh_attempt(self) -> None:
        def leave_partial_staging(_backend, _source, _destination, job_id, attempt_id, **_kwargs):
            staging = self.backend.create_staging(job_id, attempt_id)
            self.backend.write(staging, b"partial bytes")
            self.backend.release_staging(staging)
            raise SimulatedProcessDeath("during copy")

        with patch("mdma.jobs.copy_verified_file", side_effect=leave_partial_staging):
            with self.assertRaises(SimulatedProcessDeath):
                resume_job(self.store, self.backend, self.job_id)

        staging_root = os.path.join(self.target, ".mdma", "staging", self.job_id)
        self.assertTrue(os.path.isdir(staging_root))
        recovered = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(recovered.status, "completed")
        self.assertFalse(os.path.exists(staging_root))

    def test_resume_after_target_receipt_before_sqlite_commit_reconciles_receipt(self) -> None:
        from mdma.receipts import confirm_group as real_confirm_group

        crashed = False

        def crash_before_local_commit(store, backend, job_id, group_id, attempt_id):
            nonlocal crashed
            if not crashed:
                crashed = True
                with patch.object(
                    store,
                    "transaction",
                    side_effect=SimulatedProcessDeath("before local commit"),
                ):
                    return real_confirm_group(store, backend, job_id, group_id, attempt_id)
            return real_confirm_group(store, backend, job_id, group_id, attempt_id)

        with patch("mdma.jobs.confirm_group", side_effect=crash_before_local_commit):
            with self.assertRaises(SimulatedProcessDeath):
                resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(len(self.backend.read_receipts(self.job_id)), 1)

        recovered = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(recovered.status, "completed")
        self.assertEqual(len(self.backend.read_receipts(self.job_id)), 1)

    def test_resume_after_sqlite_commit_reverifies_without_duplicate_receipt(self) -> None:
        from mdma.receipts import confirm_group as real_confirm_group

        crashed = False

        def commit_then_crash(*args, **kwargs):
            nonlocal crashed
            result = real_confirm_group(*args, **kwargs)
            if not crashed:
                crashed = True
                raise SimulatedProcessDeath("after local commit")
            return result

        with patch("mdma.jobs.confirm_group", side_effect=commit_then_crash):
            with self.assertRaises(SimulatedProcessDeath):
                resume_job(self.store, self.backend, self.job_id)
        receipt_count = len(self.backend.read_receipts(self.job_id))

        recovered = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(recovered.status, "completed")
        self.assertEqual(len(self.backend.read_receipts(self.job_id)), receipt_count)

    def test_new_selected_file_during_import_keeps_job_incomplete(self) -> None:
        added = False

        def copy_then_add(*args, **kwargs):
            nonlocal added
            result = copy_verified_file(*args, **kwargs)
            if not added:
                added = True
                path = os.path.join(self.source_root, "DCIM", "NEW.JPG")
                with open(path, "wb") as stream:
                    stream.write(b"new selected image")
            return result

        with patch("mdma.jobs.copy_verified_file", side_effect=copy_then_add):
            result = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(result.status, "incomplete")
        self.assertFalse(result.whole_card_covered)
        self.assertTrue(any("inventory changed" in issue for issue in result.issues))

    def test_unknown_regular_file_prevents_whole_card_coverage(self) -> None:
        with open(os.path.join(self.source_root, "README.TXT"), "wb") as stream:
            stream.write(b"not media")

        result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "completed")
        self.assertFalse(result.whole_card_covered)
        self.assertTrue(any("unknown" in issue for issue in result.issues))
        report = result.to_json()
        self.assertTrue(report["backup_coverage"]["selected_media_confirmed"])
        self.assertFalse(report["backup_coverage"]["whole_card_covered"])
        self.assertIsNone(report["removal"]["ready"])

    def test_receipt_reconciliation_resynchronizes_existing_receipt(self) -> None:
        from mdma.receipts import confirm_group as real_confirm_group

        def crash_after_receipt(store, backend, job_id, group_id, attempt_id):
            with patch.object(
                store,
                "transaction",
                side_effect=SimulatedProcessDeath("before local confirmation"),
            ):
                return real_confirm_group(store, backend, job_id, group_id, attempt_id)

        with patch("mdma.jobs.confirm_group", side_effect=crash_after_receipt):
            with self.assertRaises(SimulatedProcessDeath):
                resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(len(self.backend.read_receipts(self.job_id)), 1)

        real_sync = self.backend.sync_existing
        synced_receipts: list[bytes] = []

        def track_sync(relative_path: bytes) -> None:
            if relative_path.startswith(b".mdma/receipts/"):
                synced_receipts.append(relative_path)
            real_sync(relative_path)

        with patch.object(self.backend, "sync_existing", side_effect=track_sync):
            result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "completed")
        self.assertEqual(len(synced_receipts), 1)

        with patch("mdma.jobs.confirm_group", side_effect=crash_after_receipt):
            with self.assertRaises(SimulatedProcessDeath):
                resume_job(self.store, self.backend, self.job_id)

        def fail_receipt_sync(relative_path: bytes) -> None:
            if relative_path.startswith(b".mdma/receipts/"):
                raise OSError("receipt directory fsync failed")
            real_sync(relative_path)

        with patch.object(
            self.backend, "sync_existing", side_effect=fail_receipt_sync
        ):
            failed = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(failed.status, "incomplete")
        self.assert_backend_failure(failed, "backend_error", "receipt")

    def test_resume_allocates_and_persists_suffix_for_late_collision(self) -> None:
        connection = self.store.connect()
        try:
            original_destinations = {
                bytes(row[0])
                for row in connection.execute(
                    "SELECT destination_path FROM inventory_entries WHERE job_id=?",
                    (self.job_id,),
                )
            }
        finally:
            connection.close()
        collided = min(original_destinations)
        full_path = os.path.join(self.target.encode(), collided)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "wb") as stream:
            stream.write(b"foreign target data")

        result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "completed")
        connection = self.store.connect()
        try:
            new_destinations = [
                bytes(row[0])
                for row in connection.execute(
                    "SELECT destination_path FROM inventory_entries WHERE job_id=?",
                    (self.job_id,),
                )
            ]
            saved = connection.execute(
                "SELECT saved_plan FROM jobs WHERE job_id=?", (self.job_id,)
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertNotIn(collided, new_destinations)
        self.assertTrue(
            all(b"_" in destination.rsplit(b"/", 1)[-1] for destination in new_destinations)
        )
        saved_plan = ImportPlan.from_json(json.loads(saved))
        self.assertEqual(
            {mapping.dest_rel for mapping in saved_plan.mappings},
            set(new_destinations),
        )
        self.assertTrue(
            all(mapping.status == "collision-suffixed" for mapping in saved_plan.mappings)
        )
        with open(full_path, "rb") as stream:
            self.assertEqual(stream.read(), b"foreign target data")

    def test_publication_race_with_foreign_bytes_reallocates_group(self) -> None:
        real_publish = self.backend.publish_no_replace
        raced_destinations: list[bytes] = []

        def compete_before_link(staging_path: bytes, destination: bytes) -> None:
            # A competing process wins the publication race with different
            # bytes right before the no-replace link.
            if not raced_destinations:
                raced_destinations.append(destination)
                full_path = os.path.join(self.backend.root, destination)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "wb") as stream:
                    stream.write(b"competing destination bytes")
            real_publish(staging_path, destination)

        with patch.object(
            self.backend, "publish_no_replace", side_effect=compete_before_link
        ):
            result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "completed")
        self.assertEqual(len(raced_destinations), 1)
        raced = raced_destinations[0]
        with open(os.path.join(self.target.encode(), raced), "rb") as stream:
            self.assertEqual(stream.read(), b"competing destination bytes")
        connection = self.store.connect()
        try:
            new_destinations = [
                bytes(row[0])
                for row in connection.execute(
                    "SELECT destination_path FROM inventory_entries WHERE job_id=?",
                    (self.job_id,),
                )
            ]
        finally:
            connection.close()
        self.assertNotIn(raced, new_destinations)
        for destination in new_destinations:
            with open(os.path.join(self.target.encode(), destination), "rb") as stream:
                self.assertNotEqual(stream.read(), b"competing destination bytes")
        self.assertIn(
            "destination-resolved",
            [event["phase"] for event in result.progress_events],
        )

    def test_failed_member_stays_failed_across_collision_restart(self) -> None:
        real_copy = copy_verified_file
        injected_failures: list[bytes] = []
        raced_destinations: list[bytes] = []

        def integrity_failure_then_race(
            backend, source, destination, job_id, attempt_id, **kwargs
        ):
            if source.endswith(b"DSC0001.ARW") and not injected_failures:
                injected_failures.append(source)
                raise VerificationError("injected integrity failure")
            if not raced_destinations:
                # A competing process publishes different bytes at the
                # sidecar destination just before the no-replace link.
                raced_destinations.append(destination)
                full_path = os.path.join(self.backend.root, destination)
                os.makedirs(os.path.dirname(full_path), exist_ok=True)
                with open(full_path, "wb") as stream:
                    stream.write(b"competing destination bytes")
            return real_copy(backend, source, destination, job_id, attempt_id, **kwargs)

        with patch(
            "mdma.jobs.copy_verified_file", side_effect=integrity_failure_then_race
        ):
            result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.confirmed_groups, 0)
        self.assert_backend_failure(result, "integrity_error", "transfer")
        connection = self.store.connect()
        try:
            rows = {
                bytes(row[0]): (row[1], bytes(row[2]))
                for row in connection.execute(
                    "SELECT source_path, state, destination_path "
                    "FROM inventory_entries WHERE job_id=?",
                    (self.job_id,),
                )
            }
        finally:
            connection.close()
        self.assertEqual(rows[b"DCIM/DSC0001.ARW"][0], "failed")
        self.assertEqual(rows[b"DCIM/DSC0001.ARW.xmp"][0], "verified")
        # The failed media file was never published at any planned destination.
        self.assertFalse(
            os.path.exists(os.path.join(self.target.encode(), rows[b"DCIM/DSC0001.ARW"][1]))
        )
        # The sidecar moved to a suffixed destination; the raced original
        # keeps the competing bytes untouched.
        self.assertNotEqual(rows[b"DCIM/DSC0001.ARW.xmp"][1], raced_destinations[0])
        with open(
            os.path.join(self.target.encode(), rows[b"DCIM/DSC0001.ARW.xmp"][1]), "rb"
        ) as stream:
            self.assertEqual(stream.read(), b"sidecar metadata")
        with open(os.path.join(self.target.encode(), raced_destinations[0]), "rb") as stream:
            self.assertEqual(stream.read(), b"competing destination bytes")

    def test_integrity_failure_in_preverification_is_recorded_not_retried(self) -> None:
        from mdma.sourceio import SourceChangedError
        from mdma.transfer import verify_existing_candidate as real_verify

        first = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(first.status, "completed")

        injections: list[bytes] = []

        def fail_source_once(backend, source, destination, **kwargs):
            if not injections:
                injections.append(destination)
                raise SourceChangedError("source changed while verifying")
            return real_verify(backend, source, destination, **kwargs)

        with patch("mdma.jobs.verify_existing_candidate", side_effect=fail_source_once):
            result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.confirmed_groups, 0)
        # The integrity failure was recorded and never repeated automatically.
        self.assertEqual(len(injections), 1)
        self.assert_backend_failure(result, "source_changed", "candidate")
        connection = self.store.connect()
        try:
            rows = {
                bytes(row[0]): row[1]
                for row in connection.execute(
                    "SELECT source_path, state FROM inventory_entries WHERE job_id=?",
                    (self.job_id,),
                )
            }
        finally:
            connection.close()
        self.assertEqual(rows[b"DCIM/DSC0001.ARW"], "failed")
        self.assertEqual(rows[b"DCIM/DSC0001.ARW.xmp"], "verified")

    def test_target_mutation_during_preverification_is_not_retried(self) -> None:
        first = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(first.status, "completed")

        mapping = min(self.plan.mappings, key=lambda item: item.source_rel)
        destination = os.path.join(self.backend.root, mapping.dest_rel)
        with open(destination, "rb") as stream:
            original = stream.read()
        real_hash = self.backend.hash
        real_read = os.read
        mutated = False
        failures: list[str] = []

        def mutate_during_read(fd: int, count: int) -> bytes:
            nonlocal mutated
            block = real_read(fd, count)
            if block and not mutated:
                mutated = True
                with open(destination, "ab") as stream:
                    stream.write(b"concurrent change")
            return block

        def hash_with_concurrent_mutation(relative_path: bytes):
            was_mutated = mutated
            try:
                with patch("mdma.targets.os.read", side_effect=mutate_during_read):
                    return real_hash(relative_path)
            except Exception as exc:
                failures.append(str(exc))
                raise
            finally:
                if mutated and not was_mutated:
                    with open(destination, "wb") as stream:
                        stream.write(original)

        with patch.object(self.backend, "hash", side_effect=hash_with_concurrent_mutation):
            result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.confirmed_groups, 0)
        self.assertTrue(any("changed while it was being hashed" in issue for issue in failures))
        self.assert_backend_failure(result, "integrity_error", "candidate")
        connection = self.store.connect()
        try:
            states = {
                bytes(path): state
                for path, state in connection.execute(
                    "SELECT source_path, state FROM inventory_entries WHERE job_id=?",
                    (self.job_id,),
                )
            }
        finally:
            connection.close()
        self.assertEqual(states[mapping.source_rel], "failed")
        with open(destination, "rb") as stream:
            self.assertEqual(stream.read(), original)

    def test_target_fsync_eio_in_preverification_is_recorded_not_retried(self) -> None:
        self.assertEqual(resume_job(self.store, self.backend, self.job_id).status, "completed")
        mapping = min(self.plan.mappings, key=lambda item: item.source_rel)
        destination = os.path.join(self.backend.root, mapping.dest_rel)
        target_stat = os.stat(destination)
        real_fsync = os.fsync
        target_syncs = 0

        def fail_target_once(fd: int) -> None:
            nonlocal target_syncs
            current = os.fstat(fd)
            if (current.st_dev, current.st_ino) == (target_stat.st_dev, target_stat.st_ino):
                target_syncs += 1
                if target_syncs == 1:
                    raise OSError(errno.EIO, "target file fsync failed")
            real_fsync(fd)

        with patch("mdma.targets.os.fsync", side_effect=fail_target_once):
            result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(target_syncs, 1)
        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.confirmed_groups, 0)
        self.assert_backend_failure(result, "backend_error", "candidate")
        connection = self.store.connect()
        try:
            states = {
                bytes(path): state
                for path, state in connection.execute(
                    "SELECT source_path, state FROM inventory_entries WHERE job_id=?",
                    (self.job_id,),
                )
            }
        finally:
            connection.close()
        self.assertEqual(states[mapping.source_rel], "failed")
        self.assertEqual(states[b"DCIM/DSC0001.ARW.xmp"], "verified")

    def test_preverification_only_retries_classified_transient_errors(self) -> None:
        from mdma.targets import TargetError

        mapping = min(self.plan.mappings, key=lambda item: item.source_rel)
        for error, expected_status, expected_calls in (
            (TargetError("candidate changed during synchronization"), "incomplete", 1),
            (OSError(errno.EAGAIN, "temporary contention"), "completed", 2),
        ):
            with self.subTest(error=type(error).__name__):
                baseline = resume_job(self.store, self.backend, self.job_id)
                self.assertEqual(baseline.status, "completed")
                real_sync = self.backend.sync_existing
                calls = 0

                def fail_candidate_once(
                    relative_path: bytes, failure=error, sync=real_sync
                ) -> None:
                    nonlocal calls
                    if relative_path == mapping.dest_rel:
                        calls += 1
                        if calls == 1:
                            raise failure
                    sync(relative_path)

                with patch.object(
                    self.backend, "sync_existing", side_effect=fail_candidate_once
                ):
                    result = resume_job(self.store, self.backend, self.job_id)

                self.assertEqual(result.status, expected_status)
                self.assertEqual(calls, expected_calls)
                if expected_status == "incomplete":
                    self.assert_backend_failure(result, "backend_error", "candidate")

    def _independent_job(self, name: str) -> tuple[str, str]:
        source_root = self.path(name)
        os.mkdir(source_root)
        for filename, content in (("A.JPG", b"first"), ("B.JPG", b"second")):
            with open(os.path.join(source_root, filename), "wb") as stream:
                stream.write(content)
        with patch("mdma.state.filesystem_type", return_value="ext4"):
            config = load_config("test", self.config_path)
            plan = plan_import(os.fsencode(source_root), config)
        return create_job(self.store, self.backend, plan), source_root

    def _saved_destinations(self, job_id: str) -> dict[bytes, bytes]:
        connection = self.store.connect()
        try:
            return {
                bytes(row[0]): bytes(row[1])
                for row in connection.execute(
                    "SELECT source_path, destination_path FROM inventory_entries "
                    "WHERE job_id=? AND destination_path IS NOT NULL",
                    (job_id,),
                )
            }
        finally:
            connection.close()

    def test_missing_source_in_independent_group_does_not_block_collision(self) -> None:
        independent_job, source_root = self._independent_job("independent-source")
        collided = self._saved_destinations(independent_job)[b"A.JPG"]
        full_path = os.path.join(self.target.encode(), collided)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "wb") as stream:
            stream.write(b"foreign target data")
        os.unlink(os.path.join(source_root, "B.JPG"))

        result = resume_job(self.store, self.backend, independent_job)

        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.confirmed_groups, 1)
        self.assertEqual(result.selected_media_confirmed, 1)
        connection = self.store.connect()
        try:
            rows = {
                bytes(row[0]): (row[1], bytes(row[2]))
                for row in connection.execute(
                    "SELECT source_path, state, destination_path "
                    "FROM inventory_entries WHERE job_id=?",
                    (independent_job,),
                )
            }
        finally:
            connection.close()
        self.assertEqual(rows[b"A.JPG"][0], "confirmed")
        self.assertNotEqual(rows[b"A.JPG"][1], collided)
        self.assertEqual(rows[b"B.JPG"][0], "failed")
        with open(full_path, "rb") as stream:
            self.assertEqual(stream.read(), b"foreign target data")
        with open(os.path.join(self.target.encode(), rows[b"A.JPG"][1]), "rb") as stream:
            self.assertEqual(stream.read(), b"first")

    def test_reallocation_keeps_destinations_reserved_by_other_groups(self) -> None:
        independent_job, _source_root = self._independent_job("reserved-source")
        destinations = self._saved_destinations(independent_job)
        collided = destinations[b"A.JPG"]
        reserved = destinations[b"B.JPG"]
        full_path = os.path.join(self.target.encode(), collided)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "wb") as stream:
            stream.write(b"foreign target data")

        def propose_reserved_destination(*args, **kwargs):
            fresh = plan_import(*args, **kwargs)
            for mapping in fresh.mappings:
                if mapping.source_rel == b"A.JPG":
                    mapping.dest_rel = reserved
                    mapping.status = "collision-suffixed"
            return fresh

        with patch(
            "mdma.jobs.plan_import", side_effect=propose_reserved_destination
        ):
            result = resume_job(self.store, self.backend, independent_job)

        self.assertEqual(result.status, "incomplete")
        self.assert_backend_failure(result, "integrity_error", "collision")
        connection = self.store.connect()
        try:
            rows = {
                bytes(row[0]): (row[1], bytes(row[2]))
                for row in connection.execute(
                    "SELECT source_path, state, destination_path "
                    "FROM inventory_entries WHERE job_id=?",
                    (independent_job,),
                )
            }
        finally:
            connection.close()
        self.assertEqual(rows[b"A.JPG"][0], "failed")
        self.assertEqual(rows[b"A.JPG"][1], collided)
        self.assertEqual(rows[b"B.JPG"][0], "confirmed")
        self.assertEqual(rows[b"B.JPG"][1], reserved)
        with open(os.path.join(self.target.encode(), reserved), "rb") as stream:
            self.assertEqual(stream.read(), b"second")

    def test_classified_transient_error_retries_with_new_attempt(self) -> None:
        real_copy = copy_verified_file
        attempts: list[str] = []

        def fail_once(_backend, _source, _destination, _job_id, attempt_id, **_kwargs):
            attempts.append(attempt_id)
            if len(attempts) == 1:
                raise OSError(errno.EAGAIN, "temporary resource contention")
            return real_copy(
                self.backend,
                _source,
                _destination,
                self.job_id,
                attempt_id,
                **_kwargs,
            )

        with (
            patch("mdma.jobs.copy_verified_file", side_effect=fail_once),
            patch("mdma.jobs.time.sleep"),
        ):
            result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "completed")
        self.assertEqual(len(attempts), 3)
        self.assertNotEqual(attempts[0], attempts[1])
        self.assertIn("retrying", [event["phase"] for event in result.progress_events])
        connection = self.store.connect()
        try:
            states = [
                row[0]
                for row in connection.execute(
                    "SELECT state FROM transfers WHERE job_id=?", (self.job_id,)
                )
            ]
        finally:
            connection.close()
        self.assertIn("retrying", states)
        self.assertIn("verified", states)

    def test_exhausted_transient_failure_is_structured_and_secret_free(self) -> None:
        secret = "secret-marker-from-backend"
        events = []
        with (patch("mdma.jobs.copy_verified_file", side_effect=OSError(errno.EAGAIN, secret)) as copy,
              patch("mdma.jobs.time.sleep") as sleep):
            result = resume_job(self.store, self.backend, self.job_id, progress=events.append)
        self.assertEqual(copy.call_count, 8)  # four attempts for each selected file
        self.assertEqual(sleep.call_count, 6)
        self.assertTrue(result.backend_errors)
        self.assertTrue(all(error["code"] == "backend_unavailable" and error["outcome"] == "waiting"
                            for error in result.backend_errors))
        self.assertNotIn(secret, json.dumps(result.to_json()))
        self.assertNotIn(secret, json.dumps(events))

    def test_cleanup_transient_failure_is_structured_and_secret_free(self) -> None:
        with patch.object(self.backend, 'cleanup_job_staging', side_effect=OSError(errno.EAGAIN, 'private detail')):
            result = resume_job(self.store, self.backend, self.job_id)
        self.assertEqual(result.status, 'incomplete')
        self.assert_backend_failure(result, 'backend_unavailable', 'cleanup', 'waiting')
        self.assertNotIn('private detail', json.dumps(result.to_json()))

    def test_missing_target_root_is_waiting_but_symlink_is_failed(self) -> None:
        from mdma.backend_errors import classify_backend_error
        from mdma.targets import TargetError, TargetUnavailableError
        missing = LocalTargetBackend(self.path('missing'))
        with self.assertRaises(TargetUnavailableError) as caught:
            missing.validate()
        self.assertEqual(classify_backend_error(caught.exception)['outcome'], 'waiting')
        link = self.path('link')
        os.symlink(self.target, link)
        with self.assertRaises(TargetError) as caught:
            LocalTargetBackend(link).validate()
        self.assertEqual(classify_backend_error(caught.exception)['outcome'], 'failed')

    def test_pending_receipt_propagates_for_claim_ownership(self) -> None:
        from mdma.nfs_worker import NfsWorkerPendingError
        from mdma.jobs import _resume_job
        from mdma.source_claim import SourceBusyError
        with claim_source(self.source_root):
            with patch("mdma.jobs.confirm_group", side_effect=NfsWorkerPendingError("still running", 1, "receipt")):
                with self.assertRaises(NfsWorkerPendingError):
                    _resume_job(self.store, self.backend, self.job_id)
            with self.assertRaises(SourceBusyError):
                with claim_source(self.source_root):
                    self.fail("claim was released while handling pending work")
        with claim_source(self.source_root):
            pass

    def test_integrity_failures_are_visible_and_not_retried(self) -> None:
        with patch(
            "mdma.jobs.copy_verified_file",
            side_effect=VerificationError("published destination differs from source"),
        ) as copy_mock:
            result = resume_job(self.store, self.backend, self.job_id)

        self.assertEqual(result.status, "incomplete")
        self.assertEqual(copy_mock.call_count, 2)
        self.assert_backend_failure(result, "integrity_error", "transfer")

    def test_independent_group_continues_after_another_group_fails(self) -> None:
        source_root = self.path("independent-source")
        os.mkdir(source_root)
        for filename, content in (("A.JPG", b"first"), ("B.JPG", b"second")):
            with open(os.path.join(source_root, filename), "wb") as stream:
                stream.write(content)
        with patch("mdma.state.filesystem_type", return_value="ext4"):
            config = load_config("test", self.config_path)
            plan = plan_import(os.fsencode(source_root), config)
        independent_job = create_job(self.store, self.backend, plan)
        real_copy = copy_verified_file

        def fail_first_group(backend, source, destination, job_id, attempt_id, **kwargs):
            if source.endswith(b"A.JPG"):
                raise VerificationError("injected independent-group failure")
            return real_copy(backend, source, destination, job_id, attempt_id, **kwargs)

        with patch("mdma.jobs.copy_verified_file", side_effect=fail_first_group):
            result = resume_job(self.store, self.backend, independent_job)

        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.confirmed_groups, 1)
        self.assertEqual(result.total_groups, 2)
        self.assert_backend_failure(result, "integrity_error", "transfer")

    def _kill_child_at(self, boundary: str, exit_code: int) -> str:
        runtime = self.path(f"runtime-{boundary}")
        os.mkdir(runtime, 0o700)
        script = f"""
import os
from unittest.mock import patch
from mdma.jobs import copy_verified_file, resume_job
from mdma.source_claim import claim_source
from mdma.state import StateStore
from mdma.targets import LocalTargetBackend
from mdma.receipts import confirm_group

store = StateStore({os.fspath(self.store.path)!r})
backend = LocalTargetBackend({self.target!r})
job_id = {self.job_id!r}
source_root = {self.source_root!r}
exit_code = {exit_code}

if {boundary!r} == "partial":
    def crash_partial(_backend, _source, _destination, job, attempt, **_kwargs):
        staging = backend.create_staging(job, attempt)
        backend.write(staging, b"partial bytes")
        os._exit(exit_code)
    with patch("mdma.jobs.copy_verified_file", side_effect=crash_partial):
        with claim_source(source_root) as claim:
            resume_job(store, backend, job_id, source_claim=claim)
elif {boundary!r} == "publication":
    real_copy = copy_verified_file
    def crash_after_publication(*args, **kwargs):
        real_copy(*args, **kwargs)
        os._exit(exit_code)
    with patch("mdma.jobs.copy_verified_file", side_effect=crash_after_publication):
        with claim_source(source_root) as claim:
            resume_job(store, backend, job_id, source_claim=claim)
elif {boundary!r} == "receipt":
    real_write = backend.write_receipt
    def crash_after_receipt(*args, **kwargs):
        real_write(*args, **kwargs)
        os._exit(exit_code)
    with patch.object(backend, "write_receipt", side_effect=crash_after_receipt):
        with claim_source(source_root) as claim:
            resume_job(store, backend, job_id, source_claim=claim)
elif {boundary!r} == "commit":
    real_confirm = confirm_group
    def crash_after_commit(*args, **kwargs):
        real_confirm(*args, **kwargs)
        os._exit(exit_code)
    with patch("mdma.jobs.confirm_group", side_effect=crash_after_commit):
        with claim_source(source_root) as claim:
            resume_job(store, backend, job_id, source_claim=claim)
"""
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        environment = os.environ.copy()
        existing_path = environment.get("PYTHONPATH")
        environment["PYTHONPATH"] = os.path.join(project_root, "src") + (
            os.pathsep + existing_path if existing_path else ""
        )
        environment["XDG_RUNTIME_DIR"] = runtime
        process = subprocess.run(
            [sys.executable, "-c", script],
            capture_output=True,
            check=False,
            env=environment,
            timeout=30,
        )
        self.assertEqual(
            process.returncode,
            exit_code,
            process.stderr.decode("utf-8", "replace"),
        )
        return runtime

    def _recover_after_child_exit(self, runtime: str):
        with patch.dict(os.environ, {"XDG_RUNTIME_DIR": runtime}):
            with claim_source(self.source_root) as claim:
                return resume_job(self.store, self.backend, self.job_id, source_claim=claim)

    def test_subprocess_death_during_partial_staging_recovers(self) -> None:
        runtime = self._kill_child_at("partial", 74)
        staging_root = os.path.join(self.target, ".mdma", "staging", self.job_id)
        self.assertTrue(os.path.isdir(staging_root))
        result = self._recover_after_child_exit(runtime)
        self.assertEqual(result.status, "completed")
        self.assertFalse(os.path.exists(staging_root))

    def test_subprocess_death_after_publication_reconciles_without_overwrite(self) -> None:
        runtime = self._kill_child_at("publication", 75)
        result = self._recover_after_child_exit(runtime)
        self.assertEqual(result.status, "completed")
        connection = self.store.connect()
        try:
            confirmed = connection.execute(
                "SELECT count(*) FROM inventory_entries WHERE job_id=? AND state='confirmed'",
                (self.job_id,),
            ).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(confirmed, 2)

    def test_subprocess_death_after_receipt_reconciles_one_receipt(self) -> None:
        runtime = self._kill_child_at("receipt", 76)
        self.assertEqual(len(self.backend.read_receipts(self.job_id)), 1)
        result = self._recover_after_child_exit(runtime)
        self.assertEqual(result.status, "completed")
        self.assertEqual(len(self.backend.read_receipts(self.job_id)), 1)

    def test_subprocess_death_after_sqlite_commit_reuses_receipt(self) -> None:
        runtime = self._kill_child_at("commit", 77)
        receipt_count = len(self.backend.read_receipts(self.job_id))
        self.assertEqual(receipt_count, 1)
        result = self._recover_after_child_exit(runtime)
        self.assertEqual(result.status, "completed")
        self.assertEqual(len(self.backend.read_receipts(self.job_id)), receipt_count)

    def _device_job(self):
        from mdma.removable import UDisks
        from tests.test_removable import BLOCK, CARD, FILESYSTEM, FakeTransport
        transport = FakeTransport()
        transport.objects[CARD][FILESYSTEM]["MountPoints"] = [os.fsencode(self.source_root)]
        transport.objects[CARD][BLOCK]["DeviceNumber"] = os.stat(self.source_root).st_dev
        adapter = UDisks(transport)
        self.plan.source.removable_observation = adapter.observation(
            adapter.select(CARD), self.source_root, False)
        job_id = create_job(self.store, self.backend, self.plan)
        return adapter, job_id

    def test_media_generation_change_interrupts_job(self):
        from tests.test_removable import DRIVE, READER
        adapter, job_id = self._device_job()

        def copy_then_swap(*args, **kwargs):
            result = copy_verified_file(*args, **kwargs)
            adapter.transport.objects[READER][DRIVE]["TimeMediaDetected"] += 1
            return result

        with patch("mdma.removable.UDisks", return_value=adapter), patch(
            "mdma.jobs.copy_verified_file", side_effect=copy_then_swap
        ):
            result = resume_job(self.store, self.backend, job_id)
        self.assertEqual(result.status, "interrupted")
        self.assertEqual(result.confirmed_groups, 0)
        self.assertFalse(result.whole_card_covered)
        self.assertEqual(job_status(self.store, job_id)["status"], "interrupted")
        self.assertEqual(self.backend.read_receipts(job_id), [])

    def test_removed_medium_before_resume_is_interrupted(self):
        from tests.test_removable import CARD
        adapter, job_id = self._device_job()
        del adapter.transport.objects[CARD]
        with patch("mdma.removable.UDisks", return_value=adapter):
            result = resume_job(self.store, self.backend, job_id)
        self.assertEqual(result.status, "interrupted")
        self.assertFalse(result.whole_card_covered)

    def test_unchanged_device_job_completes(self):
        adapter, job_id = self._device_job()
        with patch("mdma.removable.UDisks", return_value=adapter):
            result = resume_job(self.store, self.backend, job_id)
        self.assertEqual(result.status, "completed")

    def test_core_resume_cannot_bypass_source_claim(self):
        import threading

        from mdma.source_claim import SourceBusyError
        errors = []
        with claim_source(self.source_root):
            # A fresh request context must not inherit another client's claim.
            def other_client():
                try:
                    resume_job(self.store, self.backend, self.job_id)
                except BaseException as exc:
                    errors.append(exc)
            thread = threading.Thread(target=other_client)
            thread.start()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(len(errors), 1)
        self.assertIsInstance(errors[0], SourceBusyError)

    def test_missing_device_mount_directory_interrupts_job(self):
        import shutil
        adapter, job_id = self._device_job()
        shutil.rmtree(self.source_root)
        with patch("mdma.removable.UDisks", return_value=adapter):
            result = resume_job(self.store, self.backend, job_id)
        self.assertEqual(result.status, "interrupted")

    def test_removal_after_publication_returns_interrupted_cli_result_and_journal(self):
        import shutil

        from mdma import barriers
        from tests.test_removable import CARD

        adapter, _saved_job = self._device_job()
        removed = False

        def remove_at_publication(boundary):
            nonlocal removed
            if boundary == barriers.PUBLICATION and not removed:
                removed = True
                shutil.rmtree(self.source_root)
                del adapter.transport.objects[CARD]

        with (
            patch("mdma.cli.UDisks", return_value=adapter),
            patch("mdma.removable.UDisks", return_value=adapter),
            patch("mdma.cli.StateStore", return_value=self.store),
            patch("mdma.jobs.barriers.reach", side_effect=remove_at_publication),
        ):
            code, output, error = self.run_cli(
                "import", "--device", CARD, "--profile", "test",
                "--config", self.config_path, "--json",
            )

        self.assertTrue(removed, "import never reached publication")
        self.assertEqual(code, 3, error)
        self.assertEqual(error, "")
        result = json.loads(output)
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(result["selected_media"]["confirmed"], 0)
        self.assertEqual(result["groups"]["confirmed"], 0)
        self.assertFalse(result["whole_card_covered"])
        self.assertTrue(any(error["code"] == "source_changed"
                            and error["operation"] == "source"
                            and error["outcome"] == "failed"
                            and error["message"] in result["issues"]
                            for error in result["backend_errors"]))
        status = job_status(self.store, result["job_id"])
        self.assertEqual(status["status"], "interrupted")
        self.assertEqual(status["groups"], {"incomplete": 1})
        self.assertEqual(status["entries"], {"failed": 2})
        self.assertEqual(self.backend.read_receipts(result["job_id"]), [])

    def test_unrelated_errors_with_unchanged_medium_are_not_reported_as_interruption(self):
        adapter, job_id = self._device_job()
        for failure in (ValueError("invalid operation"), OSError("target IO failed")):
            with (
                self.subTest(failure=type(failure).__name__),
                patch("mdma.removable.UDisks", return_value=adapter),
                patch("mdma.jobs._resume_job", side_effect=failure),
                self.assertRaises(type(failure)) as raised,
            ):
                resume_job(self.store, self.backend, job_id)
            self.assertIs(raised.exception, failure)
