"""Single-threaded orchestration of discovery and durable core workers.

The surrounding event loop calls changed() on UDisks events and tick() regularly.
No D-Bus or desktop dependencies are required by this module.
"""
from __future__ import annotations

import json
import time
import uuid
from dataclasses import asdict, dataclass

from mdma.config import load_automation_profiles
from mdma.service_scheduler import DiscoveryScheduler, _identity
from mdma.source_claim import SourceBusyError
from mdma.service_workers import ServiceWorkerManager, _claim_free, _identity_state, _source_identity


@dataclass(frozen=True)
class ServiceConfig:
    config_path: str | None = None
    concurrency: int = 1


class ServiceController:
    def __init__(self, config, store, udisks, clock=time.monotonic, *, devices):
        self.config, self.store, self.udisks, self.clock = config, store, udisks, clock
        self.manager = ServiceWorkerManager(store)
        self.scheduler = DiscoveryScheduler(devices,
            lambda: load_automation_profiles(config.config_path), concurrency=config.concurrency)
        self._active = {}  # scheduler generation -> job ID
        self.errors = {}
        self._rows = []

    def startup(self):
        self._rows = self.manager.reconcile()
        self.scheduler.changed(self.clock() - self.scheduler.debounce)
        return self.tick()

    def changed(self):
        self.scheduler.changed(self.clock())

    def _occupies_slot(self, row):
        if row['outcome'] in ('prepared', 'running', 'identity_unknown',
                              'ownership_pending', 'cancellation_pending'):
            return True
        with self.store.transaction() as db:
            attempt = db.execute('SELECT boot_id,pid,start_ticks,lifecycle FROM worker_attempts WHERE attempt_id=?',
                                 (row['current_attempt'],)).fetchone()
        if attempt and attempt[3] in ('spawn_failed', 'exited'):
            return False
        if not attempt:
            return False
        state = _identity_state(*attempt[:3])
        if attempt[3] == 'finished' and state == 'dead':
            # A finished worker records ownership_pending before exiting if a
            # descendant still holds its claim. A later claim may belong to a
            # different job on the same reader.
            return False
        return state != 'dead' or not _claim_free(row['device_number'])

    def _occupied_slots(self):
        return len({row['device_number'] for row in self._rows if self._occupies_slot(row)})

    def tick(self):
        self._rows = self.manager.poll()
        # Recover the committed service job if the supervisor died between
        # worker creation and associating its insertion record.
        with self.store.transaction() as db:
            db.execute("""UPDATE service_insertions SET
                       job_id=(SELECT job_id FROM service_jobs
                               WHERE insertion_id=service_insertions.insertion_id),
                       state='started'
                       WHERE job_id IS NULL AND EXISTS
                       (SELECT 1 FROM service_jobs
                        WHERE insertion_id=service_insertions.insertion_id)""")
        by_id = {row['job_id']: row for row in self._rows}
        for generation, job in list(self._active.items()):
            if job in by_id and not self._occupies_slot(by_id[job]):
                self.scheduler.finished(generation)
                del self._active[generation]
        self.scheduler.poll(self.clock())
        occupied = self._occupied_slots()
        for item in self.scheduler.take_ready(max(0, self.config.concurrency - occupied)):
            identity = json.dumps(_identity(item.device), separators=(',', ':'))
            insertion = str(uuid.uuid4())
            with self.store.transaction() as db:
                rows = db.execute("""SELECT i.state, s.outcome, s.inventory_fingerprint,
                                     s.configuration_fingerprint, s.job_id
                              FROM service_insertions i LEFT JOIN service_jobs s ON s.job_id=i.job_id
                              WHERE i.identity=? ORDER BY i.rowid DESC""", (identity,)).fetchall()
                # Uncertain or legacy observations cannot authorize automatic replacement.
                existing = bool(rows and (rows[0][0] != 'started' or
                    rows[0][1] != 'completed' or not rows[0][2] or not rows[0][3]))
                legacy = db.execute('SELECT request FROM service_jobs').fetchall() if not rows else []
                for (saved,) in legacy:
                    try:
                        if _source_identity(json.loads(saved)['device']) == json.loads(identity):
                            existing = True
                            break
                    except (ValueError, TypeError, KeyError):
                        existing = True
                        break
                if not existing:
                    db.execute('INSERT INTO service_insertions VALUES (?,?,?,NULL,?,NULL)',
                               (insertion, identity, item.profile, 'starting'))
            if existing:
                self.scheduler.finished(item.generation)
                continue
            request = {'device': asdict(item.device), 'profile': item.profile,
                       'generation': item.generation, 'insertion_id': insertion,
                       'config_path': self.config.config_path,
                       'compare_job_id': rows[0][4] if rows else None}
            try:
                job = self.manager.start(request)
            except (OSError, ValueError, SourceBusyError) as exc:
                with self.store.transaction() as db:
                    db.execute("UPDATE service_insertions SET state='start_failed',error=? WHERE insertion_id=?",
                               (str(exc), insertion))
                self.errors[identity] = {'code': 'start_failed', 'message': str(exc)}
                self.scheduler.finished(item.generation)
                continue
            with self.store.transaction() as db:
                db.execute("UPDATE service_insertions SET state='started',job_id=? WHERE insertion_id=?",
                           (job, insertion))
            self._active[item.generation] = job
        self._rows = self.manager.poll()
        return self.snapshots()

    def snapshots(self):
        """Return durable rows, including the latest persisted event snapshot."""
        return list(self._rows)

    def cancel(self, job_id):
        result = self.manager.cancel(job_id)
        self._rows = self.manager.poll()
        return result

    def resume(self, job_id):
        self._rows = self.manager.poll()
        if self._occupied_slots() >= self.config.concurrency:
            raise ValueError('worker concurrency limit reached')
        result = self.manager.resume(job_id)
        self._rows = self.manager.poll()
        return result
