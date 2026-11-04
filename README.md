# Entwicklung der Umgebungsvorlage

Dieses Root ist das Entwicklungsrepository und **keine kopierbare Projektvorlage**.
Die freigegebenen Projektdateien stehen unter [template/](template/README.md).
Dateigrenzen und Prüfnachweise: [Inventar](docs/template-boundary.md).
Root-OpenSpec, Tests, requirements-dev.txt und .agent-delivery bleiben Entwicklung.
Root-bootstrap installiert nur die Entwicklungsabhängigkeiten. Die Root-Adapter
verwenden die kanonischen Laufzeitquellen unter template/; der Root-Compose-Build
verwendet template/ als Kontext und bindet den Entwicklungsworkspace ein.

Die [Copier-Anleitung](docs/template-releases.md) beschreibt die gepinnte
Installation, explizite Releasewahl, Projektgenerierung und lokale
TAR-/Manifest-/Prüfsummen-Erzeugung. Es wird nichts automatisch veröffentlicht.

Die folgenden Betriebsdetails beschreiben den bisherigen Entwicklungsbetrieb.
Für neue Projekte gelten die Anleitung und Erweiterungspunkte in template/README.md.
Ein konsumierbares Release folgt erst nach den separaten Release-/Update-Changes.

# Entwicklungsumgebung als Template

Generische Entwicklungsumgebung mit Docker, VS Code Dev Containers, Coding-Agenten,
OpenSpec und optionalen VM-Werkzeugen. Anwendungscode, fachliche Spezifikationen,
Testdaten und projektspezifische Testumgebungen werden im abgeleiteten Projekt ergänzt.

Der Compose-Service heißt `devenv-template`. Container, Projekt-Image und Home-Volume werden
über `COMPOSE_PROJECT_NAME` getrennt. Nach `make init` in `.env` einen eindeutigen
Projektnamen setzen und bei Bedarf `CORE_IMAGE`, Benutzer und Home-Pfad anpassen.

`make up` und VS Code verwenden dieselbe Compose-Konfiguration mit Docker-Zugriff
über den Socket-Proxy. Der Start benötigt die
[Host-Sandbox-Einrichtung](template/infra/security/README.md).

## Voraussetzungen

Auf dem Host: Python 3, Docker mit Compose v2.24.0 oder neuer und Make; für VS Code
zusätzlich **Dev Containers**. Docker-Builds und Container-Verwaltung erfolgen
auf dem Host. Der Sandbox-Start benötigt einen lokalen Linux-x86_64-Docker-Daemon
mit AppArmor ABI 4; Rootless Docker ist für diesen Startweg nicht freigegeben.

