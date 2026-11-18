# Spec Delta

## Purpose

Entwickler können dieselbe persistente Arbeitsumgebung vom Terminal oder vom Editor aus verwenden.

## ADDED Requirements

### Requirement: Terminaleinstieg
Beide Basisvarianten müssen eine konfigurierbare Shell, Git, sudo und tmux bereitstellen (MUST).

#### Scenario: Erneut verbinden
- **WHEN** ein Benutzer nach dem Trennen erneut `make` oder `make tmux` aufruft
- **THEN** öffnet sich die vorhandene Sitzung. `make shell` startet die gewählte Shell direkt.

### Requirement: Host-Anbindung
Die Sitzung muss den Host-SSH-Agenten und bei aktivierter Desktop-Anbindung X11 verwenden können (MUST).

#### Scenario: Arbeiten in tmux
- **WHEN** ein Benutzer auf einem Linux-Desktop eine Sitzung neu verbindet
- **THEN** liefert `ssh-add -l` die Identitäten des angebundenen Agenten. PRIMARY und CLIPBOARD lassen sich jeweils vom Host nach tmux und von tmux zum Host übertragen.

### Requirement: Headless-Betrieb
Die Umgebung muss ohne aktivierte X11-Anbindung verwendbar sein (MUST).

#### Scenario: Host ohne Display
- **WHEN** das Projekt auf einem Host ohne X11 mit deaktivierter Desktop-Anbindung startet
- **THEN** sind Terminal und tmux nutzbar.

### Requirement: Persistentes Home
Terminal und VS Code müssen denselben Service, Benutzer, Workspace und dasselbe projektbezogene Home verwenden (MUST).

#### Scenario: Container ersetzen
- **WHEN** der Benutzer seine tmux-Konfiguration bearbeitet und den Container neu erzeugt
- **THEN** findet er die bearbeitete Datei und seine vorhandenen Projekt-Logins auch beim Einstieg über VS Code wieder.
