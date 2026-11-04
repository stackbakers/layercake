# template-updates Specification

## Purpose

Diese Fähigkeit definiert die verlässliche und nachvollziehbare Nutzung der Projektvorlage im Lebenszyklus abgeleiteter Projekte.

## Requirements

### Requirement: Kontrollierter Updatebeginn
Der Skill SHALL Herkunft, gespeicherten Ausgangsstand, Zielrelease, sauberen Git-Zustand und Werkzeugkompatibilität prüfen; bei fehlender Basis SHALL er ohne Änderung stoppen.

#### Scenario: Fehlende Metadaten
- **WHEN** ein Altprojekt keine gültige Updatebasis hat
- **THEN** wird eine gesonderte Migration angeboten und kein Merge oder Überschreiben gestartet

### Requirement: Projektanpassungen erhalten
Der Skill SHALL Änderungen auf einem separaten Updatebranch zusammenführen und Projektanpassungen erhalten oder Konflikte offenlegen.

#### Scenario: Konflikt
- **WHEN** Projekt und Vorlage dieselbe Stelle ändern
- **THEN** bleibt der Konflikt zur Klärung erhalten; Hauptbranch und lokale Zustimmungen bleiben unverändert

### Requirement: Prüfung und Wiederaufnahme
Der Skill SHALL eine Integration erst nach Konfliktprüfung und erfolgreichen relevanten Checks erlauben und Unterbrechungen mit Ausgangscommit und Zielrelease dokumentieren.

#### Scenario: Wiederaufnahme
- **WHEN** ein unterbrochenes Update fortgesetzt wird
- **THEN** wird sein Zustand validiert und weder ein zweiter Updatevorgang noch ein erneutes unkontrolliertes Rendern gestartet

### Requirement: Explizite Altprojektmigration
Eine Migration SHALL eine geprüfte Zuordnung zur neuen Templatebasis verlangen und fachliche Inhalte bewahren.

#### Scenario: Unklare Herkunft
- **WHEN** die bisherige Basis nicht belegbar ist
- **THEN** stoppt die Migration ohne erfundene Metadaten oder Löschung von Projektinhalten

### Requirement: Begrenzte Autorisierung
Ein Updateauftrag SHALL nur lokale Updateintegration einschließlich nötiger Commits umfassen; Push, Veröffentlichung und Containerneustart SHALL separate Aufträge erfordern.

#### Scenario: Erfolgreiches Update
- **WHEN** Prüfungen und lokale Integration abgeschlossen sind
- **THEN** berichtet der Skill den Stand und nötige Hostschritte ohne Push oder Neustart

