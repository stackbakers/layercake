## Purpose

Diese Fähigkeit definiert den eigenständig über das Terminal nutzbaren Entwicklungscontainer und dessen gemeinsame Verträge für verschiedene Linux-Basisimages.

## ADDED Requirements

### Requirement: Editorunabhängige Laufzeitkonfiguration
Das Projekt SHALL seine Laufzeitkonfiguration versioniert über Compose und Terminal-Einstiege bereitstellen. Build, Start, Befehlsausführung, Stop und Neuerstellung SHALL ohne VS Code und ohne Auswertung einer Devcontainer-Datei möglich sein.

#### Scenario: Terminalbetrieb
- **WHEN** ein Nutzer ein erzeugtes Projekt ohne VS Code verwendet
- **THEN** kann er die dokumentierten Build-, Start-, Exec- und Stop-Abläufe ausführen
- **AND** ist eine optionale Editorintegration nur ein zusätzlicher Zugang zur selben Umgebung

### Requirement: Getestete Varianten und eigene Images
Das Template SHALL Debian als Standard, Alpine als zweite konkrete Ausgestaltung und eine Custom-Auswahl anbieten. Gemeinsame Steuerungsfunktionen SHALL keine bestimmte Paketverwaltung, Shell oder installierte Programmiersprache im Custom-Container voraussetzen.

#### Scenario: Debian und Alpine
- **WHEN** eine der beiden Ausgestaltungen aus einer geprüften Version erzeugt wird
- **THEN** kann sie ohne persönliches Core-Image, private Dotfiles, SSH-Agent, X11 oder spezielle Host-AppArmor-Einrichtung gebaut und gestartet werden

#### Scenario: Eigenes Image
- **WHEN** der Anwender ein eigenes Image mit Benutzer, Arbeitsverzeichnis und Startkommando konfiguriert
- **THEN** verwendet der Container diese Angaben ohne automatische distributionsspezifische Paketinstallation
- **AND** führt eine angeforderte, aber fehlende Shell oder tmux zu einer verständlichen Fehlermeldung

### Requirement: Gemeinsamer Projektworkspace
Entwicklerwerkzeuge und Coding-Agenten SHALL denselben eingebundenen Projektworkspace und die konfigurierte Projekttoolchain verwenden. Aufrufe SHALL Arbeitsverzeichnis, Argumentgrenzen, Exitstatus und Standardstreams erhalten.

#### Scenario: Agent prüft seine Änderungen
- **WHEN** ein Agent im Container Projektdateien ändert und den Projekt-Testbefehl startet
- **THEN** verwendet er denselben Dateistand und dieselben Projektabhängigkeiten wie der Entwickler

#### Scenario: Unterverzeichnis und Pipeline
- **WHEN** ein Befehl mit Leerzeichen in Argumenten und explizitem Projektunterverzeichnis ohne TTY ausgeführt wird
- **THEN** bleiben Argumente und Arbeitsverzeichnis korrekt und sein Exitstatus erreicht den Aufrufer

#### Scenario: Externe Git-Metadaten
- **WHEN** ein Worktree auf außerhalb des eingebundenen Workspaces liegende Metadaten verweist
- **THEN** werden diese durch ausdrückliche Konfiguration erreichbar gemacht oder als fehlende Voraussetzung gemeldet

### Requirement: Projektweise persistenter Benutzerzustand
Standardausgestaltungen SHALL einen Nicht-root-Benutzer und getrennten persistenten Projektzustand bereitstellen. Projektweise Agentenanmeldungen SHALL bei Neuerstellung erhalten bleiben; Host-Home und Host-Anmeldungen SHALL nicht automatisch übernommen werden.

#### Scenario: Neuerstellung
- **WHEN** der Entwicklungscontainer bewusst mit einem neuen Image erstellt wird
- **THEN** bleiben Workspace, vorgesehenes Home und vorhandene Anmeldedaten erhalten
- **AND** entstehen Workspace-Dateien mit den für den Host konfigurierten Benutzerrechten

### Requirement: Bewusster Austausch laufender Umgebungen
Der dokumentierte Startablauf SHALL geänderte Buildinputs berücksichtigen und einen nötigen Container-Austausch anzeigen. Laufende Umgebungen SHALL ohne ausdrücklich beauftragten Austausch nicht still beendet werden; Stop/Down SHALL keine Volumes löschen.

#### Scenario: Laufende Sitzung bei neuem Image
- **WHEN** ein neues Image für einen bereits laufenden Projektcontainer vorliegt
- **THEN** wird der erforderliche Stop-/Recreate-Schritt gemeldet und die Sitzung nicht automatisch ersetzt

### Requirement: Expliziter Sandbox-Kompatibilitätsmodus
Der bisherige spezielle Engine-/Sandbox-Betrieb SHALL als ausdrücklich gewählter Modus mit seinen Hostvoraussetzungen und Laufzeitprüfungen erhalten bleiben. Der allgemeine Betrieb SHALL ihn nicht voraussetzen und der gewählte Modus SHALL keinen stillen ungeschützten Fallback verwenden.

#### Scenario: Sicherheitsprüfung schlägt fehl
- **WHEN** ein ausdrücklich gewählter Sandbox-Modus seine Laufzeitprüfung nicht besteht
- **THEN** wird die Umgebung nicht als nutzbar freigegeben und kein Standardmodus als Ersatz gestartet
