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

#### Scenario: X11-Anwendung über SSH mit Hostnetz starten
- **WHEN** ein Benutzer aus einer SSH-Sitzung mit Loopback-Display und passendem Cookie `make tmux`, `make shell` oder das VS-Code-Terminal für einen Dienst mit Linux-Hostnetz verwendet
- **THEN** erhält der Einstieg den ursprünglichen DISPLAY-Wert und das Cookie für den direkten Zugriff auf den SSH-Listener. Das Cookie liegt in einer privaten Datei pro Display auf einem flüchtigen Dateisystem im Container. Nach dem ersten VS-Code-Start mit SSH-X11 verwenden weitere SSH-Displays denselben Cookie-Mount und behalten die Cookies der bestehenden Displays bei.

#### Scenario: VS-Code-Container mit SSH-X11 neu erstellen
- **WHEN** VS Code einen Dienst mit Linux-Hostnetz aus einer SSH-Umgebung mit Loopback-Display und passendem Cookie neu erstellt
- **THEN** übernimmt der Start-Hook die private, flüchtige Cookie-Kopie für dieses Display vom Host. Das Profil „Development“ startet die konfigurierte Shell mit den Argumenten von VS Code.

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
