# template-generation Specification

## Purpose

Diese Fähigkeit definiert die verlässliche und nachvollziehbare Nutzung der Projektvorlage im Lebenszyklus abgeleiteter Projekte.

## Requirements

### Requirement: Versionierte Erzeugung
Die Generierung SHALL aus einer ausdrücklich gewählten Releaseversion ein Projekt mit nachvollziehbarer Herkunft und Antworten erzeugen, ohne die Entwicklungshistorie zu übernehmen.

#### Scenario: Neue Instanz
- **WHEN** ein gültiger Projektname und Release angegeben sind
- **THEN** entsteht nur der Vorlageninhalt mit Update-Metadaten und ohne .git-Verzeichnis der Quelle

### Requirement: Validierung vor Ausgabe
Die Generierung SHALL ungültige Projektnamen und nicht unterstützte Generatorversionen vor Projektänderungen ablehnen.

#### Scenario: Ungültiger Name
- **WHEN** ein Name Pfadtrenner enthält
- **THEN** wird die Eingabe mit einer verständlichen Meldung abgewiesen

### Requirement: Geprüftes Releaseartefakt
Ein Release SHALL ein Archiv ohne Git-Verzeichnis und lokale Daten sowie Herkunft und Prüfsumme bereitstellen; gleiche Quelle, Antworten und Werkzeugversion SHALL denselben Dateibaum ergeben.

#### Scenario: Archivprüfung
- **WHEN** ein Releasearchiv entpackt wird
- **THEN** entspricht sein Inhalt einer frischen Generierung derselben Version und Antworten

### Requirement: Updatefähige Basis
Ein erzeugtes Projekt SHALL nach eigener Git-Initialisierung auf eine neuere Vorlage aktualisierbar sein.

#### Scenario: Zwei Releases
- **WHEN** ein Projekt der Version A eine lokale Anpassung besitzt und auf B aktualisiert wird
- **THEN** bleibt die Anpassung erhalten oder wird als Konflikt sichtbar

