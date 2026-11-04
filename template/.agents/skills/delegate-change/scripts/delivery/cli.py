"""Harness-independent user and attached-supervisor command interface."""
import argparse
from contextlib import ExitStack
import copy
import json
import os
from pathlib import Path
import signal
import sys
import time
import uuid
from . import adapters
from .config import DeliveryError, Repository, SKILL, atomic_json, read_json, setup, set_value, validate, merge, within, save_config, save_local, migrate
from .process import Sandbox
from .runner import Runner, new_state, run_guarded
from .storage import Journal, RepoLock, alive, identity, snapshot


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def public_state(s):
    keys = ('run_id', 'cwd', 'status', 'snapshot', 'counters', 'seconds', 'known_cost',
            'unknown_cost_calls', 'checks', 'next_phase', 'versions', 'subphase', 'active_role','active_check','last_output_time',
            'gate_invocations','reuse_count','outstanding_checks')
    return {**{k: s.get(k) for k in keys},'diagnostic_path':'state.json',
            'outcome_path':'outcome.json', 'measurement_gap':bool(s.get('cost_gap')) or bool(s.get('unknown_cost_calls'))}


def exit_status(s):
    return {'PASSED': 0, 'NEEDS_SUPERVISOR': 5, 'BLOCKED': s.get('exit_code', 5),
            'BUDGET_EXHAUSTED': 6, 'FAILED': 7, 'INTERRUPTED': 130, 'CANCELLED': 130}.get(s['status'], 5)


def parser():
    p = argparse.ArgumentParser(prog='agent-delivery', description='Rollenbasierte Delegation mit geprüften Budgets und Snapshots.')
    commands = p.add_subparsers(dest='command', required=True)
    help_p = commands.add_parser('help'); help_p.add_argument('topic', nargs='?')
    config = commands.add_parser('config')
    config.add_argument('--file'); config.add_argument('--accept-defaults', action='store_true')
    sub = config.add_subparsers(dest='operation')
    show = sub.add_parser('show'); show.add_argument('--json', action='store_true')
    set_p = sub.add_parser('set'); set_p.add_argument('key'); set_p.add_argument('value')
    sub.add_parser('validate')
    sub.add_parser('migrate')
    profile = sub.add_parser('profile')
    profile.add_argument('name', choices=['autonomous'])
    reset = sub.add_parser('reset'); reset.add_argument('--yes', action='store_true')
    doctor = commands.add_parser('doctor'); doctor.add_argument('--live', action='store_true')
    doctor.add_argument('--sandbox-only', action='store_true', help='Check filesystem isolation independently of project configuration and providers')
    doctor.add_argument('--accept-cost', action='store_true'); doctor.add_argument('--resource')
    run = commands.add_parser('run')
    source = run.add_mutually_exclusive_group(required=True)
    source.add_argument('--change'); source.add_argument('--task-file')
    run.add_argument('--config-file'); run.add_argument('--accept-defaults', action='store_true')
    status = commands.add_parser('status'); status.add_argument('run_id', nargs='?')
    status.add_argument('--follow',action='store_true')
    resume = commands.add_parser('resume'); resume.add_argument('run_id')
    resume.add_argument('--decision'); resume.add_argument('--use-current-config', action='store_true')
    cancel = commands.add_parser('cancel'); cancel.add_argument('run_id')
    maintenance = commands.add_parser('maintenance', help='Serialized whole-run retention')
    maintenance.add_argument('operation', choices=['preview','cleanup','finalize'])
    maintenance.add_argument('run_id', nargs='?')
    maintenance.add_argument('--keep-success', type=int, default=2)
    maintenance.add_argument('--keep-failed', type=int, default=5)
    dialog = commands.add_parser('dialog', help='Attached CLI/Telegram dialog')
    ds = dialog.add_subparsers(dest='dialog_operation', required=True)
    for name in ('pair', 'serve', 'pending', 'messages', 'status'):
        ds.add_parser(name)
    op = ds.add_parser('open'); op.add_argument('--codex-thread', help='Explizite lokale Codex-Thread-UUID')
    op.add_argument('--profile', help='Explizites lokales Codex-Profil für die Wiederaufnahme')
    for name in ('claim', 'ack-answer', 'reconcile', 'retry'):
        op = ds.add_parser(name); op.add_argument('question_id'); op.add_argument('--session', required=True)
        if name == 'ack-answer': op.add_argument('--claim', required=True)
        if name == 'reconcile': op.add_argument('--checked', action='store_true', help='Laufzustand und mögliche Aktionen wurden abgeglichen')
    receive = ds.add_parser('receive'); receive.add_argument('--wait', action='store_true')
    ack = ds.add_parser('ack'); ack.add_argument('message_id')
    for name in ('close', 'recover', 'adopt'):
        operation = ds.add_parser(name)
        operation.add_argument('--session', required=True)
        if name == 'adopt':
            operation.add_argument('message_id')
    receive.add_argument('--session', required=True)
    ack.add_argument('--session', required=True)
    ask = ds.add_parser('ask')
    ask.add_argument('--session')
    ask.add_argument('--run-id', required=True)
    ask.add_argument('--text', required=True)
    ask.add_argument('--option', action='append', required=True)
    wait = ds.add_parser('wait'); wait.add_argument('question_id'); wait.add_argument('--session')
    answer = ds.add_parser('answer'); answer.add_argument('question_id'); answer.add_argument('text')
    event = ds.add_parser('event'); event.add_argument('text'); event.add_argument('--tool', action='store_true')
    return p


