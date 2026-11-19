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
Der Container muss einen verfügbaren SSH-Agenten und ein verfügbares X11-Display automatisch anbinden (MUST).

#### Scenario: Angebundenen SSH-Agenten verwenden
- **WHEN** ein Benutzer mit gültigem `SSH_AUTH_SOCK` eine Sitzung öffnet
- **THEN** liefert `ssh-add -l` die Identitäten des angebundenen Agenten.

#### Scenario: X11-Anwendung starten
- **WHEN** ein Benutzer eine Sitzung mit lokalem X11-Display, Socket und lesbarem Xauthority-Cookie öffnet
- **THEN** können Anwendungen im Container das Host-Display verwenden.

#### Scenario: X11-Anwendung über SSH starten
- **WHEN** ein Benutzer `make up` aus einer SSH-Sitzung mit einem verfügbaren OpenSSH-X11-Proxy und passendem Xauthority-Cookie aufruft
- **THEN** können Anwendungen im Container über einen privaten Unix-Socket das weitergeleitete Display verwenden.

#### Scenario: X11-Weiterleitung bei neuer SSH-Verbindung wiederherstellen
- **WHEN** ein Benutzer mit einem neuen OpenSSH-X11-Proxy für denselben Screen erneut `make tmux` aufruft
- **THEN** wechselt das Relay zum neuen Proxy und beendet die abgelöste Weiterleitung. Mount und Display bleiben gleich, sodass die X11-Weiterleitung allein keine Neuerstellung des Containers auslöst.

### Requirement: Zwischenablage im Terminal
tmux muss kopierten Text per OSC 52 für kompatible Terminalclients bereitstellen (MUST).

#### Scenario: Lokal oder über SSH kopieren und einfügen
- **WHEN** ein Benutzer mit einem OSC-52-fähigen Terminal eine tmux-Sitzung verwendet
- **THEN** kopiert die Textauswahl des Panes in die lokale Zwischenablage. Die Einfügefunktion des Terminals sendet Clipboard-Text an das aktive Pane. Das funktioniert auch ohne verfügbares X11-Display.

### Requirement: Headless-Betrieb
Die Umgebung muss ohne lokalen X11-Socket und ohne SSH-Agenten startbar sein (MUST).

#### Scenario: Host ohne Display
- **WHEN** das Projekt auf einem Host ohne verfügbares X11-Display startet
- **THEN** sind Terminal und tmux nutzbar.

### Requirement: Persistentes Home
Terminal und VS Code müssen denselben Service, Benutzer, Workspace und dasselbe projektbezogene Home verwenden (MUST).

#### Scenario: Container ersetzen
- **WHEN** der Benutzer seine tmux-Konfiguration bearbeitet und den Container neu erzeugt
- **THEN** findet er die bearbeitete Datei und seine vorhandenen Projekt-Logins auch beim Einstieg über VS Code wieder.
