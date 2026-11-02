# attached-supervision Specification

## Purpose

Die aufrufende Sitzung koordiniert Agent-Delivery-Läufe und übernimmt validierte Supervisorentscheidungen ohne separaten Supervisorprozess.

## Requirements

### Requirement: Ausschließlich Attached-Supervision
Das System SHALL die aufrufende Sitzung als einzigen Supervisor verwenden und SHALL keine Detached-Supervisor-Provideraufrufe oder Hintergrund-Runner anbieten.

#### Scenario: Übergabe an die Sitzung
- **WHEN** ein Lauf eine Supervisorentscheidung benötigt
- **THEN** liefert der Runner den Zustand und die Evidenz an die aufrufende Sitzung und akzeptiert deren validierte Entscheidung zur Fortsetzung
- **AND** startet er keinen Supervisor-Harness

#### Scenario: Entfernte Schnittstellen
- **WHEN** ein Nutzer Detached-Konfiguration oder die bisherigen Optionen `--background` oder `--supervisor-resource` verwendet
- **THEN** wird die Eingabe als nicht unterstützt zurückgewiesen, bevor Prozesse gestartet werden

### Requirement: Unabhängiger Telegram-Empfänger
Das System SHALL den optionalen Telegram-Empfänger und persistente kanalübergreifende Fragen für aktive Attached-Sitzungen weiter unterstützen.

#### Scenario: Telegram während einer Nutzerfrage
- **WHEN** eine aktive Attached-Sitzung auf eine Nutzerantwort wartet und der Telegram-Empfänger läuft
- **THEN** kann eine gültige Telegram-Antwort dieselbe Anfrage wie eine CLI-Antwort auflösen
- **AND** benötigt der Empfänger keinen Detached-Supervisor