def configure(repo, args):
    if args.operation == 'migrate':
        migrate(repo)
        print('Konfiguration übernommen; Original im Git-Verzeichnis bleibt als Sicherung erhalten.')
        return
    config, sources = repo.config(require_consent=False)
    if args.operation == 'show':
        # All schema fields are nonsecret; unknown fields are rejected before printing.
        provenance = {}
        def walk(value, prefix=''):
            for key, item in value.items():
                path = prefix + key
                if isinstance(item, dict):
                    walk(item, path + '.')
                else:
                    provenance[path] = 'defaults'
        walk(config)
        for source in ('team', 'local'):
            if source in sources:
                overlay = read_json(sources[source])
                for key in provenance:
                    node = overlay
                    for part in key.split('.'):
                        if not isinstance(node, dict) or part not in node:
                            break
                        node = node[part]
                    else:
                        provenance[key] = source
        if 'local' in sources:
            provenance['configured'] = 'local'
            provenance['resources.availability'] = 'local'
            if config['verification'].get('broker') is not None:
                provenance['verification.broker.program'] = 'local'
        emit({'effective': config, 'sources': sources, 'provenance': provenance})
    elif args.operation == 'validate':
        repo.config()
        emit({'valid': True, 'configured': config['configured']})
    elif args.operation == 'set':
        # An unrelated edit must not approve inherited broker settings.
        repo.config()
        updated = set_value(config, args.key, json.loads(args.value))
        if args.key == 'review.final_repair_max':
            reserve = 1 + 2 * updated['review']['final_repair_max']
            updated['budget']['final_reserve_calls'] = max(
                updated['budget']['final_reserve_calls'], reserve)
        validate(updated, repo.root)
        save_config(repo, updated)
        print('Konfiguration atomar aktualisiert; aktive Runs behalten ihren Snapshot.')
    elif args.operation == 'profile':
        repo.config()
        config['budget'].update(max_calls=80, max_wall_minutes=2880, max_call_minutes=60,
                                final_reserve_calls=16, final_reserve_minutes=720,
                                final_check_minutes=sum(c['timeout_minutes'] for c in config['verification']['checks'] if c['required']))
        config['repair'].update(regular_soft=15, regular_hard=15, max_total=15)
        config['review']['final_repair_max'] = 5
        validate(config, repo.root)
        save_config(repo, config)
        print('Autonomieprofil in Projektkonfiguration gespeichert; bestehende Runs unverändert.')
    elif args.operation == 'reset':
        if not args.yes and (not sys.stdin.isatty() or input('Projektkonfiguration zurücksetzen? [ja/NEIN] ').strip().lower() != 'ja'):
            raise DeliveryError('Reset benötigt ausdrückliche Bestätigung')
        save_config(repo, read_json(SKILL / 'config/defaults.json'))
        print('Konfiguration zurückgesetzt; Laufdaten erhalten.')
    elif args.file:
        if not args.accept_defaults:
            raise DeliveryError('--file benötigt --accept-defaults als ausdrückliche Annahme')
        imported = read_json(args.file)
        if not isinstance(imported, dict):
            raise DeliveryError('Importkonfiguration muss ein Objekt sein')
        proposed = merge(config, imported)
        if not isinstance(proposed['resources'], list):
            raise DeliveryError('Ressourcen müssen eine Liste sein')
        for resource in proposed['resources']:
            if not isinstance(resource, dict):
                raise DeliveryError('Ressource muss ein Objekt sein')
            resource.setdefault('availability', 'unverified')
        if not isinstance(proposed['verification'], dict):
            raise DeliveryError('Prüfkonfiguration muss ein Objekt sein')
        broker = proposed['verification'].get('broker')
        if broker is not None and not isinstance(broker, dict):
            raise DeliveryError('Prüf-Broker muss ein Objekt sein')
        if broker is not None and 'program' not in broker:
            local = read_json(repo.local_config_path) if repo.local_config_path.exists() else {}
            if not local.get('broker_program'):
                raise DeliveryError('Prüf-Broker benötigt lokalen broker_program-Pfad')
            broker['program'] = local['broker_program']
        proposed['configured'] = True
        validate(proposed, repo.root)
        save_config(repo, proposed, approve=True)
        print('Projektkonfiguration gespeichert und lokal bestätigt.')
    elif not sys.stdin.isatty():
        raise DeliveryError('CONFIG_REQUIRED: TTY oder config --file DATEI --accept-defaults erforderlich', 3)
    else:
        setup(repo, config)


