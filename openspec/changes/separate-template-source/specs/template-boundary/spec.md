# Spec Delta

## Purpose

Diese Fähigkeit definiert die verlässliche und nachvollziehbare Nutzung der Projektvorlage im Lebenszyklus abgeleiteter Projekte.

## ADDED Requirements

### Requirement: Abgegrenzte Auslieferung
Das Template SHALL ausschließlich freigegebene Projektdateien enthalten; Entwicklungs-Specs, Changes, Testabhängigkeiten, lokale Zustimmungen und Laufdaten SHALL ausgeschlossen sein.

#### Scenario: Frisches Projekt
- **WHEN** ein Projekt aus der Vorlage entsteht
- **THEN** enthält es weder die Delivery-Regeln noch die OpenSpec-Inhalte der Template-Entwicklung

### Requirement: Eigenständige Nutzung
Die ausgelieferten Start- und Buildwerkzeuge SHALL ohne Zugriff auf das Entwicklungsrepository funktionieren.

#### Scenario: Getrennter Pfad
- **WHEN** die Vorlage außerhalb des Quellrepositorys liegt
- **THEN** lösen Docker-COPY, Skill-Links und Make-Aufrufe ausschließlich vorhandene Projektdateien oder dokumentierte externe Voraussetzungen auf

### Requirement: Getrennte Projektanpassungen
Die Vorlage SHALL dokumentierte Erweiterungspunkte für Projektpakete, Compose-Dienste und Make-Ziele anbieten.

#### Scenario: Projekt erweitert Umgebung
- **WHEN** ein Projekt zusätzliche Dienste und Prüfungen definiert
- **THEN** kann es diese ohne Änderung der zentral gepflegten Infrastruktur ergänzen

