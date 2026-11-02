# Proposal

## Why

Delegate-change soll ausschließlich durch die aufrufende Sitzung gesteuert werden. Projektregeln sollen über Git teilbar sein; bereits begrenzte Premium-Ausnahmen sollen ohne wiederholte Nutzerfreigabe nutzbar sein.

## What Changes

- **BREAKING**: Detached-Modus einschließlich Supervisor-Harness, Hintergrundstart-Optionen und spezifischer Konfiguration entfernen. Es gibt laut Nutzer keine bestehenden Detached-Konfigurationen; eine Detached-Migration entfällt.
- `.agent-delivery/config.json` als maßgebliche versionierbare Projektkonfiguration verwenden; Konfigurationsbefehle schreiben Projektregeln dorthin.
- Lokale Zustimmungen und maschinenspezifische Einstellungen auf eine begrenzte, ignorierte `.agent-delivery/config.local.json` aufteilen. Bestehende lokale Attached-Konfigurationen ohne Verlust oder stilles Überschreiben überführen.
- Bestehende Premium-Ausnahmen innerhalb der konfigurierten Grenzen ohne zusätzliche Nutzerfrage erlauben; Begründung, Evidenz, Ressourcenprüfung und harte Limits bleiben verbindlich.
- Dokumentation, Schemas, Beispiele und Tests anpassen. Keine neue Eskalationsleiter oder automatische Erhöhung von Budgets.

## Capabilities

### New Capabilities

- `attached-supervision`: Koordination durch die aufrufende Sitzung und Übergabe zwischen Sitzung und Runner.
- `delivery-configuration`: Teilbare Projektregeln, begrenzte lokale Einstellungen und reproduzierbare Konfigurationsauflösung.
- `bounded-premium-execution`: Eigenständige, dokumentierte Premium-Ausnahmen innerhalb bestehender Limits.

### Modified Capabilities

Keine; das Projekt hat noch keine bestehenden OpenSpec-Capabilities.

## Impact

Betroffen sind der delegate-change-Skill, Supervisorprompt, CLI, Runner, Konfigurationsauflösung, Vertrags- und Konfigurationsschemas, Ressourcenbeispiele sowie Agent-Delivery-Tests und README. Laufzeitdaten und Telegram-Mailbox bleiben lokal; der Telegram-Empfänger bleibt unabhängig vom entfernten Detached-Supervisor bestehen. Keine neuen Abhängigkeiten und keine Änderungen an privilegierten Freigaben.