def load_task(repo, args, config):
    if args.task_file:
        return read_json(args.task_file)
    change = args.change
    if not change or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_' for c in change):
        raise DeliveryError('Ungültige Change-ID')
    path = within(repo.root, 'openspec/changes/' + change)
    if not path.is_dir():
        raise DeliveryError('OpenSpec-Change nicht gefunden')
    # Native OpenSpec requirements remain context; no LLM or guessed task selection.
    context = sorted(p.relative_to(repo.root).as_posix() for p in path.rglob('*.md'))
    if not context:
        raise DeliveryError('Change enthält keine Anforderungsdokumente')
    return {'task_id': change, 'run_id': 'new', 'role': 'implementer',
            'goal': f'OpenSpec-Change {change} vollständig umsetzen',
            'acceptance_criteria': [f'Alle Anforderungen und Tasks des Changes {change} sind nachweisbar erfüllt'],
            'dependencies': [], 'context_files': context, 'write_scope': ['.'],
            'non_goals': ['Keine Commits, Pushes, Deployments; keine Abschwächung der OpenSpec-Anforderungen'],
            'check_ids': [c['id'] for c in config['verification']['checks'] if c['required']],
            'base_snapshot': snapshot(repo.root), 'max_minutes': config['budget']['max_call_minutes'],
            'premium_exception_reason': None}


def start(repo, args):
    if os.environ.get('AGENT_DELIVERY_WORKER'):
        raise DeliveryError('Rekursive Worker-Delegation ist deaktiviert', 4)
    config, _ = repo.config(require_consent=False)
    if args.config_file:
        configure(repo, argparse.Namespace(operation=None, file=args.config_file, accept_defaults=args.accept_defaults))
        config, _ = repo.config()
    if not config['configured']:
        if not sys.stdin.isatty():
            raise DeliveryError('CONFIG_REQUIRED: agent-delivery config oder explizite --config-file/--accept-defaults', 3)
        config = setup(repo, config)
    # Execute only after full validation and local broker consent.
    config, _ = repo.config()
    task = load_task(repo, args, config)
    run_id = uuid.uuid4().hex
    with RepoLock(repo, run_id):
        from .retention import CleanupBoundary, ensure_reserve
        cleanup = CleanupBoundary(repo, run_id)
        ensure_reserve(repo, repo.data, run_id, cleanup=cleanup)
        cleanup.sweep()
        s = new_state(repo, config, task, run_id)
        journal = Journal.create(repo, s)
        s['runner_process'] = {'pid': os.getpid(), 'start': identity(os.getpid())}
        journal.save(s)
        runner = Runner(repo, journal, s)
        runner.cleanup = cleanup
        state = run_guarded(runner)
        if state['status'] == 'NEEDS_SUPERVISOR' and not state['tasks']:
            proposal = {'action': 'plan', 'snapshot': state['snapshot'],
                        'reason': 'Durch Supervisor prüfen: kohärentes einzelnes Arbeitspaket', 'packages': [task]}
            atomic_json(journal.path / 'plan.proposal.json', proposal)
        emit(public_state(state))
        return exit_status(state)


