# Proposal

## Why

Eine gültige Telegram-Antwort wird derzeit dauerhaft gespeichert, setzt aber nach Ende des Agententurns die zugehörige Unterhaltung nicht automatisch fort. Der beobachtete Lauf erforderte deshalb eine zweite Nachricht in der CLI, obwohl die Freigabe bereits vorlag.

## What Changes

- Offene Fragen halten die aufrufende Sitzung im vorgesehenen Warteablauf; Werkzeug-Zeitlimits gelten nicht als Antwort oder Turnabschluss.
- Optional die Dialogsitzung ausdrücklich an die bestehende Codex-Thread-UUID binden und nach gespeicherter Antwort über die vorhandene Codex-Queue gezielt fortsetzen.
- Gespeicherte Antwort, angeforderte Fortsetzung und bestätigte Übernahme getrennt anzeigen; Wiederholungen und Neustarts dürfen keine zweite Verarbeitung derselben Antwort auslösen.
- Den vorhandenen Telegram-Empfänger unabhängig vom Agententurn betreiben; Ausfälle und fehlende Wiederaufnahmefähigkeit sichtbar melden.
- Fragen ohne Codex-Bindung und andere Harnesses behalten den manuellen Attached-Ablauf. Keine neue Supervisorinstanz und kein automatischer Start eines Delivery-Runners.

## Capabilities

### New Capabilities

Keine.

### Modified Capabilities

- `attached-supervision`: Zuverlässige Antwortübernahme und gezielte Wiederaktivierung derselben Attached-Unterhaltung nach Turn-Ende.

## Impact

Betroffen sind `delivery/dialog.py`, die Dialogargumente in `delivery/cli.py`, Supervisorprompt, Skill-Anleitung, Telegram-Dokumentation und Dialogtests. Die bestehende private Mailbox bleibt die Datenquelle. Die optionale Codex-Anbindung benötigt `codex queue --thread … --message … --resume` und einen laufenden lokalen Daemon. Keine neue Datenbank, kein eigener App-Server und keine Änderung an Workerbudgets oder Freigabeprüfungen. Die Trennung von Template und Entwicklungsumgebung bleibt ein eigener Change.
