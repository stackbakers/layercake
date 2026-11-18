# Spec Delta

## Purpose

Projekte können Werkzeuge und persönliche Erweiterungen mit den üblichen Docker-Werkzeugen selbst zusammenstellen.

## ADDED Requirements

### Requirement: Eigenständige Grundumgebung
Ein neu erzeugtes Projekt muss mit Debian oder Alpine allein aus seinem Checkout starten können (MUST).

#### Scenario: Erster Start
- **WHEN** das Projekt ohne benachbarte Quellrepos und mit leerem Home gebaut wird
- **THEN** stehen Grundwerkzeuge und OpenSpec bereit. Es wurde kein AI-Agent vorausgewählt.

### Requirement: Freie Erweiterungen
Compose und Dockerfile müssen beliebige kompatible Agenten, Projektlaufzeiten, OS- und Benutzerpakete sowie zusätzliche Dockerfiles unterstützen (MUST).

#### Scenario: Persönliches Dockerfile
- **WHEN** das Projekt eine externe Dotfile-Stufe mit eigenen Abhängigkeiten einbindet
- **THEN** stehen deren Tools und Initialisierung dem Projektbenutzer zur Verfügung. Das Projekt wählt das Dotfile-Verfahren selbst.

### Requirement: Aktuelle Agenten
Ein ausdrücklich aktualisierender Rebuild muss für unversioniert ausgewählte Agenten das aktuelle stabile Release beziehen (MUST).

#### Scenario: Neue Veröffentlichung
- **WHEN** nach einem erfolgreichen Build eine neue stabile Agent-Version erscheint
- **THEN** installiert `make rebuild` diese Version trotz vorhandener Build-Schicht. Ein gewöhnlicher Start löst kein Template-Update der Tools aus.

### Requirement: OpenSpec-Integration
OpenSpec muss die Workflows für die im Projekt konfigurierten unterstützten Agenten erzeugen und aktualisieren (MUST).

#### Scenario: Agenten einrichten
- **WHEN** der Benutzer die Einrichtung für ausgewählte Agent-IDs ausführt
- **THEN** sind Explore, Propose, Apply, Verify und Archive über deren vorgesehene Adapter verfügbar. Bei leerer Auswahl entstehen keine Adapter.

### Requirement: Skill-Zuordnung
Das Template muss provision-vm mit seinen Voraussetzungen und template-update ausliefern (MUST).

#### Scenario: VM-Vorschau
- **WHEN** ein Benutzer provision-vm im erzeugten Projekt mit --dry-run aufruft
- **THEN** erhält er die VM-Konfiguration ohne VM-Start. Commit, Delegate-Change und dessen Telegram-Konfiguration bezieht er bei Bedarf separat.