def resume(repo, args):
    if os.environ.get('AGENT_DELIVERY_WORKER'):
        raise DeliveryError('Rekursive Delegation deaktiviert', 4)
    with RepoLock(repo, args.run_id):
        from .retention import CleanupBoundary, recover
        recover(repo)
        journal = Journal(repo, args.run_id)
        s = journal.load()
        cleanup = CleanupBoundary(repo, args.run_id)
        if not s.get('disk_pressure'):
            cleanup.sweep()
        journal.verify_receipts()
        if s['cwd'] != str(repo.root):
            raise DeliveryError('Resume muss im ursprünglichen Worktree erfolgen')
        if alive(s.get('active_process')):
            raise DeliveryError('BLOCKED: Agent noch aktiv', 5)
        journal.reconcile_attempts(s)
        if s['status'] == 'CANCELLED':
            emit(public_state(s)); return exit_status(s)
        runner = Runner(repo, journal, s)
        runner.cleanup = cleanup
        selected_config = repo.config()[0] if args.use_current_config else s['config']
        selected_prompts = ({role:(SKILL/'prompts'/(role.replace('_','-')+'.md')).read_text()
                             for role in selected_config['roles']}
                            if args.use_current_config else s['prompts'])
        config_changed = selected_config != s['config'] or selected_prompts != s['prompts']
        # The complete execution config participates in receipt identity,
        # including budgets and repair limits. Identical adoption is a no-op.
        requires_replan = config_changed
        if journal.backend == 'json' and not runner.optimized():
            # Existing JSON schedules allow limit-only adoption without losing
            # the approved plan or phase. SQLite and optimized runs retain full
            # execution identity binding, including these limits.
            policies = []
            for config in (s['config'], selected_config):
                policy = copy.deepcopy(config)
                policy.pop('budget', None)
                policy.pop('repair', None)
                policy['review'].pop('final_repair_max', None)
                policy['verification'].setdefault('schedule', 'legacy')
                policies.append(policy)
            requires_replan = policies[0] != policies[1] or selected_prompts != s['prompts']
        completion_invalidated = False
        if s['status'] == 'PASSED' and s['snapshot'] == snapshot(repo.root) and not config_changed:
            try:
                # Resume accepts completion through the same predicate as the
                # original finalization, even without an eligible reuse key.
                runner.validate_completion()
            except DeliveryError as exc:
                completion_invalidated = True
                journal.event('receipt_decision', reused=False,
                              reason='completion-validation', detail=str(exc))
            if not completion_invalidated:
                emit(public_state(s)); return exit_status(s)
        previous_owner=copy.deepcopy(s.get('runner_process'))
        previous_status=s['status']
        def prepare():
            owner=previous_owner
            if owner and not alive(owner) and previous_status not in ('PASSED','FAILED','BLOCKED','BUDGET_EXHAUSTED','CANCELLED','INTERRUPTED') and not (previous_status=='NEEDS_SUPERVISOR'):
                runner.transition('INTERRUPTED','Lost runner ownership; checkpoint retained for reconciliation')
            runner.reconcile_import()
            if s.get('reserved_seconds'):
                s['seconds'] += s.pop('reserved_seconds')
            invalidated = completion_invalidated
            current = snapshot(repo.root)
            if current != s['snapshot'] or s.get('pending_import') or s.get('inflight_phase'):
                s.update(snapshot=current, review_snapshot=None, final_snapshot=None, checks=[], sessions={},
                         pending_import=None, inflight_phase=None)
                s['brief']['snapshot'] = current
                invalidated = True
            if args.use_current_config:
                c = selected_config
                s['cost_gap'] = s.get('cost_gap') or 'earlier attached supervisor usage is unmeasured'
                prompts = selected_prompts
                if prompts!=s['prompts']:
                    backup='prompt-backups/'+uuid.uuid4().hex+'.json'
                    atomic_json(journal.path/backup,s['prompts'])
                    s['prompts']=prompts
                    journal.event('prompts_adopted',backup_path=backup)
                    invalidated=True
                s['config'] = c; runner.c = c
                runner.direct=c['execution'].get('mode','sandbox')=='direct'
                invalidated = invalidated or requires_replan
            for harness, version in list(s['versions'].items()):
                actual = adapters.probe(harness)
                if actual['version'] != version:
                    invalidated = True
            if invalidated:
                s['tasks'] = []
                s['task_index'] = 0
                s['sessions'] = {}
                s['final_repair_task'] = None
                if s.get('final_context'):
                    s['after_check'] = 'PRE_FINAL_CHECK'
                runner.handoff('Externe Änderung/Konfiguration/Version: Neuplanung; alle Budgets erhalten',
                               'CHECK' if s.get('final_context') else 'IMPLEMENT')
            elif s['status'] in ('INTERRUPTED', 'FAILED', 'BLOCKED', 'BUDGET_EXHAUSTED'):
                runner.handoff('Unterbrochene Arbeit prüfen; kein blinder Neustart eines Schreibers', s.get('next_phase', 'IMPLEMENT'))
            if args.use_current_config:
                runner.save()
            runner.preflight()
            if args.decision:
                runner.decision(read_json(args.decision))
        s['runner_process'] = {'pid': os.getpid(), 'start': identity(os.getpid())}
        s.pop('retention_finalized', None)
        journal.save(s)
        state = run_guarded(runner,prepare=prepare)
        emit(public_state(state))
        return exit_status(state)


