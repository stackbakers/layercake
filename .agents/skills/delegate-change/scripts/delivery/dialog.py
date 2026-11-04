"""Durable CLI/Telegram mailbox for an active attached supervisor session."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import select
import subprocess
import sys
import time
import urllib.request
import uuid
from .config import DeliveryError, atomic_json, read_json


class Mailbox:
    def __init__(self, root):
        self.root = root / 'dialog'
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = self.root / 'mailbox.json'

    @contextlib.contextmanager
    def edit(self):
        with open(self.root / 'lock', 'a+') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = read_json(self.path) if self.path.exists() else {
                'questions': {}, 'outbox': [], 'tools': [], 'interval': 0,
                'verbosity': 'normal', 'last_digest': time.time(), 'offset': 0,
                'last_update_at': None, 'seen_updates': []}
            original = json.dumps(state, sort_keys=True) if self.path.exists() else None
            if 'seen_updates' not in state:
                # Legacy data has no receive history. For one retention window,
                # quarantine ambiguous lower IDs instead of guessing their age.
                state['legacy_cursor'] = {'offset': state['offset'],
                                          'until': time.time() + 86400}
                state['seen_updates'] = []
                state['last_update_at'] = None
            legacy = state.get('legacy_cursor')
            if legacy and 'until' not in legacy:
                # Upgrade the earlier mtime-based migration as well.
                legacy.pop('saved_at', None)
                legacy['until'] = time.time() + 86400
            yield state
            if json.dumps(state, sort_keys=True) != original:
                atomic_json(self.path, state)

    def event(self, text, tool=False):
        if not text.strip():
            raise DeliveryError('Leere Mitteilung')
        with self.edit() as s:
            # Disabled reports do not accumulate an unlimited history.
            if not tool or s['interval']:
                s['tools' if tool else 'outbox'].append({'id': uuid.uuid4().hex, 'text': text, 'time': time.time()})

    def ask(self, run, text, options, session=None):
        if not run.strip() or not text.strip() or not options or any(not x.strip() for x in options):
            raise DeliveryError('Lauf, Frage und mindestens eine nichtleere Option erforderlich')
        key = uuid.uuid4().hex[:12]
        with self.edit() as s:
            q = {'id': key, 'run': run, 'text': text, 'options': options + ['Andere Weisung'], 'answer': None}
            if session:
                self.check_session(s, session)
                q['session'] = session
            s['questions'][key] = q
            s['outbox'].append({'id': uuid.uuid4().hex, 'text': render(q), 'question': key, 'time': time.time()})
        return q

    def answer(self, key, value, source):
        with self.edit() as s:
            return answer_question(s, key, value, source)

    def open_session(self, codex_thread=None, project=None, profile=None):
        if profile is not None and (not codex_thread or not profile.strip() or profile.startswith('-')):
            raise DeliveryError('Profil erfordert eine Codex-Thread-Bindung und einen gültigen Namen')
        if codex_thread:
            try:
                codex_thread = str(uuid.UUID(codex_thread))
                context = os.environ.get('CODEX_THREAD_ID')
                if context and str(uuid.UUID(context)) != codex_thread:
                    raise DeliveryError('Codex-Thread widerspricht lokalem Kontext')
            except ValueError:
                raise DeliveryError('Ungültige Codex-Thread-UUID') from None
        key = uuid.uuid4().hex
        with self.edit() as s:
            s.pop('binding', None)
            if codex_thread:
                home = str(Path(os.environ.get('CODEX_HOME') or '~/.codex').expanduser().resolve())
                s['binding'] = {'session': key, 'thread': codex_thread, 'project': str(project.resolve()),
                                'codex_home': home, 'profile': profile}
            s['session'] = key
            s['session_started_at'] = time.time()
        return key

    def close_session(self, session):
        with self.edit() as s:
            self.check_session(s, session)
            s.pop('session')
            s.pop('binding', None)
            s.pop('session_started_at', None)

    @staticmethod
    def check_session(s, session):
        if not session or s.get('session') != session:
            raise DeliveryError('Keine passende aktive Dialogsitzung')

    def receive(self, session, block=False):
        """Claim once; nested waits skip messages already being handled."""
        while True:
            with self.edit() as s:
                self.check_session(s, session)
                for message in s.get('messages', []):
                    if message.get('session') == session and not message.get('claimed'):
                        message['claimed'] = True
                        return dict(message)
            if not block:
                return None
            time.sleep(.25)

    def recover(self, session):
        with self.edit() as s:
            self.check_session(s, session)
            for message in s.get('messages', []):
                if message.get('session') == session:
                    message.pop('claimed', None)

    def adopt(self, session, key):
        with self.edit() as s:
            self.check_session(s, session)
            for message in s.get('messages', []):
                if message['id'] == key:
                    message['session'] = session
                    message.pop('claimed', None)
                    return
            raise DeliveryError('Unbekannte Nachricht')

    def acknowledge(self, session, key):
        with self.edit() as s:
            self.check_session(s, session)
            s['messages'] = [m for m in s.get('messages', [])
                             if not (m['id'] == key and m.get('session') == session)]


def answer_question(s, key, value, source):
    """Apply an answer inside the caller's mailbox transaction."""
    parts = value.strip().split(maxsplit=1)
    try:
        option = int(parts[0])
    except (IndexError, ValueError):
        raise DeliveryError('Antwort: NUMMER [zusätzliche Weisung]') from None
    guidance = parts[1].strip() if len(parts) > 1 else ''
    q = s['questions'].get(key)
    if not q:
        raise DeliveryError('Unbekannte Frage')
    if q['answer'] is not None:
        return False
    if not 1 <= option <= len(q['options']) or (option == len(q['options']) and not guidance):
        raise DeliveryError('Ungültige Option oder fehlende andere Weisung')
    q['answer'] = {'option': option, 'guidance': guidance, 'source': source, 'time': time.time()}
    binding = s.get('binding')
    if binding and q.get('session') == s.get('session') == binding['session']:
        q['handoff'] = {'session': binding['session'], 'thread': binding['thread'],
                        'project': binding['project'], 'codex_home': binding.get('codex_home'),
                        'profile': binding.get('profile'), 'state': 'pending', 'attempts': 0,
                        'last_attempt': None, 'error': None}
    s['outbox'].append({'id': uuid.uuid4().hex, 'text': f'Frage {key}: Antwort über {source} gespeichert; Übernahme noch nicht bestätigt.', 'time': time.time()})
    return True



