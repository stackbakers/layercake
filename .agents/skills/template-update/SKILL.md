---
name: template-update
description: Aktualisiere abgeleitete Projekte anhand ihrer Copier-Metadaten und geprüfter Template-Releases. Nutze $template-update für Updates, Wiederaufnahme oder ausdrücklich beauftragte Altprojektmigration, nicht für reine Image- oder Paketupdates.
---

# Template aktualisieren

Dies ist der reguläre Root-Einstieg. Lies und befolge den
[kanonischen ausgelieferten Skill](../../../template/.agents/skills/template-update/SKILL.md).
Relative Referenzen dort beziehen sich auf dessen Verzeichnis. Das lesende
Prüfwerkzeug ist auch über [den Root-Adapter](scripts/check-update.py) erreichbar;
`--project` bezeichnet immer das ausdrücklich zu aktualisierende Projekt.
Der Entwicklungsroot besitzt keine Copier-Basis und wird nicht aus sich selbst
aktualisiert. Kein Git-Merge-Fallback; eine Altprojektmigration braucht einen
eigenen Auftrag. [Root-Überblick](../../../README.md#template-updates).
