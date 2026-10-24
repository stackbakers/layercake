# Entwicklungsprojekt-Template

Grundgerüst für eigenständige Projekte mit einer gemeinsamen Entwicklungsumgebung.
Das Projekt-Image erbt über `FROM` vom separat gebauten Basis-Image
`devenv/core:latest`. Es enthält damit dessen Tools, Benutzer und Dotfiles.

## Voraussetzungen

Auf dem Host werden Docker mit Compose v2 und Make benötigt. Für VS Code wird
zusätzlich die Erweiterung **Dev Containers** benötigt. Docker-Builds und die
Container-Verwaltung erfolgen auf dem Host.

Vor der ersten Nutzung im Basis-Repository `make build` ausführen. Das Basis-Image
muss im selben Docker-Daemon verfügbar sein, mit dem das Projekt gebaut wird.
Alternativ kann `CORE_IMAGE` auf ein verfügbares Registry-Image zeigen.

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
bleiben bis auf den neu gewählten Projektnamen erhalten. `COMPOSE_IMAGE_NAME` wird
bei fehlendem oder leerem Wert auf `<COMPOSE_PROJECT_NAME>:latest` gesetzt; ein
bereits gesetzter Image-Name bleibt erhalten. Auch `make build` und `make up`
fragen bei fehlendem Namen nach. Für dieses Repository lautet der Projektname
`devenv-template`.
Die lokale `.env` wird von Git und vom Docker-Build-Kontext ausgeschlossen.

In `.env` können `CORE_IMAGE`, `USER_NAME`, `USER_HOME`, `TZ` und
`DOCKER_SOCKET_PATH` angepasst werden.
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
gehören in `infra/Dockerfile`.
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
(lokal neu bauen oder aus der Registry ziehen), gegebenenfalls `CORE_IMAGE`
anpassen und `make up` ausführen. In VS Code anschließend
**Dev Containers: Rebuild Container** verwenden.

Änderungen am Template werden nicht automatisch in bereits erstellte Projekte
übertragen. Die gemeinsame Entwicklungsumgebung wird im Basis-Repository
gepflegt; dieses Template stellt die Ausgangskonfiguration für neue Projekte.

## Docker im Entwicklungscontainer

Das Projekt-Image benötigt ein Debian-Basis-Image mit vorhandenem, nicht als root
laufendem `USER_NAME`. Es installiert Docker CLI, Buildx und Compose aus Dockers
signiertem Debian-APT-Repository. Der Docker-Daemon läuft auf dem Host.

`DOCKER_SOCKET_PATH` bezeichnet den Host-Socket, standardmäßig
`/var/run/docker.sock`. Compose mountet ihn nach `/var/run/docker-host.sock`;
ein lokaler Proxy stellt `/var/run/docker.sock` für den Entwicklungsbenutzer
bereit. Host-GID und Host-Socket-Rechte werden dabei nicht geändert. Der Socket
muss vor dem Start existieren. Für einen Rootless-Daemon dessen Socket-Pfad
eintragen; VM-Geräte und Netzwerkrechte müssen trotzdem auf dem Host verfügbar
sein. Rootless-Docker garantiert daher keine VM-Unterstützung.

Nach `make up` oder dem Öffnen mit Dev Containers funktionieren im Container:

```sh
docker version
docker compose version
docker buildx version
```

Bind-Mount-Quellen in Docker-Aufrufen werden vom Host-Daemon aufgelöst. Ein Pfad
wie `/workspace` im Entwicklungscontainer muss nicht auf dem Host existieren.
Für VM-Speicher verwendet der Helfer deshalb benannte Docker-Volumes.

## Virtuelle Maschinen

Voraussetzung ist ein lokaler Linux-x86_64-Docker-Host mit aktivierter
Virtualisierung/KVM, `/dev/kvm` und `/dev/net/tun`. Docker Desktop und ARM64
werden durch diesen Helfer nicht unterstützt. Die Geräte gehören ausschließlich
in die VM-Container; der Entwicklungscontainer benötigt kein KVM und kein
`NET_ADMIN`.

Der Projekt-Skill lässt sich mit `$provision-vm ubuntu` verwenden. Direkte Nutzung
im Entwicklungscontainer:

```sh
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu --dry-run
# Nach Prüfung/Freigabe der Vorschau:
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu
# Zweite VM mit eigenem Namen und Port:
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntus --name server --port 8007
```

Defaults: 2 CPUs, 4G RAM, 64G virtuelle Disk und Port 8006. Optionen `--cpus`,
`--ram`, `--disk`, `--name` und `--port` ändern diese Werte. `ubuntu` startet die
Desktop-Installation, `ubuntus` die Server-Installation. Das auf einen Digest
festgelegte Image `qemux/qemu:7.50` kann über `QEMU_IMAGE` bewusst überschrieben
werden. Der erste Start lädt Image und Betriebssystemmedium herunter.