def handoff_for(s, key, session):
    Mailbox.check_session(s, session)
    q = s['questions'].get(key)
    h = q.get('handoff') if q else None
    binding = s.get('binding')
    if (not h or not binding or h['session'] != session or binding['session'] != session
            or any(binding.get(k) != h.get(k) for k in ('thread', 'project', 'codex_home', 'profile'))
            or not h.get('codex_home')):
        raise DeliveryError('Keine gültige gebundene Übergabe')
    return h


def claim_answer(s, key, session):
    h = handoff_for(s, key, session)
    if h['state'] not in ('pending', 'requested'):
        return None
    h['state'] = 'claimed'
    h['claim'] = uuid.uuid4().hex
    return {'question_id': key, 'answer': dict(s['questions'][key]['answer']), 'claim': h['claim']}


QUEUE_TIMEOUT = 15


def process_handoffs(box, now=None):
    with box.edit() as s:
        candidates = list(s['questions'])
    for key in candidates:
        with box.edit() as s:
            q = s['questions'].get(key, {})
            h = q.get('handoff')
            if not h or h['state'] not in ('pending', 'requested') or h['attempts'] >= 3:
                continue
            attempt_time = time.time() if now is None else now
            if h['last_attempt'] is not None and attempt_time - h['last_attempt'] < 30:
                continue
            try:
                handoff_for(s, key, h['session'])
            except DeliveryError:
                continue
            h['attempts'] += 1
            h['last_attempt'] = attempt_time
            h['state'] = 'pending'
            target = dict(h)
        # Recheck immediately before invoking the external process. Claims and
        # closed sessions are also checked on the receiving side.
        with box.edit() as s:
            try:
                current = handoff_for(s, key, target['session'])
                if current['state'] != 'pending' or current['attempts'] != target['attempts']:
                    continue
            except DeliveryError:
                continue
        message = (f"Gespeicherte Antwort übernehmen: agent-delivery dialog claim {key} "
                   f"--session {target['session']}. Laufzustand und Freigaben prüfen; "
                   "CLAIM auf den zurückgegebenen Claim setzen und danach "
                   f"agent-delivery dialog ack-answer {key} --session {target['session']} "
                   '--claim "$CLAIM" ausführen. Dieser Hinweis ist keine Freigabe.')
        try:
            command = ['codex']
            if target.get('profile') is not None:
                command += ['--profile', target['profile']]
            command += ['queue', '--thread', target['thread'], '--message', message, '--resume']
            env = dict(os.environ, CODEX_HOME=target['codex_home'])
            result = subprocess.run(command, cwd=target['project'], env=env,
                                    capture_output=True, text=True, timeout=QUEUE_TIMEOUT, check=False)
            output = (result.stdout + '\n' + result.stderr).strip()
            category = 'exit_error' if result.returncode else 'resume_warning' if 'warn' in output.lower() else None
            exit_code = result.returncode
            error = ('Codex queue fehlgeschlagen' if result.returncode else
                     'Codex meldet Warnung zur Wiederaufnahme' if category else None)
        except (OSError, subprocess.TimeoutExpired) as exc:
            category = ('timeout' if isinstance(exc, subprocess.TimeoutExpired) else
                        'missing_executable' if isinstance(exc, FileNotFoundError) else 'os_error')
            exit_code = None
            error = 'Codex queue nicht verfügbar oder Zeitlimit überschritten: ' + type(exc).__name__
        with box.edit() as s:
            try:
                h = handoff_for(s, key, target['session'])
            except DeliveryError:
                continue
            if h and h['state'] == 'pending' and h['attempts'] == target['attempts']:
                h['error'] = error
                h['error_category'] = category
                h['exit_code'] = exit_code
                if not error:
                    h['state'] = 'requested'


