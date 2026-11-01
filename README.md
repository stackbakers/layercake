# Entwicklungsprojekt-Template

Grundgerüst für eigenständige Projekte mit gemeinsamer Entwicklungsumgebung. Das
Projekt-Image erbt Tools, Benutzer und Dotfiles über `FROM` vom separat gebauten
Basis-Image `devenv/core:latest`.

## Quickstart

1. [Voraussetzungen erfüllen](#voraussetzungen): Docker-Host und Sandboxprofil
   einrichten und das Basis-Image bereitstellen.
2. [Neues Projekt anlegen](#neues-projekt-anlegen): Template mit Git-Historie klonen
   und das eigene Repository als `origin` eintragen.
3. Im neuen Projekt initialisieren und starten:

   ```sh
   make init       # Projektnamen eingeben
   # .env bei Bedarf anpassen
   make host-check
   make up
   make shell
   ```

   Details zu Namen und Einstellungen: [Neues Projekt anlegen](#neues-projekt-anlegen).
4. Optional in VS Code **Dev Containers: Reopen in Container** ausführen. Für
   Neustarts und Image-Änderungen siehe [Verwendung](#verwendung); Home-Daten und
   Updates beschreibt [Persistentes Home und Aktualisierungen](#persistentes-home-und-aktualisierungen).
5. Spätere [Template-Updates](#template-updates) per Fetch und Merge übernehmen.

Weitere Themen: [Projekt erweitern](#projekt-erweitern), [Docker im Container](#docker-im-entwicklungscontainer),
[VMs](#virtuelle-maschinen), [Agentenfreigabe](#sudo-und-agentenfreigabe),
[Prüfungen](#prüfungen) und [Adaptive Delegation](#adaptive-delegation).

## Voraussetzungen

Auf dem Host: Python 3, Docker mit Compose v2.24.0 oder neuer und Make; für VS Code
zusätzlich **Dev Containers**. Docker-Builds und Container-Verwaltung erfolgen
auf dem Host. Der Sandbox-Start benötigt einen lokalen Linux-x86_64-Docker-Daemon
mit AppArmor ABI 4; Rootless Docker ist für diesen Startweg nicht freigegeben.

Einmal pro Docker-Host das [Sandboxprofil prüfen und einrichten](infra/security/README.md#quickstart).
Die Installation erfolgt ausdrücklich auf dem Host; `make init` und Image-Build
ändern dessen Sicherheitskonfiguration nicht. Das unveränderte Profil kann für
weitere Projekte auf demselben Host wiederverwendet werden.

Vor der ersten Nutzung im Basis-Repository `make build` ausführen. Das Basis-Image
muss im selben Docker-Daemon verfügbar sein, mit dem das Projekt gebaut wird;
alternativ `CORE_IMAGE` auf ein verfügbares Registry-Image setzen. Benutzer und
UID/GID stammen aus dem Basis-Image. Unter Linux sollten die IDs zum Host passen,
damit der Workspace beschreibbar ist; Abweichungen werden beim Bau des
Basis-Images konfiguriert.

## Neues Projekt anlegen

Auf dem Git-Host ein leeres Projekt-Repository anlegen. Das Template mit seiner
Historie klonen, damit spätere Updates eine gemeinsame Git-Basis haben;
`<Projekt-URL>` durch die URL des neuen Repositorys ersetzen:

```sh
git clone --origin template git@gitlab.com:jochen.keil/devenv-template.git mein-projekt
cd mein-projekt
git remote add origin "<Projekt-URL>"
```

`origin` verweist auf das eigene Projekt, `template` auf die gemeinsame Vorlage.
Dateikopien mit `git init` oder Template-Funktionen ohne übernommene Historie
eignen sich nicht für diesen Update-Pfad. Startbefehle: [Quickstart](#quickstart).

`make init` fragt einen Projekt- und Containernamen ab und speichert ihn als
`COMPOSE_PROJECT_NAME` in `.env`. Der Name des Git-Stammverzeichnisses dient nur
als Vorschlag; eine leere Eingabe wird abgelehnt. Erlaubt sind Kleinbuchstaben,
Ziffern, Bindestriche und Unterstriche; das erste Zeichen muss ein Buchstabe oder
eine Ziffer sein. Auch `make build`, `make rebuild` und `make up` fragen bei
fehlendem Namen nach.
Für dieses Repository lautet er `devenv-template`. Jedes Projekt benötigt einen
eigenen Namen für getrennte Container und Home-Volumes.

Eine fehlende `.env` wird aus `.env.example` angelegt; bestehende Einstellungen
bleiben bis auf den neu gewählten Projektnamen erhalten. Ist `COMPOSE_IMAGE_NAME`
fehlend oder leer, wird es auf `<COMPOSE_PROJECT_NAME>:latest` gesetzt; ein
bestehender Wert bleibt erhalten. `.env` ist von Git und dem Docker-Build-Kontext
ausgeschlossen. Dort können auch `CORE_IMAGE`, `USER_NAME`, `USER_HOME`, `TZ` und
`DOCKER_SOCKET_PATH` angepasst werden. Benutzername und Home müssen zum Basis-Image
passen; für stabile Ableitungen einen festen Image-Tag oder Digest statt `latest`
verwenden.

`COMPOSE_PROJECT_NAME` bestimmt Compose-Projekt- und Containernamen. Bei der
Standardvorlage synchronisiert `make init` außerdem den Service-Schlüssel in
`docker-compose.yml` und die Namensverweise in `.devcontainer/devcontainer.json`.
Bei eigenen Compose-Dateien bleiben Service-Namen erhalten; andere Make-Ziele
prüfen die Konfiguration, ohne Services umzubenennen.

## Verwendung

```sh
make init       # Projektnamen und Projektkonfiguration initialisieren
make ensure-env # fehlende .env-Einstellungen ergänzen
make host-check # Docker-Plattform auf Eignung für den Startweg prüfen
make build      # Projekt-Image bauen; vorhandenen Build-Cache nutzen
make rebuild    # Projekt-Image ohne Build-Cache neu bauen
make up         # Projekt-Image bauen und benannten Container starten
make stop       # Container samt IDE-/tmux-Sitzungen stoppen
make recreate   # nach make stop neu bauen und erstellen; Volumes bleiben
make shell      # zsh im laufenden Container öffnen
make tmux       # tmux-Sitzung docker öffnen oder erstellen
make config     # Compose-Konfiguration prüfen
make down       # Container und Netzwerk entfernen; Home-Volume bleibt
```

`make` ohne Target und `make all` entsprechen `make build`. Alle Targets außer
`init` und `host-check` führen zunächst `ensure-env` aus. Build und Rebuild verwenden
den in `.devcontainer/devcontainer.json` konfigurierten Service und dessen
Compose-Dateien.

`make rebuild` führt für diesen Service `docker compose build --no-cache` aus.
Es erstellt oder startet keinen Container und lädt das Basis-Image nicht automatisch
neu. Um aktuelle `@latest`-Toolpakete zu installieren und zu verwenden, auf dem Host
nacheinander `make stop`, `make rebuild` und `make recreate` ausführen. Der Build
in `recreate` kann dabei das gerade gebaute Image aus dem Cache wiederverwenden.

`make up` verwendet Compose als Projektbeschreibung. Ein gestoppter
Compose-Container liefert die vom Daemon aufgelösten Mounts, Netzwerke und
Standardmaskierungen. Der Engine-Start ersetzt diese Vorlage vor dem ersten Start
durch den gleichnamigen Entwicklungscontainer mit geprüftem AppArmor-/Seccomp-Profil
und gezielter procfs-Ausnahme; andere Pfadmaskierungen bleiben erhalten. Es gibt
weder einen zusätzlichen `-sandbox`-Container noch einen ungeschützten Fallback.
Compose-Labels bleiben erhalten, sodass `make shell`, `make down` und VS Code
denselben Service finden.

Für VS Code das Projekt auf dem Host öffnen und **Dev Containers: Reopen in Container**
ausführen. `initializeCommand` startet `make up` auf dem Host; VS Code verbindet sich
mit dem laufenden Service und übernimmt Erweiterungen und Einstellungen aus
`.devcontainer/devcontainer.json`. `postStartCommand` prüft das aktive Profil und
beide Bubblewrap-Policies. Die automatische UID/GID-Anpassung bleibt deaktiviert.

Nach Image- oder Konfigurationsänderungen im Host-Terminal `make stop` und
`make recreate` ausführen, danach **Reopen in Container**. **Rebuild Container**
nicht verwenden: VS Code kann den vorbereiteten Container entfernen und mit
Docker-Defaults erstellen. Die Laufzeitprüfung meldet dies; zur Wiederherstellung
ebenfalls `make stop; make recreate` ausführen. Direktes `docker compose up` ist
kein unterstützter Sandbox-Startweg.

## Projekt erweitern

Anwendungscode kann direkt in diesem Repository liegen. Zusätzliche Systempakete
in `infra/Dockerfile` installieren: dazu auf `USER root` wechseln und anschließend
mit `USER ${USER_NAME}` zum Entwicklungsbenutzer zurückkehren.

Zusätzliche Dienste und Volumes gehören in `docker-compose.yml`. Bei Bedarf
`runServices` in `.devcontainer/devcontainer.json` erweitern, damit VS Code die
Dienste startet; dort auch projektspezifische Editor-Einstellungen und Erweiterungen
pflegen.

## Persistentes Home und Aktualisierungen

Der Workspace ist ein Bind-Mount des Projektverzeichnisses; das Home liegt im
Volume `<compose-projektname>_home`. Beim ersten Mount eines leeren Volumes kopiert
Docker den Home-Inhalt des Projekt-Images einschließlich geerbter Dotfiles hinein.
Login-Daten, Konfigurationen und Shell-History unter `$HOME` bleiben bei einer
Container-Neuerstellung erhalten, laufende Prozesse und tmux-Sitzungen nicht.

Ein neues Image überschreibt ein bestehendes Home-Volume nicht. Dotfiles lassen sich
im laufenden Container bewusst mit `vcsh pull` aktualisieren; dafür ist SSH-Zugriff
nötig. VS Code kann den SSH-Agent des Hosts weiterreichen. `docker compose down -v`
löscht auch das Home-Volume samt Daten.

Nach einem Basis-Image-Update das Image im selben Docker-Daemon lokal neu bauen oder
aus der Registry ziehen, gegebenenfalls `CORE_IMAGE` anpassen und auf dem Host
`make stop; make recreate` ausführen. In VS Code anschließend **Dev Containers:
Reopen in Container** verwenden.

## Template-Updates

Agentengestützt mit `$template-update` ([Skill](.agents/skills/template-update/SKILL.md))
oder manuell wie folgt:

Bei sauberem Arbeitsverzeichnis vom aktuellen Projekt-Hauptbranch (hier `main`)
einen Update-Branch erstellen:

```sh
git fetch template
git switch main
git switch -c chore/template-update
git merge template/main
```

Konflikte lösen, betroffene Dateien mit `git add` markieren und den Merge mit
`git merge --continue` abschließen. Änderungen prüfen, dann übernehmen:

```sh
git switch main
git merge --no-ff chore/template-update
git branch -d chore/template-update
```

Auch bei einem Merge Request einen normalen Merge verwenden, keinen Squash oder
Rebase: Die Template-Abstammung bleibt erhalten, sodass spätere Updates seit dem
zuletzt integrierten Stand zusammengeführt werden. Neue Konflikte sind weiterhin
möglich. Bei Projekten ohne gemeinsame Historie ist eine separate Migration nötig.
Nach Infrastrukturänderungen die relevanten [Prüfungen](#prüfungen) durchführen
und den Container gemäß [Verwendung](#verwendung) neu erstellen.

## Docker im Entwicklungscontainer

Das Projekt-Image benötigt ein Debian-Basis-Image mit vorhandenem, nicht als root
laufendem `USER_NAME` und installiert Docker CLI, Buildx und Compose aus Dockers
signiertem Debian-APT-Repository. Der Daemon läuft auf dem Host.

`DOCKER_SOCKET_PATH` bezeichnet den Host-Socket, standardmäßig
`/var/run/docker.sock`. Compose mountet ihn nach `/var/run/docker-host.sock`; ein
lokaler Proxy stellt `/var/run/docker.sock` für den Entwicklungsbenutzer bereit,
ohne Host-GID oder Host-Socket-Rechte zu ändern. Der Socket muss vor dem Start
existieren. Für einen Rootless-Daemon dessen Socket-Pfad eintragen; VM-Geräte und
Netzwerkrechte müssen trotzdem auf dem Host verfügbar sein. Rootless Docker
garantiert daher keine VM-Unterstützung.

Nach `make up` oder dem Öffnen mit Dev Containers im Container prüfen:

```sh
docker version
docker compose version
docker buildx version
```

Der Host-Daemon löst Bind-Mount-Quellen auf: Ein Containerpfad wie `/workspace`
muss auf dem Host nicht existieren. Der VM-Helfer verwendet deshalb benannte Volumes.

## Virtuelle Maschinen

Der Helfer benötigt einen lokalen Linux-x86_64-Docker-Host mit aktivierter
Virtualisierung/KVM, `/dev/kvm` und `/dev/net/tun`; Docker Desktop und ARM64
werden nicht unterstützt. Die Geräte gehören ausschließlich in VM-Container; der
Entwicklungscontainer benötigt weder KVM noch `NET_ADMIN`.

Der Projekt-Skill wird mit `$provision-vm ubuntu` verwendet. Direkte Nutzung im
Entwicklungscontainer:

```sh
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu --dry-run
# Nach Prüfung/Freigabe der Vorschau:
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntu
# Zweite VM mit eigenem Namen und Port:
python3 .agents/skills/provision-vm/scripts/provision-vm.py ubuntus --name server --port 8007
```

Defaults: 2 CPUs, 4G RAM, 64G virtuelle Disk und Port 8006; `--cpus`, `--ram`,
`--disk`, `--name` und `--port` ändern sie. `ubuntu` startet die Desktop-,
`ubuntus` die Server-Installation. Das auf einen Digest festgelegte Image
`qemux/qemu:7.50` kann über `QEMU_IMAGE` bewusst überschrieben werden. Beim ersten
Start werden Image und Betriebssystemmedium heruntergeladen.

Die Konsole auf dem Host unter `http://127.0.0.1:8006/` öffnen und das Betriebssystem
interaktiv installieren. Sie wird nur auf Host-Loopback veröffentlicht. Ein
laufender VM-Container bedeutet noch keine fertige Gastinstallation. Bei Fehlern
Docker-Logs, Gerätezugriff und freien Host-Port prüfen; es gibt keinen automatischen
Emulations-Fallback.

Die Konfiguration liegt in `.local/vms/<name>/compose.json`, die Daten im Volume
`<projekt>-vm-<name>_storage`. Identische Aufrufe verwenden dieselbe VM; geänderte
Konfigurationen unter demselben Namen werden abgelehnt. Während eines Starts werden
weitere Provisionierungsaufrufe für dieselbe VM abgewiesen; danach erneut versuchen.
Der Helfer gibt Compose-Befehle für Status, Logs, Stoppen und Entfernen aus. `stop`
und `down` erhalten den Speicher; `down -v` löscht ihn und erfordert ausdrückliche
Löschfreigabe. `make down` betrifft nur die Entwicklungsumgebung: VMs laufen in
separaten Compose-Projekten und werden dadurch nicht gestoppt.

## sudo und Agentenfreigabe

Der Entwicklungsbenutzer erhält passwortloses `sudo`. Agenten müssen vor sudo,
vergleichbarer Rechteerhöhung und privilegierten Docker-Aktionen konkrete Befehle,
Zweck und Auswirkungen freigeben lassen; eine passende ausdrückliche Freigabe muss
nicht erneut eingeholt werden. Die vollständige Regel steht in `AGENTS.md`; der
VM-Skill fordert vor der Freigabe eine konkrete Vorschau.

OpenCode fragt zusätzlich bei direkten `sudo`-/`su`-Aufrufen nach; diese Muster
erfassen nicht jede indirekte Rechteerhöhung. Automatische Bestätigungsmodi oder
Agent-Overrides dürfen die Projektregel nicht umgehen. Mensch und Agent nutzen
dieselbe Unix-ID: Dies ist keine technische Sicherheitsgrenze. Zugriff auf einen
normalen Docker-Host-Socket verleiht weitreichende Host-Rechte.

## Prüfungen

Die automatisierten Verhaltenstests benötigen nur Python und simulieren den
Docker-Daemon:

```sh
python3 -m unittest discover -s tests -v
sh -n infra/entrypoint.sh infra/docker-session.sh
```

Zusätzlich auf dem Zielhost `make config`, `make build` und `make up` ausführen,
Docker CLI/Plugins als Entwicklungsbenutzer prüfen und nach Freigabe `sudo -n true`
testen. Socket-Zugriff auch mit abweichender Host-GID und nach Container-Neustart
prüfen; Host-Socket-Rechte müssen erhalten bleiben. Eine Ubuntu-VM starten, Konsole
und lokale Portbindung prüfen und nach Installation die VM mit Compose neu erstellen,
um die Persistenz zu bestätigen.

## Adaptive Delegation

Der Skill `delegate-change` ersetzt den bisherigen festen Modellablauf. Das Dockerfile
installiert neben OpenCode und OpenSpec Codex CLI, Claude Code und DeepSeek Harness
als globale npm-Pakete mit `@latest`. Paketwahl und Installationsoptionen werden nur
in `infra/Dockerfile` angepasst; der Skill liefert `agent-delivery` und verwendet
CLIs aus `PATH`. Er erzwingt keine feste Harness-Version, prüft aber benötigte
Headless-Flags. Projekte können eigene Harnesses über `PATH` bereitstellen.

`latest` wird beim Installationsschritt aufgelöst. Für Updates auf dem Host
`make stop`, `make rebuild` und `make recreate` ausführen (siehe [Verwendung](#verwendung)).
Ein normaler Build kann den bisherigen
Installationslayer wiederverwenden; laufende Container aktualisieren Harnesses nicht
automatisch.

```sh
agent-delivery help
agent-delivery doctor
agent-delivery config
agent-delivery run --change mein-change
```

Die [vollständige Hilfe](.agents/skills/delegate-change/references/help.md) beschreibt
Task-Dateien, Erstkonfiguration, Supervisorentscheidungen, Budgets und Wiederaufnahme.
Die lokale Zustimmung liegt im gemeinsamen Git-Verzeichnis; neue Klone starten
unkonfiguriert. Credentials werden erst zur Laufzeit eingerichtet; gespeicherte
CLI-Anmeldungen im Home-Volume bleiben erhalten. Der Build authentifiziert keine Modelle.

Für DSH lädt Compose die optionale Datei `~/.config/dsh/key.env` vom
**Host**, auf dem `make` ausgeführt wird. Sie liegt außerhalb des Repositorys
und kann von mehreren Projekten verwendet werden. Auf dem Host einmal anlegen:

```sh
mkdir -p ~/.config/dsh
touch ~/.config/dsh/key.env
chmod 600 ~/.config/dsh/key.env
```

Die Datei lokal in einem Editor öffnen und den Schlüssel eintragen:

```dotenv
DEEPSEEK_API_KEY=dein-api-key
```

Den Schlüssel aus einer bisher verwendeten Projekt-`.env` entfernen. Unter
`environment` in Compose keinen zusätzlichen `DEEPSEEK_API_KEY`-Eintrag setzen:
Dieser würde den Wert aus `key.env` überschreiben, auch bei leerem Wert.
Fehlt die Datei oder der Eintrag, bleibt `DEEPSEEK_API_KEY` ungesetzt; der
Container funktioniert weiterhin, und `agent-delivery doctor` meldet für DSH
`auth: missing`. Ein Hinweistext als Variablenwert wäre ein ungültiger API-Key.
Die optionale Einbindung mit `required: false` benötigt Compose ab Version 2.24.0.

Nach dem Anlegen oder Ändern des Schlüssels auf dem Host `make stop` und
`make recreate` ausführen und VS Code erneut mit dem Container verbinden.
`agent-delivery doctor` sollte dann für `deepseek-harness` `auth: present` melden;
das bestätigt die vorhandene Variable, noch keine erfolgreiche API-Anfrage.
Ein Image-Rebuild ist dafür nicht erforderlich.

Der Schlüssel bleibt als Umgebungsvariable in der Containerkonfiguration und
der lokalen Startkonfiguration unter `.local/dev-container/` sichtbar. Ausgaben
von `docker inspect` oder `docker compose config` können ihn enthalten.

Die Sandbox benötigt Hosteinrichtung und Engine-Start durch `make up`. Der separat
geprüfte Lauf mit diesen Sicherheitsoptionen bestand alle 13 Smoke-Prüfungen. Ein
echter delegierter Modellauftrag erfordert zusätzlich bestätigte Skill-Konfiguration
und nutzbare Provideranmeldungen, die der Image-Build nicht einrichtet. Siehe
[Prüfstand und Harnessdetails](.agents/skills/delegate-change/references/harnesses.md).
Die zusätzlichen Tests benötigen `python3-jsonschema` (im Image enthalten):

```sh
python3 -m unittest discover -s tests -v
python3 /opt/agent-tools/smoke.py
```

Die [Sandboxdokumentation](infra/security/README.md#quickstart) beschreibt die
[Hostinstallation](infra/security/README.md#regulärer-template-start), [Migration](infra/security/README.md#migration-vom-separaten-testcontainer),
[VS-Code-Grenzen](infra/security/README.md#vs-code) und [Integrationstests](infra/security/README.md#verifikation-der-integration).
Hostprofile werden niemals automatisch geladen.

### Delegation direkt im vorhandenen Container

Mit lokal gesetztem `execution.mode: "direct"` laufen Worker und Prüfungen in der
Supervisorumgebung und verwenden deren Docker-Zugang. Ein Prüf-Broker oder
verschachtelter Daemon ist nicht erforderlich. Separate Quellkopien, Reviews und
Budgets bleiben bestehen. Sandboxmodus bleibt optional verfügbar und ist für
bestehende Konfigurationen der Standard. Einrichtung und Grenzen stehen in der
[Delegationshilfe](.agents/skills/delegate-change/references/help.md#direkte-ausführung-im-entwicklungscontainer).

### Autonome Delegation beobachten

Nach expliziter Konfiguration eines Detached-Supervisors kann der Runner mit
`agent-delivery run --change ID --background` unabhängig vom Startterminal laufen.
Die bestätigte Run-ID gehört zu genau einem Besitzer des Repository-Locks.
`agent-delivery status RUN --follow` zeigt Fortschritt ohne Modellaufrufe; das
Schließen des Beobachters beendet die Implementierung nicht. Interne Korrekturen
bleiben budgetiert und verwenden die registrierten Rollenressourcen.

Private Prüflogs und Berichte bleiben im Run-Verzeichnis erhalten. Jeder reguläre
Halt liefert `outcome.json`; nur ein verifizierter Erfolg liefert zusätzlich
`completion.json` für denselben Snapshot und dieselbe Ergebnisgeneration.
Containerverlust oder ausdrücklicher Abbruch erfordern eine bewusste Wiederaufnahme
mit Prüfung erhaltener Worker-/Importzustände. Eine automatische Chat-Nachricht
setzt eine passende Integration der Oberfläche voraus. Details stehen in der
[Runner-Hilfe](.agents/skills/delegate-change/references/help.md).

### Interactive delegation supervision

With `supervisor.mode: attached`, the calling agent session supervises delivery,
reports progress and continues internal decision handoffs without routine user
confirmation. Select GPT-6.1 Sol Medium in the session UI as the recommended local
coordination profile. Continuation requires an active session. Detached execution
remains available for explicitly configured background runs.
`agent-delivery config profile autonomous` changes budget settings while preserving
supervision; `--supervisor-resource ID` explicitly selects detached supervision for
compatibility with existing commands. See the delegate-change skill for the loop
and its stopping conditions.

### Optional Telegram for attached supervision

Attached sessions can use a private Telegram bot for updates and numbered questions.
Configure `AGENT_DELIVERY_TELEGRAM_TOKEN`, then use `agent-delivery dialog pair`
and keep `agent-delivery dialog serve` running. CLI and Telegram share a durable
mailbox: the first complete valid reply wins, with no question deadline.
Tool reports are independently controlled by `/tools off` or `/tools 5` (minutes)
and `/verbosity kurz|normal|ausführlich`. Attached supervisors explicitly record
sanitized tool summaries; runner phase transitions are emitted automatically when
the token is present. See the [setup and operational limits](.agents/skills/delegate-change/references/telegram.md).
This integration does not change detached supervision.
