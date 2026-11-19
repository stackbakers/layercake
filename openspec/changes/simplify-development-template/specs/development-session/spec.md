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

#### Scenario: Angebundenen SSH-Agenten verwenden
- **WHEN** ein Benutzer mit angebundenem Host-SSH-Agenten eine Sitzung neu verbindet
- **THEN** liefert `ssh-add -l` die Identitäten des angebundenen Agenten.

### Requirement: Zwischenablage im Terminal
tmux muss kopierten Text per OSC 52 für kompatible Terminalclients bereitstellen (MUST).

#### Scenario: Lokal oder über SSH kopieren und einfügen
- **WHEN** ein Benutzer mit einem OSC-52-fähigen Terminal eine tmux-Sitzung verwendet
- **THEN** kopiert die Textauswahl des Panes in die lokale Zwischenablage. Die Einfügefunktion des Terminals sendet Clipboard-Text an das aktive Pane. X11 darf dabei deaktiviert sein.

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
