# Proposal

## Why

Das Template installiert Codex ohne gemeinsame Bedienungs- und Berechtigungsdefaults. Gewünscht sind Vim-Bedienung, YOLO als überschreibbarer Standard und eine Bedienung, bei der tmux/xclip Auswahl und Kopieren übernimmt.

## What Changes

- Codex erhält systemweite, persönlich überschreibbare Defaults für Vim und vollen Zugriff ohne Freigabeabfragen.
- Inline-Darstellung mit Terminal-Scrollback; automatisches Kopieren bei Auswahl und der globale Codex-Kopier-Shortcut werden deaktiviert.
- Defaults gelten nach Image-Aktualisierung auch mit bestehenden persistenten Homes, ohne deren Konfiguration zu verändern.
- Konfigurationsprüfung, Override-Nachweis und dokumentierte interaktive Clipboard-Abnahme ergänzen die Verifikation.

## Capabilities

### New Capabilities

- `codex-runtime-defaults`: Ausgelieferte Codex-Defaults, persönliche Overrides und Zusammenspiel mit terminalseitigem Kopieren.

### Modified Capabilities

Keine. Die vorhandene Template-Abgrenzung und gemeinsame Shell-/tmux-Umgebung werden eingehalten.

## Impact

Betroffen sind die Codex-Konfiguration im Template, der Image-Build, dessen Smoke-Prüfung, gezielte Tests und die Template-README. Keine neuen Abhängigkeiten, API-Änderungen oder Home-Migrationen. YOLO erweitert die standardmäßigen Codex-Ausführungsrechte; äußere Containergrenzen und Projektregeln bleiben bestehen. Änderungen an tmux-Dotfiles, Releases und Updates abgeleiteter Projekte gehören nicht zum Change.