def stop_for_cancel(repo, run_id):
    """Advisory process reads only: the runner may still own the repository lock.

    Never publish into the run here. It may already be a deletion target.
    SIGTERM checkpoints an active runner as INTERRUPTED; cancel commits CANCELLED
    after acquiring its lock and revalidating the run.
    """
    from .retention import directory_identity
    journal = Journal(repo, run_id)
    target_identity = directory_identity(journal.path)
    s = journal.load()
    if s['status'] in ('PASSED', 'CANCELLED'):
        return target_identity
    lock_path = repo.data / 'lock'
    owner = read_json(lock_path) if lock_path.exists() and lock_path.stat().st_size else None
    runner = s.get('runner_process')
    if (owner and owner['run_id'] == run_id and alive(owner) and runner and
            all(owner.get(key) == runner.get(key) for key in ('pid', 'start'))):
        try:
            os.kill(owner['pid'], signal.SIGTERM)
        except ProcessLookupError:
            pass
        until = time.monotonic() + 5
        while alive(owner) and time.monotonic() < until:
            time.sleep(.05)
        if alive(owner):
            raise DeliveryError('BLOCKED: Runner beendet sich noch; erneut Status prüfen', 5)
    child = s.get('active_process')
    try:
        if alive(child) and os.getpgid(child['pid']) == child['pid']:
            os.killpg(child['pid'], signal.SIGTERM)
            time.sleep(.1)
            if alive(child):
                os.killpg(child['pid'], signal.SIGKILL)
    except ProcessLookupError:
        pass
    return target_identity


def cancel(repo, args):
    from .retention import recover, directory_identity
    with ExitStack() as stack:
        expected = None
        try:
            stack.enter_context(RepoLock(repo, args.run_id))
        except DeliveryError as exc:
            if not str(exc).startswith('BLOCKED:'):
                raise
            expected = stop_for_cancel(repo, args.run_id)
            # Nonblocking retry: a slow runner or maintenance still reports busy.
            stack.enter_context(RepoLock(repo, args.run_id))
        recover(repo)
        journal = Journal(repo, args.run_id)
        actual = directory_identity(journal.path)  # Reject symlink/replacement.
        if expected is not None and actual != expected:
            raise DeliveryError('RETENTION_IDENTITY: cancel target replaced; preserved', 5)
        s = journal.load()
        if s['status'] in ('PASSED', 'CANCELLED'):
            emit(public_state(s)); return 0
        s.update(status='CANCELLED', active_process=None, reason='Explizit abgebrochen')
        from .outcomes import publish, invalidate_completion
        invalidate_completion(journal); publish(journal,s)
        journal.save(s); journal.event('cancelled')
    emit(public_state(s)); return 0


