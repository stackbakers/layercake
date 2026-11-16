## Purpose

Diese Fähigkeit beschreibt die Bereitstellung nachvollziehbarer Docker-Werkzeugpakete und optionaler persönlicher Ausstattung unabhängig vom allgemeinen Templatebetrieb.

## ADDED Requirements

### Requirement: Versionierte Werkzeugausstattung
Werkzeugpakete SHALL ihre Quellen, Versionen und benötigten Laufzeiten nachvollziehbar festlegen. Die Debian-/Alpine-Standardausstattung SHALL Git, Codex, Claude und OpenSpec im Entwicklungscontainer bereitstellen und ohne persönliche Zugänge prüfbar sein.

#### Scenario: Standardimage prüfen
- **WHEN** ein Standardimage für eine unterstützte Variante gebaut wurde
- **THEN** werden die festgelegten Werkzeuge und deren Versionen durch Start-/Hilfeprüfungen ohne Modellaufruf nachgewiesen
- **AND** führt ein fehlendes oder inkompatibles Werkzeug zum fehlgeschlagenen Variantencheck

### Requirement: Eigenständig verwendbare Buildquellen
Ein erzeugtes Projekt SHALL seine ausgewählten Werkzeugrezepte anhand festgelegter Revisionen beziehungsweise Images bauen können, ohne benachbarte Quellcheckouts zu benötigen. Die Bereitstellung SHALL distributionskompatible Laufzeiten verwenden und externe Downloads dokumentieren.

#### Scenario: Projekt außerhalb der Quellen
- **WHEN** das Projekt an einem Ort ohne `/devenv/core`, `/devenv/aitools` und die ursprünglichen Checkouts gebaut wird
- **THEN** reichen die materialisierten Buildquellen und dokumentierten externen Abhängigkeiten aus

#### Scenario: Unterschiedliche Laufzeitfamilien
- **WHEN** dieselbe Werkzeugauswahl für Debian und Alpine gebaut wird
- **THEN** wird ihre Ausführbarkeit je Variante geprüft statt allein aus kopierten Binärdateien abgeleitet

### Requirement: Optionale persönliche Erweiterung
Die persönliche Ausstattung SHALL in einem separaten Repository als ergänzende Buildquelle gepflegt werden. Das öffentliche Template SHALL ohne diese Ausstattung funktionieren; persönliche Konfiguration und Werkzeuge SHALL zusammen versionierbar sein.

#### Scenario: Persönliche Quelle nicht verfügbar
- **WHEN** ein Nutzer die öffentliche Debian-Ausgestaltung ohne persönliche Erweiterung auswählt
- **THEN** benötigt der Build weder persönliche Dotfiles-Repositories noch deren Zugänge

### Requirement: Aktualisierte Imagekonfiguration bei persistentem Home
Persönliche Imagekonfiguration SHALL nach einem bewussten Rebuild/Recreate trotz vorhandenem Home nutzbar werden. Die Aktivierung SHALL fremde Home-Dateien erhalten und Konflikte melden; Laufdaten und Anmeldungen SHALL nicht Teil der ausgelieferten Dotfiles sein.

#### Scenario: Neue Dotfiles im Image
- **WHEN** eine neue persönliche Konfigurationsversion mit einem bestehenden Projekt-Home aktiviert wird
- **THEN** wird die neue verwaltete Konfiguration verwendet, ohne das Home-Volume zu löschen
- **AND** werden widersprechende fremde Konfigurationsdateien nicht automatisch überschrieben

### Requirement: Nachvollziehbarer Aktualisierungszeitpunkt
Persönliche Quellen SHALL zentral aktualisierbar sein und von Projekten beim nächsten bewussten Build/Recreate übernommen werden können. Ein gecachter Download beweglicher Quellen SHALL nicht als erfolgreicher Aktualisierungsnachweis gelten.

#### Scenario: Zentraler neuer Stand
- **WHEN** ein Projekt eine neu aufgelöste Revision der persönlichen Ausstattung baut
- **THEN** dokumentiert es diesen Stand und aktiviert ihn bei der anschließenden bewussten Neuerstellung
- **AND** bleiben andere laufende Projekte bis zu ihrem eigenen Aktualisierungsschritt unverändert
