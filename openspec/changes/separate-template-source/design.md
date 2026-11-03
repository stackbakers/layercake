# Design

## Context

Siehe proposal.md. Die Untersuchung von Makefile, devcontainer.json, Dockerfile, Delivery-Konfiguration und template-update zeigt gekoppelte Entwicklung und Auslieferung.

## Goals / Non-Goals

**Goals:** Eigenständige, prüfbare Projekte mit klarer Zuständigkeit für Dateien.

**Non-Goals:** Änderung der Sandboxpolitik, automatische Veröffentlichung oder Migration realer Nutzerprojekte während dieser Implementierung.

## Decisions

Root behält .devcontainer, .agent-delivery/config.json, openspec/, tests/ und requirements-dev.txt für die Entwicklung. template/ erhält generische Infrastruktur, ausgewählte Skills, neutrale AGENTS-Regeln, .env.example und eigene README. Kein bestehendes openspec/ kopieren: Projekte initialisieren OpenSpec selbst. Delivery wird im Projekt eingerichtet; keine vorgewählten Entwicklungsbudgets oder Zustimmungen ausliefern. Gemeinsame Laufzeitquellen haben eine kanonische Quelle unter template/; Root-Adapter referenzieren sie explizit, statt zwei manuell gepflegte Kopien zu erzeugen. Build-Kontexte und relative COPY-Pfade werden passend umgestellt. Root-bootstrap bleibt Entwicklung; Projekt-postCreate installiert keine Template-Testabhängigkeiten. Compose-Erweiterungen und Make-Includes erhalten dokumentierte, projektbesessene Dateien. DISPLAY/VTE_VERSION und Sandbox-Filter bleiben funktional unverändert; Unterschiede zwischen interaktiver Shell und Worker werden dokumentiert. Alternative export-ignore allein verhindert keine Merge-Verunreinigung und wird verworfen.

## Risks / Trade-offs

- Relative Pfade und Build-Kontexte können brechen → isolierte Generierung und Prüfung außerhalb des Quellbaums.
- Projektanpassungen können mit Updates kollidieren → sichtbare Konflikte und gezielte Integrationstests.
- Eine erfolgreiche Dateiprüfung ersetzt keinen Hosttest → privilegierte Laufzeitprüfung separat und nur mit Freigabe.

## Migration Plan

In der Reihenfolge separate-template-source, add-copier-template-releases, adapt-template-update-to-copier implementieren. Erst nach Abschluss aller drei Changes ein konsumierbares Release freigeben. Bestehende Projekte bleiben bis zu einem expliziten Migrationsauftrag unverändert. Fehlerhafte Releases nicht umtaggen; korrigierte Version erstellen. Unintegrierte Updatebranches zur Diagnose erhalten; integrierte Änderungen bei Bedarf durch geprüften Revert rückgängig machen.

