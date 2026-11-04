# template-boundary Specification

## Purpose

Diese Fähigkeit definiert die verlässliche und nachvollziehbare Nutzung der Projektvorlage im Lebenszyklus abgeleiteter Projekte.

## Requirements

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

### Requirement: Gemeinsame konfigurierbare interaktive Umgebung
Die Vorlage SHALL für `shell` und `tmux` dieselben projektseitig konfigurierbaren Umgebungsregeln verwenden. Projekte SHALL Hostwerte weitergeben, feste Werte setzen und einzelne Weitergaben deaktivieren können, ohne den Werkzeugcode zu ändern. Fehlende und leere Hostwerte SHALL getrennt konfigurierbar sein.

#### Scenario: Bisherige Standards
- **WHEN** shell oder tmux ohne Projektanpassungen aufgerufen wird
- **THEN** werden TERM, VTE_VERSION und DISPLAY mit ihrem Hostwert oder bei fehlendem Wert leer übergeben
- **AND** wird TZ nur bei nicht leerem Hostwert übergeben und COLORTERM auf truecolor gesetzt

#### Scenario: Projektregel
- **WHEN** ein Projekt eine zusätzliche Hostvariable, einen festen Wert oder eine deaktivierte Weitergabe konfiguriert
- **THEN** verwenden beide Aufrufe dieselben Regeln, auch über den Make-Einstieg
- **AND** erfolgt keine Shell-Auswertung der Variablenwerte

#### Scenario: Fehlender oder leerer Hostwert
- **WHEN** ein Hostwert fehlt oder explizit leer ist
- **THEN** entscheidet die dafür konfigurierte Regel zwischen leerem Exec-Override und keinem Exec-Override
- **AND** bleibt ohne Exec-Override der Containerwert maßgeblich

#### Scenario: Ungültige Regel
- **WHEN** ein Variablenname ungültig oder eine Regel widersprüchlich ist
- **THEN** stoppt der Aufruf vor der Docker-Ausführung mit einer verständlichen Fehlermeldung

#### Scenario: Bestehende tmux-Sitzung
- **WHEN** tmux an eine bestehende Sitzung angehängt wird
- **THEN** gilt die konfigurierte Umgebung für den Exec-Aufruf, ohne eine nachträgliche Änderung bereits laufender Sitzungsprozesse zu versprechen