Die Konsole auf dem Host unter `http://127.0.0.1:8006/` öffnen und das
Betriebssystem interaktiv installieren. Die Konsole wird ausschließlich auf
Host-Loopback veröffentlicht. Ein gestarteter VM-Container bedeutet noch keine
fertige Gastinstallation. Bei Startfehlern Docker-Logs, Gerätezugriff und freien
Host-Port prüfen; es gibt keinen automatischen Emulations-Fallback.

Der Helfer speichert die Konfiguration in `.local/vms/<name>/compose.json` und
verwendet das Datenvolume `<projekt>-vm-<name>_storage`. Identische Aufrufe
verwenden dieselbe VM; geänderte Konfigurationen unter demselben Namen werden
abgelehnt. Während ein Start läuft, werden weitere Provisionierungsaufrufe für
dieselbe VM abgewiesen; nach Abschluss erneut versuchen.
Der Helfer gibt Compose-Befehle für Status, Logs, Stoppen und Entfernen
aus. `stop` und `down` erhalten den Speicher. `down -v` löscht ihn und erfordert
eine ausdrückliche Löschfreigabe. `make down` betrifft die Entwicklungsumgebung;
VMs laufen in separaten Compose-Projekten und werden damit nicht gestoppt.

## sudo und Agentenfreigabe

Der konfigurierte Entwicklungsbenutzer erhält passwortloses `sudo`. Agenten
müssen vor sudo, vergleichbarer Rechteerhöhung und privilegierten Docker-Aktionen
konkrete Befehle, Zweck und Auswirkungen freigeben lassen. Eine passende,
ausdrückliche Freigabe muss nicht erneut eingeholt werden. Die vollständige
Regel steht in `AGENTS.md`; der VM-Skill fordert eine konkrete Vorschau vor der
Freigabe.

OpenCode fragt zusätzlich bei direkten `sudo`-/`su`-Aufrufen nach. Diese
Befehlsmuster erfassen nicht jede indirekte Rechteerhöhung. Automatische
Bestätigungsmodi oder Agent-Overrides dürfen die Projektregel nicht umgehen.
Mensch und Agent nutzen dieselbe Unix-ID: Diese Konfiguration ist keine
technische Sicherheitsgrenze. Zugriff auf einen normalen Docker-Host-Socket
verleiht weitreichende Host-Rechte.

## Prüfungen

Die automatisierten Verhaltenstests benötigen nur Python und simulieren den
Docker-Daemon:

```sh
python3 -m unittest discover -s tests -v
sh -n infra/entrypoint.sh infra/docker-session.sh
```

Zusätzlich auf dem Zielhost `make config`, `make build` und `make up` ausführen,
Docker CLI/Plugins als Entwicklungsbenutzer prüfen und nach Freigabe
`sudo -n true` testen. Socket-Zugriff auch mit abweichender Host-GID und nach
Container-Neustart prüfen; Host-Socket-Rechte müssen erhalten bleiben. Eine
Ubuntu-VM starten, Konsole und lokale Portbindung prüfen und nach Installation
die VM mit Compose neu erstellen, um die Persistenz zu bestätigen.

## Adaptive Delegation

Der Skill `delegate-change` ersetzt den bisherigen festen Modellablauf. Das
Dockerfile installiert neben OpenCode und OpenSpec die drei Harnesses Codex CLI,
Claude Code und DeepSeek Harness aus `infra/agent-tools/package-lock.json`.
Eine separate manuelle oder globale Installation ist nicht erforderlich.
Versionsänderungen erfolgen im Toolmanifest samt Lockfile und anschließendem Image-Build.

```sh
agent-delivery help
agent-delivery doctor
agent-delivery config
agent-delivery run --change mein-change
```

Die [vollständige Hilfe](.agents/skills/delegate-change/references/help.md) beschreibt
Task-Dateien, Erstkonfiguration, Supervisorentscheidungen, Budgets und Wiederaufnahme.
Die lokale Zustimmung liegt im gemeinsamen Git-Verzeichnis; neue Klone starten
unkonfiguriert. Credentials werden erst zur Laufzeit eingerichtet und bleiben im
bestehenden Home-Volume. Es werden keine Modelle durch den Build authentifiziert.

**Aktuelle Einschränkung:** Auf dem geprüften Docker-Host sind unprivilegierte
User-Namespaces für Bubblewrap gesperrt. Der Runner blockiert dort vor dem ersten
Agentenaufruf. Ein nutzbarer isolierter End-to-End-Lauf auf diesem Host ist daher
noch nicht nachgewiesen. Die Sicherheitskontrolle wurde nicht abgeschaltet.
Siehe [Prüfstand und Harnessdetails](.agents/skills/delegate-change/references/harnesses.md).

Die zusätzlichen Tests benötigen `python3-jsonschema` (im Image enthalten):

```sh
python3 -m unittest discover -s tests -v
python3 /opt/agent-tools/smoke.py
```

Für die noch ausstehende Hostfreigabe liegen [optionale Sandboxprofile](infra/security/README.md)
mit einem Compose-Override-Generator vor. Sie werden weder durch `make up` noch durch
`make init` automatisch aktiviert. Syntax- und Konfigurationsprüfung sind erfolgt;
die Laufzeitprüfung nach administrativer Freigabe steht aus.
