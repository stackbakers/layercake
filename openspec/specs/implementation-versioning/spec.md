# implementation-versioning Specification

## Purpose
Abgeschlossene Implementierungen werden durch nachvollziehbare lokale SemVer-Tags eindeutig einem geprüften Commit zugeordnet.

## Requirements

### Requirement: Versionierter Implementierungsabschluss
Der Agent SHALL nach erfolgreicher Implementierung eines Features, Bugfixes oder Changes eigene Änderungen gezielt committen und genau einen annotierten lokalen Tag vMAJOR.MINOR.PATCH setzen. Fremde Änderungen SHALL erhalten bleiben. Push, Veröffentlichung und Deployment SHALL gesonderte Aufträge benötigen.

#### Scenario: Erfolgreicher Abschluss
- **WHEN** Implementierung und erforderliche Prüfungen erfolgreich abgeschlossen sind
- **THEN** werden eigene Änderungen committed und der Abschlusscommit getaggt; Commit und Tag werden berichtet

#### Scenario: Delegierter Change
- **WHEN** delegate-change mehrere Reparaturrunden benötigt
- **THEN** wird erst nach vollständigem unabhängigem Review ohne offene Befunde der unveränderte letzte Commit einmal getaggt

#### Scenario: Fremder Index oder fehlende Prüfung
- **WHEN** fremde Änderungen gestagt oder eigene Änderungen nicht sicher trennbar sind oder eine erforderliche Prüfung fehlt
- **THEN** wird der Versionsabschluss als blockiert gemeldet und kein Erfolgstag erstellt

### Requirement: SemVer-Auswahl und Wiederaufnahme
Der Agent SHALL den höchsten vorhandenen stabilen SemVer-Tag als Basis verwenden: inkompatible Änderungen erhöhen Major, kompatible Features Minor, übrige Änderungen Patch. Ohne Basis SHALL v0.1.0 verwendet werden. Bestehende Tags SHALL unverändert bleiben.

#### Scenario: Gemischter Change
- **WHEN** ein Change Features und Bugfixes ohne inkompatible Änderungen enthält
- **THEN** wird Minor erhöht und Patch auf null gesetzt

#### Scenario: Bereits getaggter Abschluss
- **WHEN** derselbe Abschlusscommit bei einer Wiederaufnahme bereits passend getaggt ist
- **THEN** wird der vorhandene Tag berichtet und kein weiterer angelegt

#### Scenario: Tag-Kollision
- **WHEN** der ausgewählte Tag bereits auf einen anderen Commit zeigt
- **THEN** wird ein Konflikt gemeldet, ohne den Tag zu überschreiben

#### Scenario: Nur Planung
- **WHEN** ausschließlich ein Proposal oder eine Analyse erstellt wird
- **THEN** entsteht daraus keine Implementierungs-Commit- oder Tag-Pflicht
