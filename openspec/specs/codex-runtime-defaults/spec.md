# codex-runtime-defaults Specification

## Purpose

Diese Fähigkeit definiert die ausgelieferten Codex-Standards und deren überschreibbare Integration in die persistente Entwicklungsumgebung.

## Requirements

### Requirement: Vim als Bedienungsstandard
Codex SHALL ohne persönliche Overrides mit aktiviertem Vim-Modus im Normalmodus starten.

#### Scenario: Interaktiver Start
- **WHEN** Codex mit unveränderten Template-Defaults startet
- **THEN** ist der Composer im Vim-Normalmodus
- **AND** wechseln `i` und `Esc` zwischen Insert- und Normalmodus

### Requirement: YOLO als Berechtigungsstandard
Codex SHALL ohne höherrangige Overrides oder verwaltete Einschränkungen vollen Zugriff ohne Codex-Sandbox und ohne technische Befehlsfreigabeabfragen verwenden. Die Defaults SHALL keine äußeren Sicherheitsgrenzen oder Projektregeln aufheben.

#### Scenario: Standardberechtigungen
- **WHEN** Codex die Template-Defaults ohne entgegenstehende Konfiguration lädt
- **THEN** sind voller Zugriff und die Approval-Policy never wirksam

### Requirement: Überschreibbare Defaults für persistente Homes
Die Defaults SHALL für neue und bestehende Homes gelten, sobald das aktualisierte Image verwendet wird. Persönliche Konfiguration SHALL Vorrang haben und unverändert erhalten bleiben.

#### Scenario: Bestehendes Home ohne Overrides
- **WHEN** ein Container mit aktualisiertem Image und vorhandenem Home neu erstellt wird
- **THEN** gelten die neuen Defaults bei einem neuen Codex-Start
- **AND** werden keine Home-Dateien migriert

#### Scenario: Persönliche Overrides
- **WHEN** der Nutzer eigene Bedienungs- oder Berechtigungswerte konfiguriert
- **THEN** haben diese Vorrang vor den entsprechenden Template-Defaults
- **AND** bleiben andere persönliche Einstellungen erhalten

### Requirement: Terminalseitige Auswahl und Clipboard-Bedienung
Codex SHALL standardmäßig inline mit Terminal-Scrollback laufen, Auswahlen nicht automatisch kopieren und seinen globalen Kopier-Shortcut deaktivieren. Das Template SHALL die bestehenden tmux-/xclip-Bindungen und Codex-Paste-Erkennung erhalten.

#### Scenario: Kopieren über tmux
- **WHEN** der Nutzer im funktionierenden tmux-/xclip-Setup Text aus dem Codex-Verlauf im tmux-Copy-Modus kopiert
- **THEN** erfolgt die Übernahme nach PRIMARY beziehungsweise CLIPBOARD über die bestehenden Bindungen
- **AND** überschreibt Codex die Auswahl nicht durch automatisches Kopieren

#### Scenario: Einfügen über tmux
- **WHEN** der Nutzer Text aus PRIMARY oder CLIPBOARD über seine tmux-Bindungen in den Composer einfügt
- **THEN** erscheint der Text vollständig als Eingabe
- **AND** wird mehrzeiliger Text nicht unbeabsichtigt abgesendet
