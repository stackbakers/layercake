## Purpose

Diese Fähigkeit beschreibt die sichere Aufteilung der vorhandenen Quellen in unabhängig nutzbare und versionierte lokale Repositories unter `/workspace`.

## ADDED Requirements

### Requirement: Eigenständige Zielrepositories
Die Umsetzung SHALL die Repositories `devenv-template`, `devenv-tools`, `devenv-personal` und `agent-skills` unmittelbar unter `/workspace` bereitstellen. Jedes Ziel SHALL ein eigenes Git-Verzeichnis, eigenständige Prüfungen und dokumentierte Aufgaben besitzen.

#### Scenario: Lokale Übergabe
- **WHEN** die Aufteilung abgeschlossen ist
- **THEN** besitzt jedes Ziel einen eigenen Gitroot und unabhängig referenzierbare Commits
- **AND** ist keines nur ein Verzeichnis oder Worktree mit dem Git-Verzeichnis eines anderen Ziels

### Requirement: Quellen und bestehende Daten erhalten
Die Extraktion SHALL den bestehenden Checkout, `/devenv/core`, `/devenv/aitools`, fremde Änderungen und lokale Laufdaten erhalten. Vorhandene Zielinhalte oder Symlinks SHALL ohne Überschreiben zum Abbruch führen, sofern kein eindeutig eigener wiederaufnehmbarer Extraktionsstand nachgewiesen ist.

#### Scenario: Zielkollision
- **WHEN** ein geplanter Zielpfad bereits fremde Dateien enthält
- **THEN** wird die Extraktion dorthin abgebrochen und der Bestand unverändert erhalten

#### Scenario: Geänderte Quelle
- **WHEN** die Quelle fremde uncommittete Änderungen oder unversionierte Dateien enthält
- **THEN** werden diese weder verworfen noch ungeprüft in den Extraktionscommit aufgenommen

### Requirement: Nachvollziehbare Inhaltszuordnung
Jedes Ziel SHALL die Herkunft übernommener Dateien anhand Quellpfad, verfügbarer Revision und Inhaltsprüfsummen dokumentieren. Lizenzhinweise SHALL erhalten bleiben; Secrets, persönliche Anmeldungen und private Laufdaten SHALL von der Übernahme ausgeschlossen sein.

#### Scenario: Prüfung eines Extraktionsstands
- **WHEN** ein Zielrepository unabhängig geprüft wird
- **THEN** ist seine Quellenzuordnung nachvollziehbar und enthält keine benötigten Laufzeitverweise auf den alten Checkout
- **AND** enthält es keine kopierten lokalen Secret- oder Zustandsdateien

### Requirement: Getrennter Versionsabschluss
Die Implementierung SHALL ihre eigenen Änderungen pro Zielrepository nach den erforderlichen Prüfungen lokal committen und genau einen passenden annotierten Abschlusstag je Ziel setzen. Der Abschluss SHALL die Zielcommits, Tags, Integrationsrevisionen und verbleibenden Prüfgrenzen gemeinsam berichten, ohne Veröffentlichung auszulösen.

#### Scenario: Abschluss aller Ziele
- **WHEN** die erforderlichen Prüfungen aller betroffenen Ziele erfolgreich sind
- **THEN** werden die lokalen Commit-/Tag-Zuordnungen gemeinsam nachgewiesen
- **AND** erfolgt kein automatischer Push oder Registry-Upload
