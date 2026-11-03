# Design

## Context

Siehe proposal.md. Die Untersuchung von Makefile, devcontainer.json, Dockerfile, Delivery-Konfiguration und template-update zeigt gekoppelte Entwicklung und Auslieferung.

## Goals / Non-Goals

**Goals:** Eigenständige, prüfbare Projekte mit klarer Zuständigkeit für Dateien.

**Non-Goals:** Änderung der Sandboxpolitik, automatische Veröffentlichung oder Migration realer Nutzerprojekte während dieser Implementierung.

## Decisions

Abhängigkeit: separate-template-source. copier.yml am Root verwendet _subdirectory: template; zunächst nur project_name als Pflichtparameter mit Compose-kompatibler Validierung. .copier-answers.yml wird über Copier erzeugt und versioniert; keine Geheimnisse als Antworten. Copier als explizite Entwicklungs-/Updateabhängigkeit in einer getesteten Version pinnen, Mindestversion deklarieren und Installationsweg dokumentieren. Keine automatischen Tasks mit --trust und keine automatische Git-Initialisierung. Releases verwenden unveränderliche vMAJOR.MINOR.PATCH-Tags; Quelle und konkreter Ref müssen beim Rendern feststehen. TAR wird aus einer frischen Generierung erstellt, nicht aus dem gesamten Git-Baum; Manifest enthält Quellcommit, Ref, Werkzeugversion und nicht geheime Antworten, Prüfsumme liegt daneben. Archivnutzer initialisieren für Updates eigenes Git; Metadaten bleiben enthalten. Runtime-Images mit latest werden dadurch nicht reproduzierbar: Dateibaum-Reproduzierbarkeit und Imagebau ausdrücklich unterscheiden. Releaseprüfung rendert außerhalb des Repositorys und testet zwei lokale Tags mit Copier einschließlich Konflikt und unverändertem Wiederholungsupdate. Veröffentlichung bleibt separater Auftrag. Alternative eigener Mergealgorithmus erhöht Wartung und wird verworfen. Quellen: https://copier.readthedocs.io/en/stable/configuring/ und https://copier.readthedocs.io/en/stable/updating/.

## Risks / Trade-offs

- Relative Pfade und Build-Kontexte können brechen → isolierte Generierung und Prüfung außerhalb des Quellbaums.
- Projektanpassungen können mit Updates kollidieren → sichtbare Konflikte und gezielte Integrationstests.
- Eine erfolgreiche Dateiprüfung ersetzt keinen Hosttest → privilegierte Laufzeitprüfung separat und nur mit Freigabe.

## Migration Plan

In der Reihenfolge separate-template-source, add-copier-template-releases, adapt-template-update-to-copier implementieren. Erst nach Abschluss aller drei Changes ein konsumierbares Release freigeben. Bestehende Projekte bleiben bis zu einem expliziten Migrationsauftrag unverändert. Fehlerhafte Releases nicht umtaggen; korrigierte Version erstellen. Unintegrierte Updatebranches zur Diagnose erhalten; integrierte Änderungen bei Bedarf durch geprüften Revert rückgängig machen.

