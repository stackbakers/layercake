#!/usr/bin/env python3
"""Private durable Telegram transport for one existing Codex supervisor. Stdlib only."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import urllib.request
import uuid


class BridgeError(Exception):
    pass


def token():
    value = os.environ.get('AGENT_DELIVERY_TELEGRAM_TOKEN', '')
    if not value:
        raise BridgeError('AGENT_DELIVERY_TELEGRAM_TOKEN fehlt; keine Telegram-Zustellung möglich')
    return value


def bot_key(value):
    return hashlib.sha256(value.encode()).hexdigest()


def private_directory(path):
    path = Path(path)
    if path.is_symlink():
        raise BridgeError('Privater Zustand darf kein Symlink sein')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.stat().st_uid != os.getuid():
        raise BridgeError('Privater Zustand gehört einem anderen Benutzer')
    path.chmod(0o700)
    return path


@contextmanager
def receiver_lock(key):
    # Shared across projects of this OS user: getUpdates permits one receiver per bot.
    base = private_directory(Path.home() / '.cache/delegate-telegram')
    path = base / (key + '.lock')
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise BridgeError('Für diesen Bot läuft bereits ein Empfänger; nicht ungefragt beenden') from None
        yield
    finally:
        os.close(fd)


class Store:
    def __init__(self, project, directory):
        self.project = str(Path(project).resolve())
        directory = private_directory(directory)
        path = directory / 'transport.sqlite3'
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        os.fchmod(fd, 0o600)
        os.close(fd)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript('''
            PRAGMA synchronous=FULL;
            CREATE TABLE IF NOT EXISTS metadata (project TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS bindings (
                id TEXT PRIMARY KEY, thread TEXT NOT NULL, bot TEXT NOT NULL,
                chat INTEGER NOT NULL, user INTEGER NOT NULL, created INTEGER NOT NULL,
                active INTEGER NOT NULL, codex_home TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cursors (bot TEXT PRIMARY KEY, offset INTEGER NOT NULL, polled INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS inbox (
                id TEXT PRIMARY KEY, binding TEXT NOT NULL, bot TEXT NOT NULL,
                update_id INTEGER NOT NULL, text TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending', error TEXT, claim TEXT,
                UNIQUE(bot, update_id));
            CREATE TABLE IF NOT EXISTS outbox (
                id TEXT PRIMARY KEY, binding TEXT NOT NULL, text TEXT NOT NULL,
                state TEXT NOT NULL DEFAULT 'pending', error TEXT);
        ''')
        with self.db:
            row = self.db.execute('SELECT project FROM metadata').fetchone()
            if row is None:
                self.db.execute('INSERT INTO metadata VALUES (?)', (self.project,))
            elif row['project'] != self.project:
                raise BridgeError('Dieser Transportzustand ist an ein anderes Projekt gebunden')

    def close(self):
        self.db.close()

    def active(self, thread=None):
        row = self.db.execute('SELECT * FROM bindings WHERE active=1').fetchone()
        if row is None:
            raise BridgeError('Keine lokale Bindung; zuerst bind ausführen')
        if thread is not None and row['thread'] != thread:
            raise BridgeError('Supervisor stimmt nicht mit der aktiven Bindung überein')
        return dict(row)

    def bind(self, thread, chat, user, key):
        binding = uuid.uuid4().hex
        with self.db:
            self.db.execute('UPDATE bindings SET active=0')
            self.db.execute('INSERT INTO bindings VALUES (?, ?, ?, ?, ?, ?, 1, ?)',
                            (binding, thread, key, chat, user, int(time.time()),
                             str(Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')).resolve())))
        return binding

    def adopt(self, thread, key):
        # Same locks and acquisition order as bind/serve; never compete with a receiver.
        with receiver_lock(bot_key('project:' + self.project)), receiver_lock(key), self.db:
            self.db.execute('BEGIN IMMEDIATE')
            binding = self.active()
            if binding['bot'] != key:
                raise BridgeError('Bot stimmt nicht mit der aktiven Bindung überein')
            profile = str(Path(os.environ.get('CODEX_HOME', Path.home() / '.codex')).resolve())
            if binding['codex_home'] != profile:
                raise BridgeError('Codex-Profil stimmt nicht mit der aktiven Bindung überein')
            self.db.execute('UPDATE bindings SET thread=? WHERE id=? AND active=1',
                            (thread, binding['id']))
        return dict(binding, thread=thread)

    @contextmanager
    def current(self, binding):
        # Serialize validation and mutation with adoption, including cached callers.
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            active = self.active(binding['thread'])
            if active['id'] != binding['id']:
                raise BridgeError('Bindung geändert; alte Sitzung nicht weiterverwenden')
            yield

    def send(self, binding, text):
        if not 1 <= len(text) <= 4096:
            raise BridgeError('Status muss 1 bis 4096 Zeichen enthalten')
        identifier = uuid.uuid4().hex
        with self.current(binding):
            self.db.execute('INSERT INTO outbox (id,binding,text) VALUES (?,?,?)',
                            (identifier, binding['id'], text))
        return identifier

    def offset(self, key):
        row = self.db.execute('SELECT offset,polled FROM cursors WHERE bot=?', (key,)).fetchone()
        # Telegram may randomize update IDs after a week without updates.
        # Keep the existing column name: polled now means last received update,
        # not last successful poll, so existing private databases remain usable.
        return row['offset'] if row and time.time() - row['polled'] < 6 * 86400 else 0

    def receive(self, binding, updates):
        # Inbox entries and cursor advance commit together before acknowledging Telegram.
        with self.current(binding):
            offset = self.offset(binding['bot'])
            received = False
            for update in updates:
                update_id = update.get('update_id')
                if type(update_id) is not int:
                    continue
                received = True
                offset = max(offset, update_id + 1)
                message = update.get('message', {})
                if not isinstance(message, dict):
                    continue
                chat, sender = message.get('chat', {}), message.get('from', {})
                if not isinstance(chat, dict) or not isinstance(sender, dict):
                    continue
                if (chat.get('type') != 'private' or chat.get('id') != binding['chat']
                        or sender.get('id') != binding['user']
                        or type(message.get('date')) is not int
                        or message['date'] < binding['created']
                        or not isinstance(message.get('text'), str)):
                    continue
                self.db.execute('INSERT OR IGNORE INTO inbox (id,binding,bot,update_id,text) VALUES (?,?,?,?,?)',
                                (uuid.uuid4().hex, binding['id'], binding['bot'], update_id, message['text']))
            if received:
                self.db.execute('INSERT INTO cursors VALUES (?,?,?) ON CONFLICT(bot) DO UPDATE SET offset=excluded.offset,polled=excluded.polled',
                                (binding['bot'], offset, int(time.time())))

    def status(self, binding):
        with self.current(binding):
            return self._status(binding)

    def _status(self, binding):
        return {'binding': binding['id'], 'thread': binding['thread'], 'project': self.project,
                'inbox': [dict(row) for row in self.db.execute(
                    'SELECT id,state,error FROM inbox WHERE binding=? ORDER BY rowid', (binding['id'],))],
                'outbox': [dict(row) for row in self.db.execute(
                    'SELECT id,state,error FROM outbox WHERE binding=? ORDER BY rowid', (binding['id'],))],
                'older_open': self.db.execute(
                    "SELECT count(*) FROM inbox WHERE binding!=? AND state!='handled'", (binding['id'],)).fetchone()[0]}

    def claim(self, binding, identifier):
        claim = uuid.uuid4().hex
        with self.current(binding):
            row = self.db.execute('SELECT * FROM inbox WHERE id=? AND binding=?',
                                  (identifier, binding['id'])).fetchone()
            if row is None or row['state'] not in ('pending', 'notifying', 'notified'):
                raise BridgeError('Nachricht fehlt, ist bereits beansprucht oder bearbeitet')
            result = self.db.execute("UPDATE inbox SET state='claimed',claim=?,error=NULL WHERE id=? AND state IN ('pending','notifying','notified')", (claim, identifier))
            if result.rowcount != 1:
                raise BridgeError('Nachricht wurde bereits übernommen')
        return {'id': identifier, 'claim': claim, 'text': row['text']}

    def ack(self, binding, identifier, claim):
        with self.current(binding):
            result = self.db.execute("UPDATE inbox SET state='handled',error=NULL WHERE id=? AND binding=? AND state='claimed' AND claim=?",
                                     (identifier, binding['id'], claim))
            if result.rowcount != 1:
                raise BridgeError('Keine passende offene Übernahme; nicht erneut ausführen')
            self.db.execute('INSERT INTO outbox (id,binding,text) VALUES (?,?,?)',
                            (uuid.uuid4().hex, binding['id'], 'Supervisor hat Nachricht ' + identifier + ' bearbeitet.'))

    def retry(self, binding, identifier, kind):
        # Explicit reconciliation only; the caller must inspect actual side effects first.
        table = 'inbox' if kind == 'inbox' else 'outbox'
        with self.current(binding):
            row = self.db.execute(f'SELECT state FROM {table} WHERE id=? AND binding=?', (identifier, binding['id'])).fetchone()
            if row is None or row['state'] in ('handled', 'sent'):
                raise BridgeError('Kein offener Eintrag zur erneuten Übergabe')
            self.db.execute(f"UPDATE {table} SET state='pending',error=NULL WHERE id=?", (identifier,))


def telegram(value, method, payload):
    request = urllib.request.Request('https://api.telegram.org/bot' + value + '/' + method,
                                     data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            document = json.load(response)
        if not document.get('ok'):
            raise BridgeError('Telegram hat die Anfrage abgewiesen')
        result = document['result']
        if method == 'getUpdates' and not isinstance(result, list):
            raise BridgeError('Telegram lieferte ungültige Updates')
        return result
    except BridgeError:
        raise
    except Exception:
        # urllib exception strings may contain the URL, hence the bot token.
        raise BridgeError('Telegram-Transportfehler; Einträge bleiben gespeichert') from None


def notify(store, binding):
    with store.current(binding):
        rows = store.db.execute("SELECT id FROM inbox WHERE binding=? AND state='pending' ORDER BY rowid", (binding['id'],)).fetchall()
    for row in rows:
        identifier = row['id']
        with store.current(binding):
            result = store.db.execute("UPDATE inbox SET state='notifying',error='Queueübernahme unklar; vor Wiederholung abgleichen' WHERE id=? AND state='pending'", (identifier,))
        if result.rowcount != 1:
            continue
        # Only identifiers enter the platform queue; user text never becomes shell syntax.
        message = ('Telegram-Inbox ' + identifier + '; Projekt ' + store.project
                   + '; Bindung ' + binding['id'] + '. Im gebundenen Supervisor mit delegate-telegram claim lesen und nach Bearbeitung ack bestätigen.')
        try:
            result = subprocess.run(['codex', 'queue', '--thread', binding['thread'], '--message', message,
                                     '--resume', '-C', store.project], cwd=store.project,
                                    capture_output=True, text=True, check=False,
                                    env=dict(os.environ, CODEX_HOME=binding['codex_home']))
            state = 'notified' if result.returncode == 0 else 'pending'
            error = ('Queue angenommen; Reaktivierung unbestätigt (CLI-Hinweis), Inbox prüfen'
                     if result.returncode == 0 and result.stderr.strip() else
                     None if result.returncode == 0 else 'Queue fehlgeschlagen; Nachricht bleibt offen')
        except OSError:
            state, error = 'pending', 'Codex-Queue nicht erreichbar; Nachricht bleibt offen'
        with store.db:
            # A concurrently active supervisor may already have claimed/acked it.
            store.db.execute('UPDATE inbox SET state=?,error=? WHERE id=? AND state=\'notifying\'', (state, error, identifier))


def flush(store, binding, value, api=telegram):
    with store.current(binding):
        rows = store.db.execute("SELECT id,text FROM outbox WHERE binding=? AND state='pending' ORDER BY rowid", (binding['id'],)).fetchall()
    for row in rows:
        with store.current(binding):
            result = store.db.execute("UPDATE outbox SET state='sending',error='Versand unklar; vor Wiederholung abgleichen' WHERE id=? AND state='pending'", (row['id'],))
        if result.rowcount != 1:
            continue
        try:
            api(value, 'sendMessage', {'chat_id': binding['chat'], 'text': row['text']})
        except BridgeError:
            with store.db:
                store.db.execute("UPDATE outbox SET state='pending',error='Telegram-Versand fehlgeschlagen; mögliche Doppelzustellung bei Wiederholung' WHERE id=?", (row['id'],))
            raise
        with store.db:
            store.db.execute("UPDATE outbox SET state='sent',error=NULL WHERE id=?", (row['id'],))


def emit(document):
    print(json.dumps(document, ensure_ascii=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path.cwd(), help='Expliziter Projektroot')
    parser.add_argument('--state', type=Path, help='Privates Zustandsverzeichnis; Standard PROJECT/.local/delegate-telegram')
    commands = parser.add_subparsers(dest='command', required=True)
    bind = commands.add_parser('bind', help='Explizite neue lokale Projekt-/Sitzungsbindung; alte Einträge bleiben getrennt')
    bind.add_argument('--thread', required=True, type=lambda value: str(uuid.UUID(value)))
    bind.add_argument('--chat', required=True, type=int)
    bind.add_argument('--user', required=True, type=int)
    adopt = commands.add_parser('adopt', help='Autorisierte Projektbindung verlustfrei für einen Supervisor übernehmen')
    adopt.add_argument('--thread', required=True, type=lambda value: str(uuid.UUID(value)))
    for name in ('status', 'inbox', 'serve', 'send', 'claim', 'ack', 'retry'):
        command = commands.add_parser(name)
        command.add_argument('--thread', required=True, type=lambda value: str(uuid.UUID(value)))
        if name == 'serve':
            command.add_argument('--once', action='store_true')
        if name == 'send':
            command.add_argument('--text', required=True, help='Status; keine Geheimnisse übermitteln')
        if name in ('claim', 'ack', 'retry'):
            command.add_argument('id')
        if name == 'ack':
            command.add_argument('--claim', required=True)
        if name == 'retry':
            command.add_argument('--kind', choices=('inbox', 'outbox'), default='inbox')
            command.add_argument('--checked', action='store_true', required=True, help='Tatsächliche Übernahme/Aktionen zuvor abgeglichen')
    args = parser.parse_args(argv)
    project = args.project.resolve()
    store = None
    try:
        if not project.is_dir():
            raise BridgeError('Projektverzeichnis fehlt')
        if args.command == 'bind' and (args.chat <= 0 or args.user <= 0):
            raise BridgeError('Nur explizit autorisierte private Chat- und Benutzer-IDs > 0')
        # Validate bot credentials before touching an existing binding.
        if args.command in ('bind', 'adopt'):
            value = token()
            identity = telegram(value, 'getMe', {})
            if not isinstance(identity, dict) or identity.get('is_bot') is not True:
                raise BridgeError('Botidentität nicht bestätigt')
        store = Store(project, args.state or project / '.local/delegate-telegram')
        if args.command == 'bind':
            with receiver_lock(bot_key('project:' + store.project)), receiver_lock(bot_key(value)):
                emit({'binding': store.bind(args.thread, args.chat, args.user, bot_key(value)), 'state': 'bound'})
            return 0
        if args.command == 'adopt':
            binding = store.adopt(args.thread, bot_key(value))
            emit({'binding': binding['id'], 'thread': binding['thread'], 'state': 'adopted'})
            return 0
        binding = store.active(args.thread)
        if args.command in ('status', 'inbox'):
            emit(store.status(binding))
        elif args.command == 'claim':
            emit(store.claim(binding, args.id))
        elif args.command == 'ack':
            store.ack(binding, args.id, args.claim)
            emit({'state': 'handled', 'id': args.id})
        elif args.command == 'retry':
            store.retry(binding, args.id, args.kind)
            emit({'state': 'pending', 'id': args.id})
        elif args.command == 'send':
            identifier = store.send(binding, args.text)
            emit({'state': 'pending', 'id': identifier})
        elif args.command == 'serve':
            value = token()
            if bot_key(value) != binding['bot']:
                raise BridgeError('Token gehört nicht zur gebundenen Botidentität; explizit neu binden')
            with receiver_lock(bot_key('project:' + store.project)), receiver_lock(binding['bot']):
                while True:
                    # A stale receiver must release its locks, not retry forever.
                    # Keep binding validation outside the transport retry handler.
                    if store.active(args.thread)['id'] != binding['id']:
                        raise BridgeError('Bindung geändert; Empfänger neu starten')
                    try:
                        updates = telegram(value, 'getUpdates', {'offset': store.offset(binding['bot']),
                                            'timeout': 0 if args.once else 25, 'allowed_updates': ['message']})
                        store.receive(binding, updates)
                        notify(store, binding)
                        flush(store, binding, value)
                        emit(store.status(binding))
                        sys.stdout.flush()
                    except BridgeError as error:
                        print(str(error), file=sys.stderr)
                        if args.once:
                            return 1
                        # Poll interval limits a transport retry, never the assignment lifetime.
                        time.sleep(2)
                    if args.once:
                        break
        return 0
    except (BridgeError, sqlite3.Error, OSError) as error:
        # Only our deliberate diagnostics may be displayed verbatim.
        print(str(error) if isinstance(error, BridgeError) else 'Lokaler Transportzustand nicht verfügbar; keine Daten gelöscht', file=sys.stderr)
        return 1
    finally:
        if store is not None:
            store.close()


if __name__ == '__main__':
    raise SystemExit(main())
