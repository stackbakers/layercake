# Entwicklungsprojekt-Template

Grundgerüst für eigenständige Projekte mit einer gemeinsamen Entwicklungsumgebung.
Das Projekt-Image erbt über `FROM` vom separat gebauten Basis-Image
`env/base:latest`. Es enthält damit dessen Tools, Benutzer und Dotfiles.

## Voraussetzungen

Auf dem Host werden Docker mit Compose v2 und Make benötigt. Für VS Code wird
zusätzlich die Erweiterung **Dev Containers** benötigt. Docker-Builds und die
Container-Verwaltung erfolgen auf dem Host.

Vor der ersten Nutzung im Basis-Repository `make build` ausführen. Das Basis-Image
muss im selben Docker-Daemon verfügbar sein, mit dem das Projekt gebaut wird.
Alternativ kann `BASE_IMAGE` auf ein verfügbares Registry-Image zeigen.

Der Benutzer und seine UID/GID werden aus dem Basis-Image übernommen. Auf Linux
sollten die IDs zu denen auf dem Host passen, damit der Workspace beschreibbar
ist. Abweichende IDs werden beim Bau des Basis-Images konfiguriert.

## Neues Projekt anlegen

Dieses Repository kann auf dem Git-Host als Template eingerichtet werden. Aus dem
Template ein neues Repository erstellen und auf den Host klonen. Alternativ die
Dateien ohne `.git` in ein neues Verzeichnis kopieren und dort `git init`
ausführen. So erhält das Projekt eine eigene Historie.

Im neuen Projekt:

```sh
make init
# .env bei Bedarf anpassen
make up
make shell
```

`make init` fragt einen Projekt- und Containernamen ab und speichert ihn als
`COMPOSE_PROJECT_NAME` in `.env`. Der Name des Git-Stammverzeichnisses wird als
Vorschlag angezeigt, aber nicht automatisch übernommen: Eine leere Eingabe wird
abgelehnt. Erlaubt sind Kleinbuchstaben, Ziffern, Bindestriche und Unterstriche;
der Name muss mit einem Buchstaben oder einer Ziffer beginnen.
Eine fehlende `.env` wird aus `.env.example` angelegt. Bestehende Einstellungen
bleiben bis auf den neu gewählten Namen erhalten. Auch `make build` und `make up`
fragen bei fehlendem Namen nach. Für dieses Repository lautet der Projektname
`dev-project-template`.
Die lokale `.env` wird von Git und vom Docker-Build-Kontext ausgeschlossen.

In `.env` können `BASE_IMAGE`, `USER_NAME`, `USER_HOME` und `TZ` angepasst werden.
Benutzername und Home-Verzeichnis müssen zum Basis-Image passen. Für stabile
Ableitungen einen festen Image-Tag oder Digest statt `latest` verwenden.

`COMPOSE_PROJECT_NAME` legt sowohl den Compose-Projektnamen als auch den
Containernamen fest. `make init` synchronisiert außerdem den Service-Schlüssel
in `docker-compose.yml` sowie `name`, `service` und `runServices` in
`.devcontainer/devcontainer.json`. Andere Make-Ziele gleichen diese Werte mit
`.env` ab. Jedes Projekt benötigt
einen eigenen Namen, damit Container und Home-Volumes getrennt bleiben.

## Verwendung

```sh
make build   # baut das Projekt-Image auf dem vorhandenen Basis-Image
make up      # baut das Projekt-Image und startet den benannten Container
make shell   # öffnet zsh im laufenden Container
make tmux    # öffnet oder erstellt die tmux-Sitzung docker im Container
make config  # prüft die Compose-Konfiguration
make down    # entfernt Container und Netzwerk; das Home-Volume bleibt erhalten
```

Für VS Code das neue Projekt auf dem Host öffnen und
**Dev Containers: Reopen in Container** ausführen. Der `initializeCommand` führt
`make build` auf dem Host aus. VS Code startet den beim Initialisieren benannten Service und
öffnet `/workspace` mit dem im Image festgelegten Benutzer. Die automatische
UID/GID-Anpassung ist wie im Basis-Repository deaktiviert.

## Projekt erweitern

Anwendungscode kann direkt in diesem Repository liegen. Zusätzliche Systempakete
gehören in `infra/Dockerfile`; dort ist ein auskommentiertes Beispiel vorhanden.
Für deren Installation auf `USER root` wechseln und danach mit
`USER ${USER_NAME}` zum Entwicklungsbenutzer zurückkehren.

Zusätzliche Dienste wie Datenbanken und deren Volumes gehören in
`docker-compose.yml`. In `.devcontainer/devcontainer.json` bei Bedarf `runServices`
erweitern, damit VS Code diese Dienste ebenfalls startet. Projektspezifische
Editor-Einstellungen und Erweiterungen werden dort gepflegt.

## Persistentes Home und Aktualisierungen

Der Workspace ist ein Bind-Mount des Projektverzeichnisses. Das Home liegt im
benannten Volume `<compose-projektname>_home`. Docker kopiert beim ersten Mount
eines leeren Volumes den Home-Inhalt aus dem Projekt-Image hinein, einschließlich
der geerbten Dotfiles. Login-Daten, Konfigurationen und Shell-History bleiben so
bei einer Container-Neuerstellung erhalten, soweit sie unter `$HOME` liegen.
Laufende Prozesse und tmux-Sitzungen überleben eine Neuerstellung nicht.

Ein neu gebautes Image überschreibt ein bestehendes Home-Volume nicht. Dotfiles
können im laufenden Container bewusst mit `vcsh pull` aktualisiert werden; dafür
ist SSH-Zugriff nötig. VS Code kann den SSH-Agent des Hosts weiterreichen.
`docker compose down -v` löscht auch das Home-Volume samt gespeicherter Daten.

Nach einem Basis-Image-Update das neue Image im selben Docker-Daemon bereitstellen
(lokal neu bauen oder aus der Registry ziehen), gegebenenfalls `BASE_IMAGE`
anpassen und `make up` ausführen. In VS Code anschließend
**Dev Containers: Rebuild Container** verwenden.

Änderungen am Template werden nicht automatisch in bereits erstellte Projekte
übertragen. Die gemeinsame Entwicklungsumgebung wird im Basis-Repository
gepflegt; dieses Template stellt die Ausgangskonfiguration für neue Projekte.
