# Design

## Context

Siehe proposal.md. Die Untersuchung von Makefile, devcontainer.json, Dockerfile, Delivery-Konfiguration und template-update zeigt gekoppelte Entwicklung und Auslieferung.

## Goals / Non-Goals

**Goals:** Eigenständige, prüfbare Projekte mit klarer Zuständigkeit für Dateien.

**Non-Goals:** Änderung der Sandboxpolitik, automatische Veröffentlichung oder Migration realer Nutzerprojekte während dieser Implementierung.

## Decisions

Abhängigkeit: add-copier-template-releases. Kanonischen ausgelieferten Skill unter template/.agents/skills/template-update überarbeiten und Root-Verfügbarkeit mit der in Change 1 gewählten Wiederverwendung konsistent halten. Bestehende Checks für Dirty Worktree, detached HEAD, fremde Git-Vorgänge und unveränderten Hauptbranch erhalten. Copier-Herkunft ersetzt Remote template als Autorität; Zielref vor dem Schreiben auf konkreten Commit auflösen. Ein explizites Release verwenden, sonst neuestes stabiles kompatibles Release bestimmen und berichten; kein stilles HEAD oder Downgrade. Copier update auf eigenem Branch; Metadaten und Ergebnis gemeinsam prüfen. Konfliktmarker, .rej und unmerged Index prüfen; projektspezifische Checks verwenden, keine festen Template-unittests erzwingen. Unterbrechungen im Bericht mit Branch, ursprünglichem Branch, Projektcommit, Quellcommit und Zielref dokumentieren. Bei unklarer Zuordnung anhalten. Erfolgreiche lokale Commits integrieren, ursprünglichen Branch wiederherstellen; kein Reset/Stash oder pauschales ours/theirs.

Altprojekte: separater expliziter Migrationsauftrag. Alten integrierten Templatecommit ermitteln, alten Baum und frisch gerenderte neue Basis in temporären Verzeichnissen vergleichen, Projektanpassungen pfadweise übertragen und strittige Eigentümerschaft klären. Copier-Metadaten aus tatsächlicher Generierung übernehmen, nicht per Hand eine frühere Nutzung behaupten. Neue Basis plus überprüfte Projektabweichungen auf Migrationsbranch etablieren; Probeupdate auf nachfolgenden Testrelease muss Anpassungen erhalten. Keine automatische Löschung von openspec/ oder .agent-delivery/. Ohne belegbare Herkunft nur manuelle Zuordnung mit Nutzerklärung. Legacy-Git-Merge bleibt kein automatischer Fallback, da er wieder Entwicklungsdateien importieren würde.

## Risks / Trade-offs

- Relative Pfade und Build-Kontexte können brechen → isolierte Generierung und Prüfung außerhalb des Quellbaums.
- Projektanpassungen können mit Updates kollidieren → sichtbare Konflikte und gezielte Integrationstests.
- Eine erfolgreiche Dateiprüfung ersetzt keinen Hosttest → privilegierte Laufzeitprüfung separat und nur mit Freigabe.

## Migration Plan

In der Reihenfolge separate-template-source, add-copier-template-releases, adapt-template-update-to-copier implementieren. Erst nach Abschluss aller drei Changes ein konsumierbares Release freigeben. Bestehende Projekte bleiben bis zu einem expliziten Migrationsauftrag unverändert. Fehlerhafte Releases nicht umtaggen; korrigierte Version erstellen. Unintegrierte Updatebranches zur Diagnose erhalten; integrierte Änderungen bei Bedarf durch geprüften Revert rückgängig machen.