def handoff_status(s, key, h):
    """Provide actionable hints only for the current, valid binding."""
    result = dict(h)
    try:
        handoff_for(s, key, h['session'])
    except DeliveryError:
        result['hint'] = 'Bindung ungültig; gespeicherte Antwort bewusst manuell prüfen.'
        return result
    session = h['session']
    if h['state'] in ('pending', 'requested'):
        result['hint'] = (f'agent-delivery dialog retry {key} --session {session}; '
                          f'agent-delivery dialog claim {key} --session {session}')
    elif h['state'] in ('claimed', 'needs-reconciliation'):
        result['hint'] = f'Ungeklärten Claim abgleichen: agent-delivery dialog reconcile {key} --session {session}'
    else:
        result['hint'] = 'Übernahme bestätigt.'
    return result


def render(q):
    return (f"[{q['run']}] Frage {q['id']}: {q['text']}\n" +
            '\n'.join(f'{i}. {text}' for i, text in enumerate(q['options'], 1)) +
            f"\n/answer {q['id']} NUMMER [zusätzliche Weisung]\nDie vollständige Nachricht gilt sofort als Antwort.")


class Telegram:
    def __init__(self, token):
        self.token = token

    def call(self, method, **data):
        request = urllib.request.Request('https://api.telegram.org/bot' + self.token + '/' + method,
                                         data=json.dumps(data).encode(), headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                result = json.load(response)
            if not result.get('ok'):
                raise ValueError('API failure')
            return result['result']
        except Exception:
            # Network errors may contain the secret URL. Never propagate them.
            raise DeliveryError('Telegram nicht erreichbar oder API-Anfrage abgelehnt') from None

    def send(self, chat, text):
        for start in range(0, len(text), 3500):
            self.call('sendMessage', chat_id=chat, text=text[start:start + 3500])


def incoming(box, update):
    message = update.get('message', {})
    chat, user = message.get('chat', {}), message.get('from', {})
    text = message.get('text', '').strip()
    fingerprint = hashlib.sha256(json.dumps(update, sort_keys=True).encode()).hexdigest()
    reply = None
    with box.edit() as s:
        # IDs may restart randomly after a week. Deduplicate complete updates,
        # including message identity/date, rather than assuming monotonic IDs.
        if fingerprint in s.get('seen_updates', []):
            return
        # Telegram returns at most 100 updates per batch. Keep several batches
        # across crashes before the next getUpdates acknowledges the cursor.
        s['seen_updates'] = (s.get('seen_updates', []) + [fingerprint])[-1024:]
        s['last_update_at'] = time.time()
        # Effects, queued acknowledgement and cursor commit together, without I/O.
        s['offset'] = update['update_id'] + 1
        if chat.get('type') != 'private' or not user.get('id') or not text:
            return
        pair = s.get('pair')
        if not pair:
            if (s.get('code') and time.time() < s.get('code_until', 0) and
                    secrets.compare_digest(text.removeprefix('/start ').encode(), s['code'].encode())):
                s['pair'] = {'chat': chat['id'], 'user': user['id']}
                s.pop('code', None)
                reply = 'Verbunden. /tools off|MINUTEN; /verbosity kurz|normal|ausführlich; /status'
        elif pair == {'chat': chat.get('id'), 'user': user.get('id')}:
            if text.startswith('/confirm '):
                key = text.split(maxsplit=1)[1]
                pending = s.get('legacy_pending', {}).pop(key, None)
                if pending is None:
                    s['outbox'].append({'id': uuid.uuid4().hex,
                        'text': 'Unbekannte oder bereits bestätigte Übernahme-ID.', 'time': time.time()})
                    return
                text = pending['text']
            else:
                legacy = s.get('legacy_cursor')
                if (legacy and time.time() < legacy['until'] and
                        update['update_id'] < legacy['offset'] and text != '/status'):
                    # Persist before acknowledging Telegram. Never infer processing
                    # from file timestamps, which also reflect outgoing events.
                    key = fingerprint[:16]
                    s.setdefault('legacy_pending', {})[key] = {'text': text, 'update_id': update['update_id']}
                    s['outbox'].append({'id': uuid.uuid4().hex, 'time': time.time(),
                        'text': 'Nach Upgrade ist unklar, ob diese Nachricht bereits verarbeitet wurde: ' +
                                text + '\nEinmalig ausführen: /confirm ' + key})
                    return
            if text.startswith('/tools '):
                value = text.split(maxsplit=1)[1]
                if value == 'off' or (value.isascii() and value.isdigit() and 1 <= int(value) <= 1440):
                    s['interval'] = 0 if value == 'off' else int(value)
                    s['last_digest'] = time.time()
                    s['tools'] = []
                    reply = 'Tool-Intervall: ' + value
                else:
                    reply = 'Intervall: off oder 1–1440 Minuten'
            elif text.startswith('/verbosity '):
                value = text.split(maxsplit=1)[1]
                if value in ('kurz', 'normal', 'ausführlich'):
                    s['verbosity'] = value
                reply = 'Detailgrad: ' + s['verbosity']
            elif text == '/status':
                pending = [q['id'] for q in s['questions'].values() if q['answer'] is None]
                reply = f"Tools: {s['interval']} min; {s['verbosity']}; offene Fragen: {', '.join(pending) or 'keine'}"
                reply += f"; wartende Nachrichten: {len(s.get('messages', []))}"
                for q in s['questions'].values():
                    h = q.get('handoff')
                    if h:
                        info = handoff_status(s, q['id'], h)
                        reply += (f"\nFrage {q['id']}: Antwort gespeichert; Übergabe {h['state']}; "
                                  f"Versuche {h['attempts']}/3; Fehlerkategorie: {h.get('error_category') or 'keine'}; "
                                  f"Exitcode: {h.get('exit_code')}; {info['hint']}")
                reply += f"\nEmpfängeraktivität: {s.get('receiver_activity') or 'unbekannt'} (gegebenenfalls ausgefallen)"
                if s.get('legacy_pending'):
                    reply += '\nOffene Übernahmen: ' + ', '.join('/confirm ' + key for key in s['legacy_pending'])
            elif text.startswith('/answer '):
                reply = 'ANSWER'
            elif not text.startswith('/'):
                # Telegram dates have second precision. The opening second is
                # ambiguous, as are missing dates and pre-upgrade registrations.
                sent_at = message.get('date')
                started_at = s.get('session_started_at')
                session = (s.get('session') if type(sent_at) is int and
                           isinstance(started_at, (int, float)) and
                           sent_at > int(started_at) else None)
                s.setdefault('messages', []).append({'id': uuid.uuid4().hex,
                    'text': text, 'source': 'Telegram', 'time': time.time(),
                    'session': session, 'sent_at': sent_at})
                reply = ('Für die registrierte CLI-Sitzung gespeichert; eine beendete Sitzung wird nicht geweckt.'
                         if session else 'Sitzungszuordnung unklar; Nachricht zur ausdrücklichen Übernahme gespeichert.')
            else:
                reply = '/answer FRAGE-ID NUMMER [Weisung], /tools off|MINUTEN, /verbosity kurz|normal|ausführlich, /status'
        if reply == 'ANSWER':
            try:
                _, key, value = text.split(maxsplit=2)
                accepted = answer_question(s, key, value, 'Telegram')
                reply = (('Antwort gespeichert; Agentenübernahme nicht bestätigt.'
                          if s['questions'][key].get('handoff') else 'Antwort angenommen.')
                         if accepted else 'Bereits beantwortet; Anfrage hinfällig.')
            except (DeliveryError, ValueError) as exc:
                reply = str(exc) if isinstance(exc, DeliveryError) else '/answer FRAGE-ID NUMMER [Weisung]'
        if reply:
            s['outbox'].append({'id': uuid.uuid4().hex, 'text': reply, 'time': time.time()})


def flush(box, api, now=None):
    now = time.time() if now is None else now
    with box.edit() as s:
        if s['interval'] and now - s['last_digest'] >= s['interval'] * 60:
            if s['tools']:
                limit = {'kurz': 100, 'normal': 400, 'ausführlich': 1500}[s['verbosity']]
                text = 'Tool-Ereignisse des Zeitfensters:\n' + '\n'.join(e['text'][:limit] for e in s['tools'])
                s['outbox'].append({'id': uuid.uuid4().hex, 'text': text, 'time': now})
            s['tools'] = []
            s['last_digest'] = now
        pair, pending = s.get('pair'), list(s['outbox'])
    if not pair:
        return
    for event in pending:
        text = event['text']
        with box.edit() as s:
            if event.get('question') and s['questions'][event['question']]['answer'] is not None:
                text = f"Frage {event['question']}: bereits beantwortet; hinfällig."
        api.send(pair['chat'], text)
        with box.edit() as s:
            s['outbox'] = [e for e in s['outbox'] if e['id'] != event['id']]


def wait(box, key, session=None):
    """No deadline, including with closed stdin; another CLI or Telegram can reply."""
    stdin = sys.stdin.isatty()
    while True:
        with box.edit() as s:
            q = s['questions'].get(key)
            if q is None:
                raise DeliveryError('Unbekannte Frage')
            answer = q['answer']
            if answer is not None and q.get('handoff'):
                answer = claim_answer(s, key, session)
                if answer is None:
                    return {'question_id': key, 'state': q['handoff']['state']}
        if answer is not None:
            return answer
        message = box.receive(session) if session else None
        if message is not None:
            return {'message': message, 'question_id': key}
        if stdin and select.select([sys.stdin], [], [], .5)[0]:
            value = sys.stdin.readline()
            if not value:
                stdin = False
            else:
                try:
                    box.answer(key, value, 'CLI')
                except DeliveryError as exc:
                    print(str(exc), file=sys.stderr)
        else:
            time.sleep(.25)


def command(repo, args):
    box = Mailbox(repo.data)
    operation = args.dialog_operation
    if operation == 'pair':
        if not os.environ.get('AGENT_DELIVERY_TELEGRAM_TOKEN'):
            raise DeliveryError('AGENT_DELIVERY_TELEGRAM_TOKEN fehlt')
        with box.edit() as s:
            if s.get('pair'):
                raise DeliveryError('Bot bereits gekoppelt')
            s['code'] = secrets.token_urlsafe(18)
            s['code_until'] = time.time() + 600
            print('Innerhalb 10 Minuten im privaten Bot-Chat senden: /start ' + s['code'])
    elif operation == 'serve':
        token = os.environ.get('AGENT_DELIVERY_TELEGRAM_TOKEN')
        if not token:
            raise DeliveryError('AGENT_DELIVERY_TELEGRAM_TOKEN fehlt; Telegram deaktiviert')
        with open(box.root / 'receiver.lock', 'a+') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise DeliveryError('Telegram-Empfänger läuft bereits') from None
            api = Telegram(token)
            while True:
                try:
                    process_handoffs(box)
                    flush(box, api)
                except DeliveryError:
                    print('Telegram-Zustellung gestört; Empfang wird fortgesetzt.', file=sys.stderr)
                try:
                    with box.edit() as s:
                        # After a day without updates, rediscover the queue with
                        # offset=0. Telegram retains updates for only 24 hours;
                        # a week-long idle period may have reset the ID sequence.
                        s['receiver_activity'] = time.time()
                        last_update = s.get('last_update_at')
                        offset = s['offset'] if last_update is not None and time.time() - last_update < 86400 else 0
                    for update in api.call('getUpdates', offset=offset, timeout=5, allowed_updates=['message']):
                        incoming(box, update)
                except DeliveryError:
                    print('Telegram-Verbindung gestört; erneuter Versuch in 5 Sekunden.', file=sys.stderr)
                    time.sleep(5)
    elif operation == 'ask':
        q = box.ask(args.run_id, args.text, args.option, args.session)
        print(render(q), flush=True)
        print(json.dumps(wait(box, q['id'], args.session), ensure_ascii=False))
    elif operation == 'wait':
        print(json.dumps(wait(box, args.question_id, args.session), ensure_ascii=False))
    elif operation == 'answer':
        print('angenommen' if box.answer(args.question_id, args.text, 'CLI') else 'hinfällig')
    elif operation == 'event':
        box.event(args.text, args.tool)
    elif operation == 'receive':
        print(json.dumps(box.receive(args.session, args.wait), ensure_ascii=False), flush=True)
    elif operation == 'ack':
        box.acknowledge(args.session, args.message_id)
    elif operation == 'open':
        print(box.open_session(args.codex_thread, repo.root, args.profile))
    elif operation == 'close':
        box.close_session(args.session)
    elif operation == 'recover':
        box.recover(args.session)
    elif operation == 'adopt':
        box.adopt(args.session, args.message_id)
    elif operation == 'claim':
        with box.edit() as s:
            result = claim_answer(s, args.question_id, args.session)
        print(json.dumps(result, ensure_ascii=False))
    elif operation == 'ack-answer':
        with box.edit() as s:
            h = handoff_for(s, args.question_id, args.session)
            if h['state'] != 'claimed' or not secrets.compare_digest(h.get('claim', ''), args.claim):
                raise DeliveryError('Ungültiger Claim')
            h['state'] = 'acknowledged'
    elif operation == 'reconcile':
        with box.edit() as s:
            h = handoff_for(s, args.question_id, args.session)
            if h['state'] not in ('claimed', 'needs-reconciliation'):
                raise DeliveryError('Kein ungeklärter Claim')
            if args.checked:
                h['state'] = 'pending'
                h.pop('claim', None)
                h['attempts'] = 0
                h['last_attempt'] = None
            else:
                h['state'] = 'needs-reconciliation'
    elif operation == 'retry':
        with box.edit() as s:
            h = handoff_for(s, args.question_id, args.session)
            if h['state'] not in ('pending', 'requested'):
                raise DeliveryError('Übergabe nicht erneut zustellbar')
            h.update(state='pending', attempts=0, last_attempt=None, error=None, error_category=None, exit_code=None)
    elif operation == 'status':
        with box.edit() as s:
            questions = {key: dict(q) for key, q in s['questions'].items()}
            for key, q in questions.items():
                if q.get('handoff'):
                    q['handoff'] = handoff_status(s, key, q['handoff'])
            print(json.dumps({'binding': s.get('binding'), 'receiver_activity': s.get('receiver_activity'),
                  'receiver_note': 'Aktivität unbekannt oder möglicherweise ausgefallen',
                  'questions': questions}, ensure_ascii=False))
    elif operation == 'messages':
        with box.edit() as s:
            print(json.dumps(s.get('messages', []), ensure_ascii=False))
    elif operation == 'pending':
        with box.edit() as s:
            print(json.dumps([q for q in s['questions'].values() if q['answer'] is None], ensure_ascii=False))
