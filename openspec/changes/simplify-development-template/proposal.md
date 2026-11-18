# Proposal

## Why

Ein frisches Debian-Projekt installiert heute fest vorgegebene Agenten, benötigt aber zusätzliche Einrichtung für Host-SSH und die Zwischenablage. Die über mehrere Formate verteilten Einstellungen erschweren es, diese Umgebung zu verstehen, anzupassen und später zu aktualisieren.

## What Changes

- **BREAKING** Compose und Dockerfile ersetzen Komponentenimport, Tool-Auswahlliste und projektspezifische JSON-Konfiguration als Schnittstelle erzeugter Projekte.
- Debian und Alpine liefern eine direkt nutzbare tmux-Umgebung mit SSH, X11 und optionalem VS-Code-Einstieg.
- Projekte wählen Agenten, Pakete und zusätzliche Dockerfiles selbst. OpenSpec erzeugt die zugehörigen Workflows.
- Das Template liefert die Skills für VM-Provisionierung und Template-Updates. Commit und Delegation einschließlich Telegram bleiben separat nutzbar.
- Der Update-Skill berücksichtigt auch neue stabile Major-Releases.

## Capabilities

### New Capabilities

- `development-session` umfasst Terminal, Desktop- und Host-Anbindungen.
- `project-tooling` umfasst erweiterbare Images, Agenten und Skills.
- `template-updates` umfasst Release-Auswahl und Erhalt eigener Anpassungen.

### Modified Capabilities

## Impact

Betroffen sind der Generator, das ausgegebene Projekt, Release-Prüfungen und die Übernahme des VM-Skills mit seiner Historie. Der Umbau erfolgt in /devenv/template. Ein neuer Maintainer folgt nach Abnahme als eigener Schritt.
