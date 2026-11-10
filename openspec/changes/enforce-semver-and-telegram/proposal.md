# Proposal

## Why
Abgeschlossene Implementierungen besitzen bisher keinen verpflichtenden Versionsabschluss. Telegram ist im Delegationsskill optional, und eine neue Bindung trennt offene Nachrichten vom nächsten Supervisor.

## What Changes
- Eigene geprüfte Änderungen automatisch committen und pro abgeschlossenem Change lokal nach SemVer taggen.
- Bei jedem delegate-change-Aufruf Telegram prüfen, verwenden oder bestehende Autorisierung übernehmen.
- Bei fehlender Bridge ausdrücklich informieren und lokal weiterarbeiten.
- Nachrichten und Claims bei einer expliziten Übernahme erhalten.

## Capabilities
### New Capabilities
- `implementation-versioning`: Lokale SemVer-Tags als Implementierungsabschluss.
### Modified Capabilities
- `attached-supervision`: Telegram-Startprüfung und verlustfreie Übernahme bestehender Bindungen.

## Impact
Root- und Template-Projektregeln, kanonischer delegate-change-Skill, Telegram-Helfer und Referenz, README und Telegram-Tests. Keine neuen Abhängigkeiten, kein automatischer Push oder Deployment. Dieser Change erstellt zunächst ausschließlich Planungsartefakte.
