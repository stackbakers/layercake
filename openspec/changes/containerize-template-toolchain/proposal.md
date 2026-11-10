# Proposal

## Why

Die Projektgenerierung benötigt bisher einen langen Python-Aufruf und eine lokal installierte Toolchain. Ein einheitlicher Make-Einstieg mit temporärem Container vereinfacht die Nutzung und klärt, welche Befehle auf dem Host laufen.

## What Changes

- `make generate NAME=… REF=… OUT=…` erzeugt Projekte über das vorhandene Releasewerkzeug; `SOURCE` ist optional überschreibbar.
- Ein dediziertes Toolchain-Image `devenv-template` führt Generierung, Tests und Releasebundle-Erzeugung über `docker run --rm` aus.
- **BREAKING**: Root-`make bootstrap` bereitet künftig das Toolchain-Image vor statt einer lokalen `.venv`; Root-Testtargets verwenden den Container. Ausgelieferte Projekt-Makefiles behalten ihre Bedeutung.
- Hostvoraussetzungen, Parameter, Pfade, Dateibesitz und Containerlebenszyklus werden in README und Entwicklungsanleitung beschrieben.
- Updates bleiben ausdrücklich beim vorhandenen Skill im Zielrepository; Entwicklungscontainerbetrieb und privilegierte Hosteinrichtung sind nicht Teil dieser Änderung.

## Capabilities

### New Capabilities

Keine.

### Modified Capabilities

- `template-generation`: vereinfachte Make-Schnittstelle und temporäre Container-Toolchain für Erzeugung, Prüfung und Releasebundles.

## Impact

Betroffen sind Root-Makefile, neue Build-/Startdateien unter `tools/`, vorhandenes `tools/template-release.py` als Generator, passende Tests, Root-README und `docs/development.md`. Copier bleibt auf 9.19.1 festgelegt. Die Toolchain-Dateien bleiben außerhalb von `template/`; Zielprojekte erhalten keine neue Docker-Abhängigkeit für ihren Update-Skill.