Einmal pro Docker-Host das [Sandboxprofil prüfen und einrichten](template/infra/security/README.md#quickstart).
Die Installation erfolgt ausdrücklich auf dem Host; `make init` und Image-Build
ändern dessen Sicherheitskonfiguration nicht. Das unveränderte Profil kann für
weitere Projekte auf demselben Host wiederverwendet werden.

Vor der ersten Nutzung im Basis-Repository `make build` ausführen. Das Basis-Image
muss im selben Docker-Daemon verfügbar sein, mit dem das Projekt gebaut wird;
alternativ `CORE_IMAGE` auf ein verfügbares Registry-Image setzen. Benutzer und
UID/GID stammen aus dem Basis-Image. Unter Linux sollten die IDs zum Host passen,
damit der Workspace beschreibbar ist; Abweichungen werden beim Bau des
Basis-Images konfiguriert.

## Verwendung

```sh
make init       # .env aus der Template-Vorlage anlegen; vorhandene Datei erhalten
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

`make` ohne Target und `make all` entsprechen `make build`. Build und Rebuild verwenden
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

Neue Projekte kopieren ausschließlich `template/`. Projektpakete, Compose-Dienste,
Make-Ziele und Bootstrap werden über die [projektbesessenen Erweiterungspunkte](template/README.md#projektbesessene-erweiterungen)
ergänzt. Die Template-Tests und Entwicklungsabhängigkeiten bleiben hier am Root.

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

Der [Root-Einstieg](.agents/skills/template-update/SKILL.md) verweist auf den
[kanonischen ausgelieferten Copier-Skill](template/.agents/skills/template-update/SKILL.md).
Er prüft `.copier-answers.yml`, unveränderte Herkunftstags, Copier **9.19.1**,
sauberen Git-Zustand und ein stabiles Zielrelease. Ohne explizites Ziel wird das
neueste kompatible stabile Release derselben Major-Linie ausgewählt und vor dem
Schreiben samt Commit berichtet. Kein HEAD, Downgrade oder Root-Git-Merge.

Updates erfolgen einmal auf einem separaten Branch. Konflikte, Projektchecks,
Wiederaufnahme und lokale Fast-forward-Integration sind im Skill beschrieben.
Ein Updateauftrag umfasst nötige lokale Commits; Push, Veröffentlichung und
Containerneustart benötigen separate Aufträge. Ohne gültige Basis wird unverändert
angehalten. Die [explizite Altprojektmigration](template/.agents/skills/template-update/references/migration.md)
verlangt belegte Herkunft, temporären Render und den Erhalt fachlicher Dateien.
Der Entwicklungsroot selbst wird nicht migriert oder aktualisiert.

[Releasewerkzeuge](docs/template-releases.md) und
[gezielte Fixture-Nachweise](docs/checks/template-update-verification.md)
bleiben Entwicklungswerkzeuge. Ein lokaler Test ersetzt weder den Runner-Pflichtcheck
noch eine gesonderte Release-/Hostfreigabe.

## Docker im Entwicklungscontainer

Das Projekt-Image benötigt ein Debian-Basis-Image mit vorhandenem, nicht als root
laufendem `USER_NAME` und installiert Docker CLI, Buildx und Compose aus Dockers
signiertem Debian-APT-Repository. Der Daemon läuft auf dem Host.

`DOCKER_SOCKET_PATH` bezeichnet den Host-Socket, standardmäßig
`/var/run/docker.sock`. `docker-compose.yml` mountet ihn nach `/var/run/docker-host.sock`; ein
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

Die automatisierten Verhaltenstests simulieren den Docker-Daemon; die Delegationstests
benötigen zusätzlich `jsonschema` aus `requirements-dev.txt`:

```sh
make bootstrap  # einmalig: .venv mit den Testabhängigkeiten anlegen
make check      # unittest und Shell-Syntaxprüfung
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
in `template/infra/Dockerfile` angepasst; der Skill liefert `agent-delivery` und verwendet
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
make test-plain
python3 /opt/agent-tools/smoke.py
```

Die [Sandboxdokumentation](template/infra/security/README.md#quickstart) beschreibt die
[Hostinstallation](template/infra/security/README.md#regulärer-template-start), [Migration](template/infra/security/README.md#migration-vom-separaten-testcontainer),
[VS-Code-Grenzen](template/infra/security/README.md#vs-code) und [Integrationstests](template/infra/security/README.md#verifikation-der-integration).
Hostprofile werden niemals automatisch geladen.

### Delegation direkt im vorhandenen Container

Mit lokal gesetztem `execution.mode: "direct"` laufen Worker und Prüfungen in der
Supervisorumgebung und verwenden deren Docker-Zugang. Ein Prüf-Broker oder
verschachtelter Daemon ist nicht erforderlich. Separate Quellkopien, Reviews und
Budgets bleiben bestehen. Sandboxmodus bleibt optional verfügbar und ist für
bestehende Konfigurationen der Standard. Einrichtung und Grenzen stehen in der
[Delegationshilfe](.agents/skills/delegate-change/references/help.md#direkte-ausführung-im-entwicklungscontainer).

### Autonome Delegation beobachten

Die aktive Sitzung koordiniert den Runner im Vordergrund.
`agent-delivery status RUN --follow` zeigt Fortschritt ohne Modellaufrufe.

Private Prüflogs und Berichte bleiben im Run-Verzeichnis erhalten. Jeder reguläre
Halt liefert `outcome.json`; nur ein verifizierter Erfolg liefert zusätzlich
`completion.json` für denselben Snapshot und dieselbe Ergebnisgeneration.
Containerverlust oder ausdrücklicher Abbruch erfordern eine bewusste Wiederaufnahme
mit Prüfung erhaltener Worker-/Importzustände. Eine automatische Chat-Nachricht
setzt eine passende Integration der Oberfläche voraus. Details stehen in der
[Runner-Hilfe](.agents/skills/delegate-change/references/help.md).

### Interactive delegation supervision

The calling agent session supervises delivery, reports progress and continues
internal handoffs using `resume --decision FILE`. Continuation requires an active
session. `agent-delivery config profile autonomous` adjusts budgets for that session.
Project policy lives in tracked `.agent-delivery/config.json`; machine availability,
broker installation paths and consent live in ignored `.agent-delivery/config.local.json`.
Use `agent-delivery config migrate` to explicitly split an older local configuration.

New runs use private SQLite metadata with immutable backend markers; existing JSON
runs keep their backend and schedule. Diagnostic JSON exports cannot restore a
SQLite run. See [storage, backup and recovery](.agents/skills/delegate-change/references/help.md#new-run-sqlite-persistence)
for local filesystem assumptions, conservative crash accounting and older-binary
restrictions.

### Optional Telegram for attached supervision

Attached sessions can use a private Telegram bot for updates and numbered questions.
Configure `AGENT_DELIVERY_TELEGRAM_TOKEN`, then use `agent-delivery dialog pair`
and keep `agent-delivery dialog serve` running. CLI and Telegram share a durable
mailbox: the first complete valid reply wins, with no question deadline.
Tool reports are independently controlled by `/tools off` or `/tools 5` (minutes)
and `/verbosity kurz|normal|ausführlich`. Attached supervisors explicitly record
sanitized tool summaries; runner phase transitions are emitted automatically when
the token is present. See the [setup and operational limits](.agents/skills/delegate-change/references/telegram.md).

For delegate-change verification, `verification.schedule: "optimized"` moves
checks without explicit phases to the final release phase after independent
candidate review. Existing configurations retain `legacy`; explicit phases and
freshness obligations are preserved. Same-run SQLite receipt reuse is separately
opt-in and requires a complete measured input/toolchain/environment boundary,
exact coverage and intact evidence. Unknown or external inputs always execute.
Explicit evidence age limits are checked again at completion for both first
executions and reused checks, including time spent in subsequent checks.
See [verification schedules and receipts](.agents/skills/delegate-change/references/help.md#verification-schedules-and-same-run-receipts)
for policy fields and metadata-only completion rules.
The [integration evidence report](.agents/skills/delegate-change/references/acceptance-verification-retention.md)
maps fixture scenarios to observed results and exact gate counts, and distinguishes
local checks from the runner's regression and independent review evidence.