def main(argv=None):
    os.umask(0o077)
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parser().parse_args(argv)
    try:
        if args.command == 'help':
            print((SKILL / 'references/help.md').read_text())
            return 0
        if args.command == 'doctor':
            if args.sandbox_only:
                if args.live:
                    raise DeliveryError('--sandbox-only kann nicht mit --live kombiniert werden')
                sandbox = Sandbox().diagnose()
                emit({'filesystem_sandbox': sandbox['available'], 'sandbox_diagnostics': sandbox})
                return 0 if sandbox['available'] else 4
            probes = {h: adapters.probe(h) for h in adapters.HARNESS_BINARIES}
            try:
                direct = Repository().config()[0]['execution'].get('mode', 'sandbox') == 'direct'
            except DeliveryError as exc:
                if 'Nicht in einem' not in str(exc):
                    raise
                direct = False
            sandbox = {'available': True, 'mode': 'direct', 'reason': None} if direct else Sandbox().diagnose()
            emit({'harnesses': probes, 'filesystem_sandbox': sandbox['available'], 'sandbox_diagnostics': sandbox,
                  'auth_note': 'present = lokale Anmeldung, keine bestätigte Provider-Nutzbarkeit'})
            if args.live:
                if not args.accept_cost or not args.resource:
                    raise DeliveryError('Live-Smoke benötigt --accept-cost --resource ID (höchstens ein 60s-Aufruf)')
                return live_probe(Repository(), args)
            return 0 if sandbox['available'] and all(p['capabilities'] for p in probes.values()) else 4
        repo = Repository()
        if args.command == 'dialog':
            from .dialog import command
            command(repo, args)
            return 0
        if args.command == 'config':
            configure(repo, args); return 0
        if args.command == 'run':
            return start(repo, args)
        if args.command == 'resume':
            return resume(repo, args)
        if args.command == 'cancel':
            return cancel(repo, args)
        if args.command == 'maintenance':
            from .retention import inventory, accounting, sweep, finalize
            if min(args.keep_success, args.keep_failed) < 0:
                raise DeliveryError('retention counts must be nonnegative')
            if not (repo.data / 'lock').exists() and args.operation == 'preview':
                emit({'status':'initialization-required'}); return 0
            try:
                with RepoLock(repo, 'maintenance', read_only=args.operation == 'preview'):
                    if args.operation == 'cleanup':
                        deleted = sweep(repo, keep_success=args.keep_success, keep_failed=args.keep_failed)
                    elif args.operation == 'finalize':
                        if not args.run_id:
                            raise DeliveryError('finalize requires run_id')
                        from .retention import recover
                        recover(repo)
                        finalize(repo, args.run_id)
                    view = inventory(repo, keep_success=args.keep_success, keep_failed=args.keep_failed)
                    view['usage'] = accounting(repo, view)
                    if args.operation == 'cleanup': view['deleted'] = deleted
                    emit(view)
            except DeliveryError as exc:
                if str(exc).startswith('BLOCKED:'):
                    emit({'status':'busy', 'reason':str(exc)}); return 5
                if args.operation == 'preview':
                    emit({'status':'unavailable', 'reason':str(exc)}); return 5
                raise
            return 0
        if args.command == 'status':
            if args.run_id:
                journal = Journal(repo, args.run_id)
            else:
                runs = sorted(set((repo.data / 'runs').glob('*/state.json')) | set((repo.data / 'runs').glob('*/backend.json')), key=lambda p: p.stat().st_mtime)
                if not runs:
                    raise DeliveryError('Keine Läufe vorhanden')
                journal = Journal(repo, runs[-1].parent.name)
            while True:
                state=journal.load()
                public=public_state(state)
                owner=state.get('runner_process')
                public['runner_alive']=alive(owner)
                public['child_alive']=alive(state.get('active_process'))
                public['outcome_available'] = None  # Unknown until artifact lock is acquired.
                from .progress import live_progress
                progress = live_progress(repo, state)
                if progress:
                    public['progress'] = progress
                    for key in ('seconds', 'subphase', 'active_role', 'active_check', 'last_output_time',
                                'gate_invocations', 'reuse_count', 'outstanding_checks'):
                        public[key] = progress.get(key)
                    public['child_alive'] = alive(progress.get('child'))
                # Artifact readers use the same non-mutating lock as preview.
                try:
                    with RepoLock(repo, 'status', read_only=True):
                        progress=journal.path/'progress.json'
                        if 'progress' not in public and progress.exists(): public['progress']=read_json(progress)
                        public['outcome_available']=(journal.path/'outcome.json').exists()
                        from .retention import inventory, accounting
                        view = inventory(repo)
                        public['retention'] = {**view, 'usage':accounting(repo, view)}
                except FileNotFoundError:
                    public['artifact_access'] = 'initialization-required'
                except DeliveryError as exc:
                    if not str(exc).startswith('BLOCKED:'): raise
                    public['artifact_access'] = 'busy'
                if owner and not alive(owner) and state['status'] not in ('PASSED','FAILED','BLOCKED','BUDGET_EXHAUSTED','CANCELLED','INTERRUPTED') and not (state['status']=='NEEDS_SUPERVISOR'):
                    public['ownership']='LOST'
                emit(public)
                if not args.follow or not alive(owner): return 0
                time.sleep(1)
    except (DeliveryError, ValueError, OSError) as exc:
        if isinstance(exc, DeliveryError):
            print(str(exc), file=sys.stderr); return exc.code
        print(f'Fehler: {type(exc).__name__}; Eingaben/Pfade prüfen', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Abgebrochen', file=sys.stderr); return 130


def live_probe(repo, args):
    """Explicit one-call smoke through the same sandbox, state and budget path."""
    config, _ = repo.config()
    resources = [r for r in config['resources'] if r['id'] == args.resource]
    if not resources or not resources[0]['model_id']:
        raise DeliveryError('Live-Smoke benötigt eine konkrete Modell-ID')
    resource = copy.deepcopy(resources[0]); resource['availability'] = 'ready'
    config = copy.deepcopy(config)
    config['configured'] = True
    config['resources'] = [resource]
    resource['supported_roles'] = list(config['roles'])
    for binding in config['roles'].values():
        binding['candidates'] = [resource['id']]
    task = {'task_id': 'live-smoke', 'run_id': 'new', 'role': 'implementer',
            'goal': 'Lies AGENTS.md falls vorhanden mit einem Dateitool. Keine Änderungen. Liefere einen gültigen Bericht.',
            'acceptance_criteria': ['Mindestens eine Repositorydatei mit einem Tool gelesen und Inhalt im Bericht belegt'],
            'dependencies': [], 'context_files': [], 'write_scope': ['.'], 'non_goals': ['Keine Änderungen'],
            'check_ids': [], 'base_snapshot': snapshot(repo.root), 'max_minutes': 1, 'premium_exception_reason': None}
    run_id = 'smoke-' + uuid.uuid4().hex
    with RepoLock(repo, run_id):
        state = new_state(repo, config, task, run_id)
        journal = Journal.create(repo, state)
        runner = Runner(repo, journal, state)
        if not runner.direct and not runner.sandbox.probe():
            raise DeliveryError('RESOURCE_UNAVAILABLE: Sandbox fehlt', 4)
        journal.save(state)
        try:
            report = runner.invoke('reviewer', task)
            ok = runner.approved(report, task)
        except DeliveryError as exc:
            runner.fail(exc)
            raise
        runner.transition('PASSED' if ok else 'FAILED', 'Live-Smoke, keine Qualitätsfreigabe eines Changes')
        emit({'run_id': run_id, 'report': report, 'model': resource['model_id'], 'usage': state['known_cost'], 'cost_unknown': state['unknown_cost_calls']})
        if ok:
            local = read_json(repo.local_config_path) if repo.local_config_path.exists() else {}
            local.setdefault('availability', {})[args.resource] = 'ready'
            save_local(repo, local)
        return 0 if ok else 7
