# Tasks

## 1. Projektstruktur und Basis-Images

- [x] 1.1 Generator auf projektbesessenes Compose und Dockerfile sowie gemeinsame Template-Dateien umstellen. Für Debian und Alpine in getrennten leeren Verzeichnissen erzeugen und Compose validieren.
- [x] 1.2 Basiswerkzeuge einschließlich Git, sudo, tmux, SSH, xclip und OpenSpec installieren. Beide Varianten mit projektbezogenem Benutzer starten und Werkzeuge als dieser Benutzer prüfen.
- [x] 1.3 Komponentenmanager, fest installierte Agenten und überholte Standard-Konfiguration aus der Ausgabe entfernen. Generierung ohne benachbarte Repos testen und die beiden zentralen Dateien im Quickstart erläutern.

## 2. Sitzung und Hostintegration

- [x] 2.1 Kleines Makefile und Host-Vorbereitung für Benutzer, Socket-Pfade und lokale Secrets einführen. Headless-Start, ignorierte lokale Dateien und verständliche Fehler bei explizit angeforderter fehlender Anbindung prüfen.
- [x] 2.2 Persistentes Home, tmux-Standardziel, direkten Shell-Einstieg und Initialisierung fehlender Vorgaben implementieren. Mit alternativer Shell erneut verbinden und nach Recreate den Erhalt einer geänderten Datei prüfen.
- [x] 2.3 SSH-Socket, X11-Socket, Xauthority, tmux-Umgebungsaktualisierung und PRIMARY-/CLIPBOARD-Bindings anbinden. Mit Test-Agent und isoliertem X-Server beide Richtungen prüfen. Desktop- und Headless-Betrieb dokumentieren.
- [x] 2.4 VS-Code-Adapter auf denselben Service richten. Service, Workspace, UID und Home gegen den Terminal-Einstieg prüfen.

## 3. Erweiterungen und Skills

- [x] 3.1 Build- und Rebuild-Ziele mit getrenntem Cacheverhalten bereitstellen. An einer aktualisierbaren Paketquelle zeigen, dass Rebuild die neue Version bezieht und ein normaler Start offline möglich bleibt.
- [x] 3.2 Beispiele für Agenten, Projektlaufzeiten, OS-Pakete, User-Tools und ein zusätzliches Dockerfile mit Dotfile-Hook liefern. Ein unabhängiges Beispiel und die persönliche vcsh-Erweiterung in einem Wegwerfprojekt prüfen.
- [x] 3.3 OpenSpec-Einrichtung und Aktualisierung für konfigurierte Agent-IDs dokumentieren und testen. Leere Auswahl sowie alle fünf vereinbarten Workflows für die ausgewählten unterstützten Agenten prüfen.
- [x] 3.4 provision-vm samt Herkunftshistorie und Voraussetzungen übernehmen. Abstammung mit Git prüfen und VM-Dry-Run im generierten Container ausführen. Getrennten Bezug von commit und delegate-change einschließlich Telegram dokumentieren.

## 4. Updates abgeleiteter Projekte

- [x] 4.1 template-update auf neuestes stabiles Release aus der Projektquelle erweitern. Release-Auswahl mit Prerelease, neuer Major-Version und bereits aktuellem Projekt testen.
- [x] 4.2 Übergang vom bisherigen Layout in einem abgeleiteten Fixture umsetzen. Eigene Pakete, Mounts, Skills, Dotfiles und lokale Secrets prüfen. Bei Konflikten den Ausgangsbranch erhalten und die betroffene Datei ausweisen.
- [x] 4.3 Erfolgreiches Update zwischen zwei neuen Releases mit dem dokumentierten Skill-Ablauf prüfen. Quellrelease, geprüften Projektcommit und nötige Neustartschritte berichten.

## 5. Integrations- und Operatorabnahme

- [x] 5.1 Frische Debian- und Alpine-Projekte mit Compose 5.0.0 und der regulären Testversion bis zum Terminalstart prüfen. Varianten, Agent-Versionen und Ergebnisse festhalten.
- [ ] 5.2 Auf dem Linux-Desktop SSH-Agent, Copy/Paste beider X-Selektionen in beide Richtungen, tmux-Reattach und VS Code am selben Workspace praktisch abnehmen.
- [x] 5.3 Die vier dokumentierten Agent-Beispiele bis zur interaktiven Oberfläche oder Anmeldung starten. Abnahme mit frischem Home durchführen und Resultate je unterstützter Plattform festhalten.
- [ ] 5.4 Abnahmeprotokoll und finalen Diff prüfen. Nach bestandenen Prüfungen den lokalen Versionsabschluss für das Template verifizieren.

## Workflow follow-up

- Nach Freigabe einen neuen Maintenance-Container aus dem geprüften Release erzeugen.
