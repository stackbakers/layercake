# Spec Delta

## Purpose

Abgeleitete Projekte können Änderungen aus ihrer bekannten Template-Quelle übernehmen und eigene Erweiterungen behalten.

## ADDED Requirements

### Requirement: Release aus Projektquelle
Der Skill template-update muss das neueste stabile Versions-Tag der hinterlegten lokalen oder entfernten Git-Quelle berücksichtigen (MUST).

#### Scenario: Major-Wechsel
- **WHEN** die Quelle neben dem bisherigen Release ein neueres stabiles Major-Release und ein Vorabrelease enthält
- **THEN** wählt der Skill das stabile Major-Release und prüft dessen Migrationsbedarf.

### Requirement: Projektänderungen bewahren
Ein Update muss eigene Installationen, Mounts, Skills und Dotfiles erhalten und Überschneidungen zur Klärung melden (MUST).

#### Scenario: Konflikt bei der Migration
- **WHEN** eine Projektanpassung ist mit dem neuen Vertrag nicht eindeutig vereinbar
- **THEN** bleibt der geprüfte Ausgangsstand auf dem Hauptbranch erhalten. Der Updatebranch zeigt den Konflikt.

### Requirement: Lokaler Abschluss
Der Skill muss das Update vor der lokalen Integration prüfen (MUST).

#### Scenario: Erfolgreiches Update
- **WHEN** das Zielrelease ist angewandt und die Projektprüfungen bestehen
- **THEN** berichtet der Skill den integrierten Stand sowie erforderliche Build- oder Neustartschritte. Secrets, Home und laufende Sitzungen bleiben erhalten.
