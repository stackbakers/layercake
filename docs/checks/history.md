# Historische Dokumentation und Prüfnachweise

Stand vor der Dokumentationskonsolidierung. Historische Befehle, Pfade und
Ergebnisstände sind keine aktuelle Betriebsanleitung. Aktueller Einstieg: [README](../../README.md).


## Quelle: `README.md`

# Entwicklung der Umgebungsvorlage

Dieses Root ist das Entwicklungsrepository und **keine kopierbare Projektvorlage**.
Die freigegebenen Projektdateien stehen unter [template/](../../template/README.md).
Dateigrenzen und Prüfnachweise: [Inventar](../development.md).
Root-OpenSpec, Tests, requirements-dev.txt und .agent-delivery bleiben Entwicklung.
Root-bootstrap installiert nur die Entwicklungsabhängigkeiten. Die Root-Adapter
verwenden die kanonischen Laufzeitquellen unter template/; der Root-Compose-Build
verwendet template/ als Kontext und bindet den Entwicklungsworkspace ein.

Die [Copier-Anleitung](../development.md) beschreibt die gepinnte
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
[Host-Sandbox-Einrichtung](../../template/docs/security.md).

## Voraussetzungen

Auf dem Host: Python 3, Docker mit Compose v2.24.0 oder neuer und Make; für VS Code
zusätzlich **Dev Containers**. Docker-Builds und Container-Verwaltung erfolgen
auf dem Host. Der Sandbox-Start benötigt einen lokalen Linux-x86_64-Docker-Daemon
mit AppArmor ABI 4; Rootless Docker ist für diesen Startweg nicht freigegeben.

Einmal pro Docker-Host das [Sandboxprofil prüfen und einrichten](../../template/docs/security.md#quickstart).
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
Make-Ziele und Bootstrap werden über die [projektbesessenen Erweiterungspunkte](../../template/README.md#projektbesessene-erweiterungen)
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

Der [Root-Einstieg](../../.agents/skills/template-update/SKILL.md) verweist auf den
[kanonischen ausgelieferten Copier-Skill](../../template/.agents/skills/template-update/SKILL.md).
Er prüft `.copier-answers.yml`, unveränderte Herkunftstags, Copier **9.19.1**,
sauberen Git-Zustand und ein stabiles Zielrelease. Ohne explizites Ziel wird das
neueste kompatible stabile Release derselben Major-Linie ausgewählt und vor dem
Schreiben samt Commit berichtet. Kein HEAD, Downgrade oder Root-Git-Merge.

Updates erfolgen einmal auf einem separaten Branch. Konflikte, Projektchecks,
Wiederaufnahme und lokale Fast-forward-Integration sind im Skill beschrieben.
Ein Updateauftrag umfasst nötige lokale Commits; Push, Veröffentlichung und
Containerneustart benötigen separate Aufträge. Ohne gültige Basis wird unverändert
angehalten. Die [explizite Altprojektmigration](../../template/.agents/skills/template-update/references/migration.md)
verlangt belegte Herkunft, temporären Render und den Erhalt fachlicher Dateien.
Der Entwicklungsroot selbst wird nicht migriert oder aktualisiert.

[Releasewerkzeuge](../development.md) und
[gezielte Fixture-Nachweise](history.md)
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

Die [vollständige Hilfe](../../.agents/skills/delegate-change/references/help.md) beschreibt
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
[Prüfstand und Harnessdetails](../../.agents/skills/delegate-change/references/harnesses.md).
Die zusätzlichen Tests benötigen `python3-jsonschema` (im Image enthalten):

```sh
make test-plain
python3 /opt/agent-tools/smoke.py
```

Die [Sandboxdokumentation](../../template/docs/security.md#quickstart) beschreibt die
[Hostinstallation](../../template/docs/security.md#regulärer-template-start), [Migration](../../template/docs/security.md#migration-vom-separaten-testcontainer),
[VS-Code-Grenzen](../../template/docs/security.md#vs-code) und [Integrationstests](../../template/docs/security.md#verifikation-der-integration).
Hostprofile werden niemals automatisch geladen.

### Delegation direkt im vorhandenen Container

Mit lokal gesetztem `execution.mode: "direct"` laufen Worker und Prüfungen in der
Supervisorumgebung und verwenden deren Docker-Zugang. Ein Prüf-Broker oder
verschachtelter Daemon ist nicht erforderlich. Separate Quellkopien, Reviews und
Budgets bleiben bestehen. Sandboxmodus bleibt optional verfügbar und ist für
bestehende Konfigurationen der Standard. Einrichtung und Grenzen stehen in der
[Delegationshilfe](../../.agents/skills/delegate-change/references/help.md#direkte-ausführung-im-entwicklungscontainer).

### Autonome Delegation beobachten

Die aktive Sitzung koordiniert den Runner im Vordergrund.
`agent-delivery status RUN --follow` zeigt Fortschritt ohne Modellaufrufe.

Private Prüflogs und Berichte bleiben im Run-Verzeichnis erhalten. Jeder reguläre
Halt liefert `outcome.json`; nur ein verifizierter Erfolg liefert zusätzlich
`completion.json` für denselben Snapshot und dieselbe Ergebnisgeneration.
Containerverlust oder ausdrücklicher Abbruch erfordern eine bewusste Wiederaufnahme
mit Prüfung erhaltener Worker-/Importzustände. Eine automatische Chat-Nachricht
setzt eine passende Integration der Oberfläche voraus. Details stehen in der
[Runner-Hilfe](../../.agents/skills/delegate-change/references/help.md).

### Interactive delegation supervision

The calling agent session supervises delivery, reports progress and continues
internal handoffs using `resume --decision FILE`. Continuation requires an active
session. `agent-delivery config profile autonomous` adjusts budgets for that session.
Project policy lives in tracked `.agent-delivery/config.json`; machine availability,
broker installation paths and consent live in ignored `.agent-delivery/config.local.json`.
Use `agent-delivery config migrate` to explicitly split an older local configuration.

New runs use private SQLite metadata with immutable backend markers; existing JSON
runs keep their backend and schedule. Diagnostic JSON exports cannot restore a
SQLite run. See [storage, backup and recovery](../../.agents/skills/delegate-change/references/help.md#new-run-sqlite-persistence)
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
the token is present. See the [setup and operational limits](../../.agents/skills/delegate-change/references/telegram.md).

For delegate-change verification, `verification.schedule: "optimized"` moves
checks without explicit phases to the final release phase after independent
candidate review. Existing configurations retain `legacy`; explicit phases and
freshness obligations are preserved. Same-run SQLite receipt reuse is separately
opt-in and requires a complete measured input/toolchain/environment boundary,
exact coverage and intact evidence. Unknown or external inputs always execute.
Explicit evidence age limits are checked again at completion for both first
executions and reused checks, including time spent in subsequent checks.
See [verification schedules and receipts](../../.agents/skills/delegate-change/references/help.md#verification-schedules-and-same-run-receipts)
for policy fields and metadata-only completion rules.
The [integration evidence report](history.md)
maps fixture scenarios to observed results and exact gate counts, and distinguishes
local checks from the runner's regression and independent review evidence.


## Quelle: `template/README.md`

# Projektumgebung

Dieses Verzeichnis enthält die eigenständige Infrastrukturvorlage. Versionierte
Projekte werden mit Copier aus einem ausdrücklich gewählten Release erzeugt oder
aus einem geprüften Releasearchiv entpackt, jeweils einschließlich versteckter
Dateien und `.copier-answers.yml`. Es enthält keine Entwicklungs-OpenSpec-Inhalte,
Tests oder Delivery-Konfiguration. Ein konsumierbares Release setzt die separate
Freigabe aller Template-Changes voraus. Einen Root-Merge aus dem
Entwicklungsrepository nicht als Projektupdate verwenden.

Voraussetzungen: Python 3, Make, Docker Compose ab 2.24, ein verfügbares Debian-
Basisimage `devenv/core:latest` (oder `CORE_IMAGE` in `.env`) mit dem konfigurierten
Nicht-root-Benutzer. Für den Sandbox-Start: lokaler Linux-x86_64-Docker-Host mit
AppArmor ABI 4. Siehe [Hosteinrichtung](../../template/docs/security.md). Privilegierte
Hostaktionen sind separat freizugeben; diese Vorlage installiert keine Hostprofile.

`make init` legt `.env` ohne Überschreiben an. Anschließend eindeutigen
`COMPOSE_PROJECT_NAME`, Image und Benutzer prüfen. Auf dem Host: `make build`,
`make up`; interaktiv: `make shell` oder `make tmux`. `make stop` und danach
`make recreate` übernehmen Imageänderungen unter Erhalt der Volumes. `make down`
entfernt Container und Netzwerk, nicht das Home-Volume. `make config` validiert
Compose ohne Containerstart. VS Code verwendet dieselbe Konfiguration und startet
`make init bootstrap` nach Erstellung. `bootstrap` installiert keine Testpakete
der Template-Entwicklung.

## Eigene Git-Historie und Vorlagenupdates

Nach Generierung oder Entpacken selbst `git init`, `git add .` und
`git commit -m "Initialize generated project"` ausführen. Die Quellhistorie wird
nicht übernommen. `.copier-answers.yml` gehört ins eigene Git; sie enthält
Quelladresse, Release-Ref, vollständigen Quellcommit und nicht geheime Antworten.
Nicht von Hand bearbeiten und keine Zugangsdaten darin speichern. Der gewählte
Projektname ist in `.env.example` voreingestellt; `.env` bleibt lokale Konfiguration.

Für Updates Python >=3.10, Git >=2.27 und Copier **9.19.1** installieren,
beispielsweise `pipx install 'copier==9.19.1'`. Die gespeicherte Quelle und Tags
müssen erreichbar sein. Für den Skill `COPIER_PYTHON` auf den Pythoninterpreter
mit installiertem Copier setzen; bei pipx ist dies der Interpreter seiner
Copier-Umgebung, nicht automatisch das System-Python. Sowohl das Prüfwerkzeug
als auch `-m copier` müssen mit diesem Interpreter laufen. Der mitgelieferte
[template-update-Skill](../../template/.agents/skills/template-update/SKILL.md) prüft die Basis
und wählt ein ausdrückliches Zielrelease oder das neueste kompatible stabile
Release derselben Major-Linie. Er berichtet den aufgelösten Zielcommit vor dem
Schreiben. Keine automatische Auswahl von HEAD und kein Downgrade.

Vorher lokale Anpassungen bewusst committen; Worktree und Index müssen sauber
sein. Der Skill aktualisiert einmal mit Copier auf einem eigenen Updatebranch,
prüft Inline-Konflikte, `.rej`, unmerged Index und Herkunftsmetadaten gemeinsam
mit dem gesamten Diff. Erst nach erfolgreichen projektspezifischen Checks werden
die nötigen lokalen Commits erstellt und lokal integriert. Bei Konflikten oder
fehlgeschlagenen Checks bleiben Branch und Lösungen für die dokumentierte
Wiederaufnahme erhalten. Hauptbranchänderungen blockieren die Integration.
Ein Copier-Exitcode allein beweist keinen Updateerfolg. Keine festen Tests der
Template-Entwicklung im Projekt voraussetzen und kein `--trust` verwenden.

Ein Updateauftrag erlaubt keine Pushes, Veröffentlichung oder Containerneustarts.
Ohne gültige Metadaten stoppt der Skill; Altprojekte benötigen eine ausdrücklich
beauftragte [Migration](../../template/.agents/skills/template-update/references/migration.md)
mit belegter Altbasis und Schutz fachlicher Inhalte sowie lokaler Freigaben.

Reproduzierbarkeit bezieht sich auf den Vorlagendateibaum. Bewegliche Images wie
`devenv/core:latest` und externe Paketquellen erlauben daraus keine Aussage über
einen reproduzierbaren Imagebau.

## Projektbesessene Erweiterungen

- `project/packages.txt`: Debian-Paketnamen, ein Name pro Zeile; leere Zeilen und
  vollständige Kommentarzeilen mit `#` werden ignoriert. Danach Image neu bauen.
- `project.mk`: eigene Make-Ziele. `bootstrap-project` mit einem Rezept definieren,
  um Anwendungsabhängigkeiten einzurichten. `bootstrap` ruft dieses Ziel auf.
  Eigene Testziele ebenfalls hier definieren; keine Template-Testabhängigkeiten.
- `compose.project.yml`: zusätzliche Dienste und Volumes. In der projektbesessenen
  `.devcontainer/devcontainer.json` `dockerComposeFile` auf
  `["../docker-compose.yml", "../compose.project.yml"]` setzen. Bei Bedarf
  `runServices` erweitern. Make und VS Code verwenden beide dieselbe Dateiliste.
  Build-Kontext bleibt das Projekt; neue Dateien sind innerhalb davon aufzulösen.
- `.env`, `.devcontainer/devcontainer.json`, `project/` und `project.mk` gehören dem
  Projekt. Zentrale Laufzeitdateien sind `infra/`, `infra/devenv.mk` und die
  Basis-Compose-Datei. Erweiterungen benötigen keine Änderung dieser Dateien.

OpenSpec bei Bedarf im Projekt selbst initialisieren. `agent-delivery` wird im
Image aus dem mitgelieferten Skill installiert; seine Projektkonfiguration,
Budgets, Rollen und lokalen Freigaben werden erst im Projekt eingerichtet.
Die ausgewählten Skills `commit`, `delegate-change`, `provision-vm` und
`template-update` sind lokal vorhanden. Der reguläre Claude-Skill-Einstieg
verweist innerhalb des Projekts auf die kanonische
`delegate-change`-Anleitung; es werden keine Symlinks benötigt.
Weitere providerspezifische OpenSpec-Skills erzeugt das Projekt bei Einrichtung.

## Interaktive Umgebung

`project/interactive-env.json` ist ein JSON-Objekt mit Variablennamen als Schlüsseln.
Jede Projektregel **ersetzt die gesamte Standardregel** desselben Namens; weitere
Namen ergänzen die Standards. Beispiel:

```json
{
  "EXTRA": {"mode": "host", "missing": "omit", "empty": "empty"},
  "COLORTERM": {"mode": "value", "value": "24bit"},
  "DISPLAY": {"mode": "disabled"}
}
```

`host` liest den Wert erst beim Aufruf. `missing` behandelt eine nicht gesetzte,
`empty` eine gesetzte leere Hostvariable; beide müssen `omit` (kein Exec-Override,
Containerwert bleibt maßgeblich) oder `empty` (explizit leer übergeben) sein.
`value` setzt den String `value` auch leer. `disabled` erzeugt keinen Override;
es entfernt keinen bereits im Container gesetzten Wert.

Standardregeln: `TERM`, `VTE_VERSION`, `DISPLAY` verwenden `host` mit jeweils
`missing=empty, empty=empty`; `TZ` verwendet `host` mit jeweils `omit`;
`COLORTERM` verwendet `value` mit `truecolor`. Eine fehlende Datei entspricht `{}`.
Namen müssen `[A-Za-z_][A-Za-z0-9_]*` erfüllen. Pro Modus sind ausschließlich die
oben genannten Felder erlaubt, doppelte Schlüssel und widersprüchliche Felder
führen vor Docker-Ausführung zum Fehler. Feste Werte müssen Strings ohne NUL sein.

Hostvariablen für Make exportieren, beispielsweise `export EXTRA='a b;$x'` und
`make shell`; zusätzliche Namen benötigen keine Änderung am Makefile oder Python.
Werte werden als einzelne Argumente übergeben, ohne Shell-Auswertung. Dieselben
Regeln gelten für direkten Python-Aufruf, `make shell` und `make tmux`.
`tmux new-session -A -s docker` erstellt eine Sitzung oder hängt an eine bestehende
an: die Regeln gelten in beiden Fällen für den Exec-Aufruf. Bereits laufende
Server, Sitzungen und Prozesse erhalten dadurch keine nachträgliche Neukonfiguration.
Neue tmux-Fenster unterliegen zudem den eigenen tmux-Umgebungsregeln.
Die interaktive Umgebung ändert keine Umgebungsfilter der isolierten Worker;
deren Filter und Richtlinien bleiben unabhängig davon wirksam.


## Quelle: `template/infra/security/README.md`

# Sicherheitsprofile für agent-delivery

Der reguläre Make-/VS-Code-Start verwendet einen Engine-Container mit gezielter
procfs-Ausnahme. Die Profile gelten für den ganzen Entwicklungscontainer und
erweitern bewusst seine erlaubte Kernel-Angriffsfläche. Ein direkter Compose-Start
verwendet die bisherigen Docker-Profile. Für den allgemeinen Projektstart siehe
[Projektstart](../../template/README.md).

## Quickstart

1. [Hostvoraussetzungen prüfen](#regulärer-template-start) und das Basis-Image
   bereitstellen.
2. Nach administrativer Freigabe auf dem Host `sudo sh infra/security/install-host.sh`
   ausführen. [Wirkung und Grenzen](#regulärer-template-start).
3. Auf dem Host `make init`, `make host-check` und `make up` ausführen; optional
   [VS Code verbinden](#vs-code). Details: [Projektstart](../../template/README.md).
4. Nach Änderungen `make stop` und `make recreate` ausführen; siehe
   [Neuerstellung](#regulärer-template-start) und [Projektverwendung](../../template/README.md).

[Profilumfang](#quellen-und-umfang), [Prüfung ohne Aktivierung](#prüfung-ohne-aktivierung),
[Integrationstests](#verifikation-der-integration) und [historische Prüfungen](#historische-prüfungen-und-manuelle-wege).

## Regulärer Template-Start

Auf jedem neuen Docker-Host müssen Linux x86_64, AppArmor ABI 4, der AppArmor-Parser,
Kernel-Usernamespaces, Python 3, Make und Docker mit Compose vorhanden sein.
Rootless Docker und Docker Desktop sind für diesen Workflow nicht validiert.
Das bekannte Basis-Image muss weiterhin vor dem Projekt gebaut werden.

Nach Prüfung und ausdrücklicher administrativer Freigabe auf dem Docker-Host:

```sh
sudo sh infra/security/install-host.sh
```

Das Skript prüft die Syntax und installiert und lädt ausschließlich
`/etc/apparmor.d/devenv-agent-delivery-v1`. Es überschreibt kein abweichendes
Profil; ein identisches lässt sich nach Hostneustart erneut laden. Globale Sysctls
und `docker-default` bleiben unverändert. Make und VS Code installieren nichts
automatisch; ein nicht unterstützter Parser/ABI-Stand führt zum Fehler.

Ein frisches Template-Projekt anschließend wie im [Quickstart](#quickstart) starten.

`host-check` prüft Plattform und Docker-AppArmor-Unterstützung ohne Containerstart.
Ob das benannte Profil tatsächlich geladen ist, prüft Docker erst beim Start;
fehlende Hostprofile führen zu einem Fehler mit Verweis auf diese Anleitung.
`make up` baut das aktuelle Dockerfile, erzeugt einen **gestoppten** Compose-Container
als Vorlage und übernimmt dessen Image-ID, Mounts, Ports, Netzwerke und Umgebung.
Die Engine erstellt danach den gleichnamigen regulären Entwicklungscontainer mit
den Sicherheitsoptionen. Unabhängige Services werden zunächst mit `up --no-start --no-deps`
auf ihre aktuelle Konfiguration gebracht. Direkte und indirekte Abhängige des
Entwicklungsservices folgen nach dessen Engine-Erstellung. Beim Austausch werden
diese neu erstellt, damit etwa `network_mode: service:<dev>` auf den endgültigen
Container verweist. Anschließend startet Compose den Graphen
mit `--no-recreate`. So bleiben Abhängigkeitsreihenfolge und Healthchecks erhalten,
ohne den vorbereiteten Entwicklungscontainer durch einen Standardcontainer zu ersetzen.
Die Vorlage wird niemals mit Standardprofilen gestartet.

Compose-Projekt-/Service-Labels bleiben erhalten; VS Code und die Make-Ziele
verwenden denselben Container. `down` erhält Home-Volumes; ein separater
`-sandbox`-Container entfällt. Andere Dienste und Abhängigkeiten werden mit
`--no-build` mitgestartet; ihre Images bei Bedarf vorher bauen oder ziehen.

Der Start prüft das aktive AppArmor-Profil und beide Bubblewrap-Policies. Bei
fehlgeschlagener Prüfung wird der Entwicklungscontainer gestoppt; kein ungeschützter
Ersatz. Ein Konfigurationsfingerabdruck erkennt geänderte Images, Compose-Einstellungen
und Richtlinien. Ein veränderter oder noch nicht integrierter Container wird erst
nach ausdrücklichem Neubau ersetzt:

```sh
# Im Host-Terminal, beendet die IDE- und tmux-Sitzungen dieses Containers:
make stop
make recreate
```

Der alte Container muss vor `recreate` gestoppt sein. Das Werkzeug entfernt ihn
ohne Force und ohne Volume-Löschung; Änderungen ausschließlich in seiner
beschreibbaren Root-Schicht gehen dabei wie beim normalen Container-Neubau verloren.
Ein privater Inspect wird zuvor unter `.local/dev-container/previous-inspect.json`
gesichert, die neue Anfrage liegt unter `.local/dev-container/request.json`.
Zusätzlich hält `.local/dev-container/replacement.json` die ursprüngliche Volume-
Zuordnung über Fehler und Prozessabbrüche hinweg fest. Ein erneutes `make up`
setzt den begonnenen Austausch fort, ohne diese Zuordnung durch die zwischenzeitliche
Vorlage zu überschreiben. Erst nach erfolgreicher Laufzeitprüfung wird dieser
Wiederaufnahmestand entfernt. Er ist keine historische Sicherung und darf während
eines ausstehenden Austauschs nicht gelöscht werden. Fehlt ein benötigtes Volume,
bricht der Start ab, statt es leer neu anzulegen.
Die Dateien haben Modus 0600 und können Geheimnisse enthalten; nicht veröffentlichen.
Ein Prozesslock verhindert parallele Erstellungsversuche dieses Projekts.
Anonyme Volumes werden bei unverändertem Ziel wiederverwendet; explizit neu
konfigurierte benannte Volumes werden respektiert. Keine veralteten Image-IDs
aus früheren Projekten oder Testläufen übernehmen.

### VS Code

Das Projekt lokal öffnen und **Dev Containers: Reopen in Container** ausführen.
`initializeCommand` ruft auf dem Host `make up` auf. Docker-Zugriff über den
Socket-Proxy ist standardmäßig enthalten. Zum Neuerstellen auf dem Host
`make stop; make recreate` verwenden. VS Code verbindet sich mit
dem laufenden Compose-Service. Erweiterungen und Einstellungen bleiben in
`.devcontainer/devcontainer.json`. `postStartCommand` prüft die Sandbox erneut.
Die Wiederverwendung eines bereits laufenden Services entspricht dem
[Devcontainer-CLI-Ablauf](https://github.com/devcontainers/cli/blob/main/src/spec-node/dockerCompose.ts).

Kommentare und abschließende Kommas in `devcontainer.json` werden unterstützt.
Die Make-Ziele verwenden denselben Parser. Die Template-Initialisierung erhält eine
bestehende `.env` und benennt keine Services oder Dateien um.
`dockerComposeFile` kann eine Datei oder eine geordnete Liste relativer/absoluter
Dateipfade enthalten. Build, Start, Stop, Konfigurationsprüfung, Shell und `down`
verwenden dieselbe Liste. Pfadvariablen wie `${localWorkspaceFolder}` werden in
diesem Feld ausdrücklich abgelehnt; relative Pfade sind relativ zu `.devcontainer/`.
`DOCKER_CMD='docker --context name'` beziehungsweise `docker --host unix:///…`
werden als Argumentliste ausgeführt. Die Engine-Anfrage verwendet denselben
Kontext/Host; SSH-/TCP-Endpunkte bleiben ausgeschlossen. Es wird keine Shell
zur Auswertung des Docker-Kommandos verwendet.

**Einschränkung:** Der native VS-Code-Befehl **Rebuild Container** kann den vom
Initialisierungsschritt vorbereiteten Container anschließend entfernen und einen
neuen mit Docker-Defaults erstellen. Die Post-Start-Prüfung meldet diesen Zustand.
Für einen unterstützten Neubau auf dem Host `make stop; make recreate` ausführen
und danach wieder **Reopen in Container**. Direkte `docker compose up`-Aufrufe
ersetzen den Engine-Start nicht. Änderungen an Devcontainer-Features, zusätzlichen
VS-Code-Mounts oder `runServices` werden nicht in die Engine-Anfrage übernommen;
erforderliche Dienste, Mounts und Laufzeitoptionen in Compose beschreiben.

### Migration vom separaten Testcontainer

Falls der alte Testcontainer läuft, auf dem Host `docker stop <projekt>-sandbox`
ausführen. Danach `make stop; make recreate` und **Reopen in Container** verwenden.
Parallelbetrieb wird wegen des gemeinsamen Home-Volumes abgelehnt. Der Testcontainer
wird nicht automatisch gelöscht; Anmeldungen und Dotfiles im regulären Home bleiben.

### Verifikation der Integration

Der neue Startweg wurde auf dem vorhandenen Docker-Host mit einem frisch
initialisierten, eindeutig benannten Testprojekt tatsächlich ausgeführt:
Engine-Erstellung, Erhalt der Compose-Servicezuordnung, Wiederverwendung derselben
Container-ID, Stop/Start, ausdrücklicher Neubau mit neuer ID und alle 13
Sandbox-Smoke-Prüfungen bestanden. Das vollständige Dockerfile wurde dafür neu
gebaut. Der Testservice lief mit UID/GID 1000, `CapDrop=ALL`, Netzwerk `none`,
1 CPU, 1 GiB RAM und 256 Prozessen; keine Host-Mounts, Geräte, Ports oder
Provideraufrufe. Die Testcontainer wurden entfernt.

Die Exec-Prüfungen verwendeten im Live-Test abgekoppelte Prozesse und das Auslesen
von Ergebnisdatei und Exitcode: Die Streaming-Verbindung über den bestehenden
Socket-Proxy des laufenden Entwicklungscontainers verlor Ausgaben vorzeitig.
Der produktive Startweg läuft auf dem Host und verwendet dessen lokalen Docker-
Socket. Dieser Proxy wurde im Rahmen der Integration nicht verändert.

Automatisierte Tests prüfen zusätzlich Konfigurationsänderungen, Verweigerung
fremder/laufender Container, Migration, Volume-Erhalt und Abbruch bei fehlender,
ungültiger oder zeitlich überschrittener Laufzeitbestätigung. Die tatsächliche
VS-Code-Oberfläche, der neue Startweg mit dem vollständigen Workspace-/Socket-Mount
und ein echter delegierter Modellauftrag wurden noch nicht ausgeführt.
Die bereits separat bestandene vollständige Sandbox-Prüfung ersetzt diese
abschließende Prüfung des integrierten Host-/IDE-Ablaufs nicht.

Nach den Reviewkorrekturen wurde der Live-Test zusätzlich mit JSONC und einer
zweiten Compose-Datei ausgeführt. Eine Änderung der Datenbankumgebung führte
tatsächlich zur Neuerstellung des Datenbankcontainers. Ein absichtlich nach
Entfernung des alten Entwicklungscontainers ausgelöster Erstellungsfehler wurde
mit `up` wiederaufgenommen: Eine zuvor geschriebene Datei im anonymen Home-Volume
blieb erhalten. Danach bestanden erneut alle 13 Sandbox-Smoke-Prüfungen.
Docker-Kontextauswahl und sämtliche Make-Compose-Aktionen sind durch zusätzliche
Regressionstests abgesichert; `check-host` und `config` wurden mit
`DOCKER_CMD='docker --context default'` tatsächlich aufgerufen.

Die nachfolgende Sidecar-Korrektur wurde ebenfalls isoliert mit Docker geprüft:
Ein Service mit `network_mode: service:<dev>` startete nach der Engine-Erstellung,
blieb bei Wiederverwendung erhalten und verwies nach dem Austausch auf die neue
Container-ID. Fehlerwiederaufnahme und Home-Daten blieben erhalten; alle 13
Sandbox-Smoke-Prüfungen bestanden. Regressionstests rufen außerdem die Make-Ziele
einschließlich `ensure-env` mit JSONC, alternativen Compose-Dateien und eigenen
Service-Namen auf.

## Historische Prüfungen und manuelle Wege

Die folgenden Entwürfe, Prüfungen und manuellen Befehle beschreiben den jeweiligen
damaligen Stand. Für neue Projekte gilt der [reguläre Make-Start](#regulärer-template-start);
allgemeine Bedienung und Datenpersistenz stehen unter [Verwendung](../../template/README.md)
und [Persistentes Home](../../template/README.md).

## Quellen und Umfang

Basis: Moby Profiles, Commit `4b8214fc4971e06172938a1f1554ccff6647ee80`.
Originaldateien und Apache-2.0-Lizenz liegen unter `upstream/`.
[Seccomp](https://github.com/moby/profiles/blob/4b8214fc4971e06172938a1f1554ccff6647ee80/seccomp/default.json),
[AppArmor](https://github.com/moby/profiles/blob/4b8214fc4971e06172938a1f1554ccff6647ee80/apparmor/template.go).
Dies ist ein expliziter Basisstand, kein behaupteter Export des installierten
Docker-29.1.2-Profils. Neue Docker-Versionen können zusätzliche Schutzregeln enthalten;
vor Updates die Basis erneut vergleichen. `prepare.py` erzeugt die Profile offline.

Seccomp behält die Standardaktion ERRNO und alle Basisregeln bei. Ergänzungen nur
für amd64: clone mit zwingendem NEWUSER und begrenzten Flagbits; unshare nur NEWUSER
oder NEWPID; mount, umount2 und pivot_root. Keine zusätzlichen Container-Capabilities,
kein allgemeines clone3/setns/bpf/ptrace-Allow. Seccomp kann Pfade und Namespacebesitz
nicht prüfen: Mountrechte werden zusätzlich durch AppArmor und die Kernelrechte
begrenzt. Die syscall-Freigaben gelten auch für andere Containerprozesse.

AppArmor behält die Basisverbote für proc/sys, sysfs und gefährliche Socketfamilien.
ABI 4 macht `userns,` wirksam; Unix-Sockets werden ausdrücklich erlaubt, da die
ABI-3-Netzwerkregel dafür nicht mehr genügt. Die Mount-Verbotsregel wird durch
explizite Regeln für Bind-/Remount-/Propagation-Operationen und die von Bubblewrap
benutzten tmpfs/proc/devpts-Ziele ersetzt. Bind-Mount-Ziele sind wegen frei wählbarer
Workspacepfade breit; die Quelldaten begrenzen weiter die Kernelrechte und die
Runner-Mountkonfiguration. `rprivate` gilt für `/oldroot/` nach dem ersten
`pivot_root`. Bind-Remounts berücksichtigen übernommene `relatime`-, `noatime`-
und `nodiratime`-Flags. `pivot_root` ist für die Aufbauphase freigegeben.
Für die exakten Mount-Regeln werden außerdem Varianten mit `silent` erzeugt:
Bubblewrap setzt `MS_SILENT`, das AppArmor beim Optionsvergleich berücksichtigt.

Basis des Mountentwurfs: [Bubblewrap 0.12.0](https://github.com/containers/bubblewrap/blob/v0.12.0/bubblewrap.c).
Andere Versionen/Mountflags können zusätzliche, gezielt zu prüfende Regeln erfordern.
Docker-Maskierungen von procfs bleiben erhalten. Falls diese frisches procfs verhindern,
ist das ein weiterer Blocker; keine automatische systempaths=unconfined-Option.

## Prüfung ohne Aktivierung

```sh
python3 infra/security/prepare.py
python3 -m unittest discover -s tests -p test_security_profiles.py -v
# Auf einem Host mit AppArmor-Parser, ohne Kernel-Laden/Cache-Schreiben:
apparmor_parser --skip-kernel-load --skip-cache infra/security/apparmor.profile
```

## Nach ausdrücklicher Freigabe: Hostinstallation und einzelner Smoke

Die folgenden historischen Befehle sind **nur Vorschläge zur Prüfung und Freigabe**.
Sie wurden in dieser Form nicht ausgeführt. Die ersten beiden installieren/laden ein neues Hostprofil;
bestehende Profile unter demselben Namen vorher prüfen, nicht blind ersetzen.
Keine Änderung an docker-default, globalen Sysctls oder Daemonkonfiguration.

```sh
sudo install -m 0644 infra/security/apparmor.profile /etc/apparmor.d/devenv-agent-delivery-v1
sudo apparmor_parser -r /etc/apparmor.d/devenv-agent-delivery-v1
# Ein isolierter Testcontainer: keine Host-Mounts, Geräte, Ports oder Credentials.
docker run --rm --network none --cap-drop ALL \
  --security-opt apparmor=devenv-agent-delivery-v1 \
  --security-opt seccomp=infra/security/seccomp.json \
  --entrypoint python3 devenv-template:agent-delivery-sandbox-check \
  /opt/agent-tools/sandbox-smoke.py
```

Das Testimage muss den aktuellen Runner und Smoke enthalten. Der Test prüft
Schreibgrenzen und Netzwerksperren sowie Headless-Hilfe, ohne Modellinferenz.
Die Netzwerksperre wird gegen einen im äußeren Container erreichbaren lokalen
TCP-Listener geprüft, auch wenn Docker mit `--network none` startet.
Scheitert er, Auditmeldungen für **dieses** Profil sammeln und nur belegte fehlende
Operationen prüfen. Keine pauschalen Rechte nachreichen.

## Optionaler Compose-Einsatz erst nach bestandenem Smoke und Freigabe

Auf dem Host ausführen, auf dem Compose die Seccomp-Datei lesen kann:

```sh
mkdir -p .local
python3 infra/security/prepare.py --compose . > .local/agent-delivery-sandbox.compose.json
docker compose -f docker-compose.yml -f .local/agent-delivery-sandbox.compose.json config --quiet
# Dieser Schritt erstellt den Entwicklungscontainer neu und braucht eigene Freigabe:
docker compose -f docker-compose.yml -f .local/agent-delivery-sandbox.compose.json up -d
```

Der Generator übernimmt den aktuellen Servicenamen nach `make init`. Er verweigert
mehrdeutige Mehrservice-Konfigurationen und ändert die Basisdatei nicht.
Bestehende Home-Volumes bleiben eingebunden. Der vorhandene Docker-Socketzugriff
bleibt eine weitreichende Berechtigung des Entwicklungsbenutzers; diese Profile
stellen dafür keine zusätzliche Isolation her.

Rückkehr: nach Freigabe mit ausschließlich der Basis-Compose-Datei neu erstellen.
Erst wenn keine Container das neue AppArmor-Profil mehr verwenden, kann es gezielt
mit `sudo apparmor_parser -R /etc/apparmor.d/devenv-agent-delivery-v1` entladen werden.
Kein automatisches Löschen, Entladen oder Rollbackskript.

## Durchgeführte Vorprüfung

- Neun Tests für Erhaltung der Basisregeln, begrenzte Namespaceflags,
  Mountregeln, Netzwerkgegenprobe und Compose-Generator erfolgreich.
- AppArmor-Parser 4.1.0 im separaten Image-Build: Syntax/Kompilierung mit
  `--skip-kernel-load --skip-cache` erfolgreich, kein Kernelprofil geladen.
- Compose-Konfigurationsmerge akzeptiert beide Profile, keine cap_add-Einträge,
  privileged bleibt false. Kein Container mit dem Override gestartet.
- Quellenprüfsummen: `upstream/SOURCES.json`. Die aktuelle Prüfung erfolgte auf
  Linux x86_64; andere Architekturen sind nicht freigegeben.

## Freigegebene Hostprüfung am 25. Oktober 2026

Das Profil wurde nach ausdrücklicher Freigabe auf dem Testhost installiert und
mit dem ebenfalls freigegebenen Hilfscontainer geladen. Der Hoststand entspricht
der generierten Datei einschließlich `silent`; SHA-256:
`a7fc39932a4da60252f8fc7234b1d3d14c59c7ea923c281ac06c4f6773550e93`.
Die Basis-Compose-Datei wurde nicht umgestellt.

Der reale Smoke mit AppArmor im Modus `enforce`, dem Seccomp-Profil,
`--cap-drop ALL` und `--network none` bleibt BLOCKED (Exitcode 4): beide
Produktionsvarianten scheitern mit `Can't mount proc on /proc: Operation not permitted`.
Namespace-Erstellung und der zuvor gesperrte `rslave`-Aufruf funktionieren nun.
Die zugehörigen Hostmeldungen um 14:47:45 bestätigen zweimal
`VFS: Mount too revealing`. Damit ist die verbleibende Ablehnung dem VFS-Schutz
zugeordnet. Im Testcontainer verdecken zusätzliche Mounts unter anderem
`/proc/kcore` und `/proc/keys`; weitere procfs-Pfade sind schreibgeschützt.
Der Kernel verweigert in einer untergeordneten User-Namespace einen neuen
procfs-Mount, der diese eingeschränkte Sicht erweitern würde
([Linux 7.0, mount_too_revealing/mnt_already_visible](https://github.com/torvalds/linux/blob/v7.0/fs/namespace.c)).
### Separat freigegebener procfs-Vergleichstest

Nach ausdrücklicher Freigabe wurde ausschließlich für den isolierten Testcontainer
die Docker-API-Konfiguration angepasst: `HostConfig.MaskedPaths` enthält weiterhin
alle vom Daemon ermittelten `/sys`-Maskierungen, aber keine `/proc`-Pfade;
`HostConfig.ReadonlyPaths` ist leer (die Standardliste bestand nur aus procfs-Pfaden).
Das erweitert die zugängliche procfs-Sicht und ist eine zusätzliche Sicherheitsausnahme.
AppArmor und Seccomp bleiben aktiv, UID/GID sind 1000, `CapDrop` ist `ALL`,
Netzwerk ist `none`, Ressourcen sind 1 CPU, 1 GiB RAM und 256 Prozesse.
Keine Host-Mounts, Geräte oder Ports. Der Testcontainer wurde danach entfernt.

Dadurch wurde ein weiterer Runnerfehler sichtbar: `/delivery-home` konnte auf
dem bereits schreibgeschützten Root-Dateisystem nicht angelegt werden.
Das private Home wird jetzt unter dem privaten tmpfs `/tmp/delivery-home` eingebunden.
Der Smoke prüft dessen Schreibbarkeit und den Erhalt der Datei im vorgesehenen Home.
Die Codex-Schema- und DSH-Patchargumente verwenden denselben privaten Home-Pfad.
Für ausgeschlossene `node_modules` legt der Runner vor dem schreibgeschützten
Source-Mount einen leeren Mountpunkt in der Arbeitskopie an. Die eingebundenen
Abhängigkeiten bleiben auch für Implementierer und Checks schreibgeschützt;
Symlinks oder Dateien als Mountpunkt werden abgelehnt. Der Smoke prüft diese
Abhängigkeiten und liest die tatsächlich vom Adapter erzeugten Schema-/Patchpfade,
ohne Modellaufrufe auszuführen.


Ergebnis mit dem aktualisierten Runner: **PASSED, Exitcode 0, alle 13 Smoke-Prüfungen
bestanden**, einschließlich Schreibgrenzen, Netzwerksperre, Originalerhalt und echter
Headless-Hilfe von Codex, Claude Code und DSH. Keine Modellinferenz.
Testimage: `devenv-template:procfs-smoke-fix`, ID
`sha256:f6ff1e9a99219aa9fb05297e98ae9fefa1ea8bb381446e61054b7ce2f11f1e2f`.
Zusätzlich: 67 Unit-/Integrationstests, davon 66 bestanden und ein Sandbox-Test
unter den unveränderten Beschränkungen des aktuellen Entwicklungscontainers übersprungen.

Die Basis-Compose-Konfiguration und das erzeugte Compose-Profil-Override enthalten diese
procfs-Ausnahme nicht und bleiben deshalb für diesen Runner BLOCKED. Eine dauerhafte
Übernahme der Ausnahme ist durch den Vergleichstest nicht autorisiert. Das geladene
Hostprofil allein ist kein Nachweis einer funktionsfähigen Sandbox im Entwicklungscontainer.

## Wiederverwendbare Engine-Konfiguration für die procfs-Ausnahme

`prepare.py --engine-host-config` erzeugt jetzt offline ein Docker-Engine-
`HostConfig`-Fragment für die getestete Ausnahme. Als Eingabe dient ein gespeicherter
`docker inspect` eines einzelnen Standardcontainers desselben Daemons. Beide
Pfadlisten müssen vorhanden und befüllt sein. Fehlende Defaults oder bereits mit
`systempaths` veränderte Eingaben werden abgelehnt. Ein Container muss für die
Erfassung seiner Konfiguration nicht gestartet werden.

```sh
docker inspect STANDARD_CONTAINER > .local/standard-container-inspect.json
python3 infra/security/prepare.py \
  --engine-host-config .local/standard-container-inspect.json \
  > .local/agent-delivery-host-config.json
```

Der Generator entfernt nur Einträge unter `/proc/` aus `MaskedPaths` und
`ReadonlyPaths`. Alle anderen Pfade werden unverändert übernommen. Er setzt die
benannten AppArmor-/Seccomp-Profile und erhält sonstige vorhandene `SecurityOpt`-
Einträge. Das Seccomp-Profil wird für die Engine als JSON-Inhalt eingebettet;
die Engine erwartet dort keinen lokalen Dateinamen. Die Eingabedatei bleibt
unverändert; der Generator führt keine Docker-Aufrufe aus.

Das Fragment enthält ausschließlich diese drei Sicherheitsfelder und ist keine
vollständige Container-Erstellungsanfrage. Vor einer dauerhaften Nutzung muss es
in die `HostConfig` einer geprüften Engine-Erstellungsanfrage integriert werden;
Image, Workspace-/Home-Mounts, Socket, Netzwerk und Lebenszyklus benötigen weiter
eine eigene vollständige Konfiguration. Es wird kein Compose-Container nachträglich
verändert. Nach Docker-Updates die Defaults vom selben Daemon neu erfassen.

Compose hat keine entsprechenden `MaskedPaths`-/`ReadonlyPaths`-Servicefelder
([Service-Referenz](https://docs.docker.com/reference/compose-file/services/)).
Die pauschale Docker-Option `systempaths=unconfined` entfernt die Standardlisten
vollständig und bildet die hier getestete Ausnahme mit erhaltenen `/sys`-
Maskierungen nicht ab. Das bestehende `--compose` bleibt daher ein reines
Profil-Override ohne procfs-Ausnahme.

Geprüft: elf Profil-/Generatortests erfolgreich. Das aus einem frischen, nicht
gestarteten Standardcontainer erzeugte Fragment stimmt in beiden Pfadlisten und
den AppArmor-/Seccomp-Einstellungen mit der erfolgreichen Smoke-Konfiguration
überein. Die lokale Ausgabe liegt unter `.local/agent-delivery/engine-host-config.json`.
Eine dauerhafte Containerumstellung wurde nicht vorgenommen.

## Vollständige Engine-Erstellung und Lebenszyklus

### Veraltete lokale Image-ID

Eine gespeicherte Anfrage ist an ein konkretes lokales Image gebunden. Nach
Image-Bereinigung oder Container-Neubau kann `No such image: sha256:…` auftreten.
Dann die Anfrage aus dem aktuellen, mit dem gewünschten Image neu gebauten
Standardcontainer erzeugen, statt eine historische Image-ID zu übernehmen:

```sh
(
  set -eu
  umask 077
  mkdir -p .local/agent-delivery
  task_tmp=$(mktemp -d .local/agent-delivery/request.XXXXXX)
  trap 'rm -rf "$task_tmp"' EXIT
  docker inspect devenv-template > "$task_tmp/inspect.json"
  python3 infra/security/prepare.py --engine-create-request "$task_tmp/inspect.json" \
    > "$task_tmp/request.json"
  mv "$task_tmp/request.json" .local/agent-delivery/development-engine-request.json
)
```

Danach `create` erneut ausführen und nur bei Erfolg mit dem Wechsel fortfahren.
Die nachfolgenden historischen Image-IDs dokumentieren frühere Prüfungen;
sie sind keine dauerhaft verfügbare Installationsquelle.

`--engine-create-request INSPECT_JSON` übernimmt zusätzlich die vollständige
`Config`, `HostConfig` und die konfigurierten Netzwerkendpunkte aus einem
Container-Inspect. Das Image wird auf dessen tatsächliche Image-ID fixiert.
Workspace-Binds, Home-Volumes, Socket, Init, Ports, Ressourcen und Umgebung
werden übernommen; anonyme Volumes werden über ihre aufgelösten Namen gebunden.
Automatisch vergebene IP-Adressen werden nicht kopiert, ausdrücklich konfigurierte
IPAM-Einstellungen und Netzwerk-Aliase hingegen schon. Die vorhandenen Netzwerke
und Volumes müssen auf demselben Daemon weiter existieren. `VolumesFrom` wird
wegen seiner impliziten Abhängigkeiten abgelehnt.

Die neue Instanz wird separat verwaltet: Compose-Verwaltungslabels werden entfernt
und durch `devenv.agent-delivery.engine=v1` ergänzt. `AutoRemove` wird deaktiviert,
damit Status und Stop/Start funktionieren. Alle übrigen Labels bleiben erhalten.
Ein neuer Name wird erst beim ausdrücklichen `create` angegeben. Der Generator
führt weiterhin keine Docker-Aufrufe aus.

```sh
umask 077
docker inspect STANDARD_DEVELOPMENT_CONTAINER > .local/development-inspect.json
python3 infra/security/prepare.py \
  --engine-create-request .local/development-inspect.json \
  > .local/development-engine-request.json
```

Inspect und Anfrage enthalten die Containerumgebung und damit möglicherweise
Zugangsdaten. Nur lokal mit Modus 0600 aufbewahren, nicht committen oder als
vollständige Diagnoseausgabe veröffentlichen. Für den aktuellen Entwicklungscontainer
wurde `.local/agent-delivery/development-engine-request.json` so erzeugt und auf
unveränderte Mounts, Umgebung, Entrypoint und Command geprüft.

`engine-container.py` bietet die expliziten Aktionen `create`, `start`, `status`,
`stop` und `remove`. Er unterstützt lokale Unix-Socket-Daemons einschließlich
Docker-Kontextwahl. `create` verlangt ein lokal vorhandenes, per ID fixiertes
Image und scheitert bei belegten Namen. Alle weiteren Aktionen verlangen das
Verwaltungslabel; `remove` verwendet kein Force und löscht keine Volumes.

Die folgenden historischen Aktivierungsschritte waren vorbereitet und wurden **nicht ausgeführt**:

```sh
python3 infra/security/engine-container.py create devenv-template-sandbox \
  --request .local/agent-delivery/development-engine-request.json
python3 infra/security/engine-container.py start devenv-template-sandbox
python3 infra/security/engine-container.py status devenv-template-sandbox
# Später nach Freigabe:
python3 infra/security/engine-container.py stop devenv-template-sandbox
python3 infra/security/engine-container.py remove devenv-template-sandbox
```

Vor Aktivierung die gesamte Anfrage prüfen, insbesondere Imageversion, Mounts,
Ports, Netzwerk-Aliase und gemeinsam verwendetes Home. Der Generator aktualisiert
das Image nicht; es muss bereits den korrigierten Runner und die Harnesses enthalten.
Den bisherigen Container vor dem Wechsel kontrolliert stoppen: gemeinsame Aliase,
Ports, statische Adressen und parallele Home-Nutzung können kollidieren.
Der Stop des Entwicklungscontainers beendet auch dessen IDE-Sitzung und gehört
deshalb in einen ausdrücklich freigegebenen Wechsel vom Host-Terminal aus.
Die neue Instanz wird anschließend mit diesem Werkzeug verwaltet, nicht mit
`docker compose up/down`. Zur Rückkehr die neue Instanz stoppen und die bisherige
Instanz wieder starten; Volumes bleiben erhalten.

Geprüft: 72 Tests, davon 71 bestanden und ein Sandbox-Test unter den Beschränkungen
des laufenden Entwicklungscontainers übersprungen. Zusätzlich wurden die Anfrage
gegen einen echten Inspect abgeglichen und die Konflikt-/Eigentumsprüfungen mit
simulierten Engine-Antworten getestet. Ein echter Start dieses vollständigen
Entwicklungscontainers steht aus; der erfolgreiche isolierte Smoke ersetzt ihn nicht.

## Integrationsstand am 26. Oktober 2026

Das vollständige `infra/Dockerfile` wurde als `devenv-template:delivery-ready`
gebaut, Image-ID
`sha256:635418341a2eb381660b4a24dd021e6dd74af68f52c44ade2e838f989c25d6ef`.
Die drei Versions-/Headless-Help-Prüfungen im Build bestanden. Mit diesem Image
wurde der separat freigegebene isolierte procfs-Smoke wiederholt: alle 13
Prüfungen bestanden, Exitcode 0; der Testcontainer wurde entfernt.
Die Testsuite umfasst jetzt 73 Tests: 72 bestanden, ein Sandbox-Test im laufenden
Standardcontainer übersprungen. Die Gateway-Prioritäten werden übernommen.

Die lokale Datei `.local/agent-delivery/development-engine-request.json` wurde
aus einem frischen Inspect des laufenden Entwicklungscontainers neu erzeugt
und ausdrücklich auf diese neue Image-ID gesetzt (Modus 0600). Dadurch bleibt
die Umgebung einschließlich der Mounts erhalten und das neue Image wird verwendet.
Die Datei enthält möglicherweise Geheimnisse und bleibt lokal.
Build-, Test- und Smoke-Protokolle liegen ebenfalls unter `.local/agent-delivery/`.

Der damals geplante dauerhafte Wechsel benötigte eine eigene Freigabe. Vom Host-Terminal
im Projektverzeichnis aus sind danach diese Befehle vorgesehen; der erste beendet
die bisherige IDE-Sitzung:

```sh
docker stop devenv-template
python3 infra/security/engine-container.py create devenv-template-sandbox \
  --request .local/agent-delivery/development-engine-request.json
python3 infra/security/engine-container.py start devenv-template-sandbox
docker exec devenv-template-sandbox python3 /opt/agent-tools/sandbox-smoke.py
```

Bei Fehlern den neuen Container, sofern gestartet, mit dem Lifecycle-Werkzeug
stoppen und `docker start devenv-template` ausführen. Den alten Container und die
Volumes für diesen Rückweg erhalten. In VS Code anschließend an den laufenden
neuen Container anhängen; die bestehende Compose-Devcontainer-Konfiguration startet
weiterhin den bisherigen Service. Ein echter delegierter Modellauftrag mit der
gewählten Providerkonfiguration steht nach dem Wechsel noch aus.


### Prüf-Executor für Infrastrukturtests

Die lokale `agent-delivery`-Check-Sandbox hat absichtlich weder Host-Sockets noch
Netzwerk. Für Prüfungen, die einen separaten Docker-/CI-Teststack steuern müssen,
unterstützt der Runner einen optionalen, lokal bestätigten Prüf-Broker mit
hashgebundenem externem Einstiegspunkt und aufruf-/snapshotgebundenem Ergebnisbeleg.
Die Worker-Sandbox bleibt unverändert. Ein Broker ist vertrauenswürdiger Hostcode;
seine Installation, Abhängigkeiten, isolierte Ausführungsumgebung und konkrete
Projektintegration werden separat verwaltet und geprüft. Sie sind weder durch eine
Teamkonfiguration noch durch die bloße Broker-Unterstützung im Template freigegeben.
Der Standard ist weiterhin ausschließlich die lokale Sandbox. Protokoll und
Sicherheitsgrenzen: [Runner-Hilfe](../../template/.agents/skills/delegate-change/references/help.md#infrastrukturprüfungen-über-einen-broker).


## Quelle: `docs/template-boundary.md`

# Vorlagengrenze: Inventar und Verifikation

## Zuständigkeiten

| Bereich | Zuständigkeit und Auslieferung |
| --- | --- |
| `openspec/`, `tests/`, `requirements-dev.txt`, `copier.yml`, `tools/` | Nur Template-Entwicklung und Releasewerkzeuge; nicht ausgeliefert. |
| `.agent-delivery/`, `.local/`, `.env`, `.venv`, `node_modules` | Entwicklungs-/Laufdaten und lokale Freigaben; nicht ausgeliefert. |
| Root `AGENTS.md`, `.devcontainer/`, `.github/`, `.opencode/`, `.claude/` | Entwicklungsrichtlinien und Integrationen; nicht als Ganzes kopiert. |
| Root `.agents/skills/openspec-*`, `.openspec-target` | Entwicklungswerkzeuge; Projekte richten OpenSpec später eigenständig ein. |
| Root `Makefile`, `docker-compose.yml`, `infra/` | Reguläre Entwicklungsadapter: Make-Include, Compose-extends und Python-/Shell-Weiterleitungen auf kanonische Laufzeitquellen. Workspace bleibt Root. |
| Root `.env.example`, `.dockerignore`, `.gitignore`, `.gitattributes`, `opencode.json`, `README.md` | Entwicklungsbesitz; explizit ausgewählte neutrale Vorlagendateien separat unter template/. |
| `template/infra/`, Basis-Compose, `Makefile` | Zentral gepflegte Auslieferung. |
| `template/project/`, `.devcontainer/`, `.env.example`, `AGENTS.md` | Ausgelieferter Projektbesitz; projektspezifisch anpassbar, ohne zentrale Quellen zu ändern. |
| `template/.agents/skills/{commit,delegate-change,provision-vm,template-update}` | Ausgewählte generische Laufzeit-Skills; kanonisch hier. Root-Skillanweisungen bleiben Entwicklungswerkzeuge; ihre Python-Einstiege sind reguläre Adapter. Tests und Image-Build verwenden die ausgelieferten Quellen. Keine Projekt-Delivery-Konfiguration wird kopiert. |
| `template/.claude/skills/delegate-change/SKILL.md` | Regulärer Provider-Einstieg mit relativem Verweis auf `../../../.agents/skills/delegate-change/SKILL.md` innerhalb der Vorlage. |

Weitere Root-Provider-Skills/Commands bleiben Entwicklungsdateien. `.opencode/node_modules`
und `infra/agent-tools/node_modules` sind vorhandene ignorierte Entwicklungsabhängigkeiten;
sie wurden erhalten und liegen außerhalb template/. Der bereits vorhandene Root-Symlink
`.claude/skills/delegate-change` bleibt unverändert. Es entstehen keine neuen Symlinks.
Root-Python-Adapter führen die kanonischen Module aus, Root-Shell-Adapter leiten mit
`exec sh` weiter. Der Root-dev-container-Adapter übergibt den Entwicklungsroot ausdrücklich;
die kanonische Implementierung lädt Laufzeitmodule aus ihrem eigenen Verzeichnis.
Der Root-Delivery-Paketadapter setzt den Importsuchpfad ausschließlich auf
`template/.agents/skills/delegate-change/scripts/delivery`; am Root bleiben keine
parallelen Laufzeitmodule. Dadurch stammen auch Schemas, Prompts und Standardwerte
aus dem kanonischen Skill. Git-Projekt und Projektkonfiguration werden weiterhin
aus dem aufrufenden Arbeitsverzeichnis ermittelt. Der VM-Adapter übergibt dagegen
den Entwicklungsroot als `PROJECT_ROOT`: `.env` und `.local/vms/` bleiben am Root,
auch beim Aufruf aus einem fremden Verzeichnis. In einer ausgelieferten Kopie
ermittelt die kanonische VM-Implementierung ihren Projektroot selbst.
Root-Compose erbt den kanonischen Dienst mit `extends` und überschreibt Build-Kontext
und Workspace-Bind. Das Root-Makefile inkludiert `template/infra/devenv.mk`.
Nicht ausführbare Profildaten, Upstream-Quellen und Dockerfile liegen ausschließlich
unter template/; die Root-Sicherheitsanleitung verweist auf diese Pfade.
Der rein entwicklungsbezogene Skill-Bericht
`.agents/skills/delegate-change/references/acceptance-verification-retention.md`
bleibt ausschließlich am Root: Er enthält alte Run- und Reviewnachweise sowie
Links auf nicht ausgelieferte Tests und ist keine Laufzeitreferenz des Skills.
Alle übrigen lokalen Markdown-Verweise werden in der isolierten Kopie auf
vorhandene Ziele innerhalb des Projekts geprüft.
Root-AGENTS.md, Delivery-Steuerung und OpenSpec bleiben unverändert. Der Root-
`template-update`-Einstieg verweist auf den kanonischen ausgelieferten Skill;
sein lesendes Prüfwerkzeug ist ein regulärer Python-Adapter ohne Symlink.

## Docker-COPY und externe Voraussetzungen

Root-Compose baut mit Kontext `./template`, Projekt-Compose mit `.`;
jeweils Dockerfile `infra/Dockerfile`. Sämtliche lokalen COPY-Quellen:

| Quelle im Build-Kontext | Ziel |
| --- | --- |
| `infra/agent-tools/smoke.py`, `infra/agent-tools/sandbox-smoke.py` | `/opt/agent-tools/` |
| `infra/security/runtime-check.py` | `/opt/agent-tools/runtime-check.py` |
| `.agents/skills/delegate-change` | `/opt/agent-delivery/skill` |
| `project/packages.txt` | `/tmp/project-packages.txt` |
| `infra/entrypoint.sh` | `/usr/local/bin/dev-entrypoint` |
| `infra/docker-session.sh` | `/usr/local/libexec/docker-session` |

Die beiden `COPY --from=node` beziehen `/usr/local/bin/node` und
`/usr/local/lib/node_modules` aus der externen Stufe `node:24-bookworm-slim`.
Weitere externe Voraussetzungen: verfügbares CORE_IMAGE mit Debian/Nicht-root-
Benutzer, Debian-/Docker-Paketquellen und npm beim Build; Host Python 3, Make,
Compose >=2.24, Linux x86_64/AppArmor ABI 4 beim Start. Kein COPY benötigt Root-
Entwicklungsdaten. Der Image-Link `/usr/local/bin/agent-delivery` verweist auf
`/opt/agent-delivery/skill/scripts/agent-delivery`; npm/npx auf die kopierte Node-Stufe.

## Vollständiges Auslieferungsinventar

`Z` = zentral gepflegt; `P` = projektbesessen; Provider-Einstiege sind reguläre Dateien.
Interpreter-Caches sind ignorierte lokale Laufdaten, kein Vorlageninhalt.

Ergänzung für die [versionierte Generierung](../development.md):
`template/.copier-answers.yml.jinja` erzeugt die projektbesessene
`.copier-answers.yml` mit Quelladresse, Ref, Commit und Antworten.
`template/.env.example.jinja` bindet die kanonische Klartextdatei ein und setzt
den gewählten Projektnamen. Beide Jinja-Dateien sind zentral gepflegte
Generatorinputs; im ausgelieferten Dateibaum stehen stattdessen die gerenderten
Dateien ohne `.jinja`-Suffix. Die bisherigen isolierten Kopiertests prüfen
weiterhin die direkt kopierbaren Laufzeitquellen; die Copier-Integrationstests
prüfen zusätzlich den tatsächlich ausgelieferten Renderbaum.

- `.agents/skills/commit/SKILL.md` — Z
- `.agents/skills/delegate-change/SKILL.md` — Z
- `.agents/skills/delegate-change/agents/openai.yaml` — Z
- `.agents/skills/delegate-change/config/config.schema.json` — Z
- `.agents/skills/delegate-change/config/defaults.json` — Z
- `.agents/skills/delegate-change/config/legacy.schema.json` — Z
- `.agents/skills/delegate-change/config/local.schema.json` — Z
- `.agents/skills/delegate-change/config/project.schema.json` — Z
- `.agents/skills/delegate-change/config/resources.example.json` — Z
- `.agents/skills/delegate-change/contracts/check-receipt.schema.json` — Z
- `.agents/skills/delegate-change/contracts/context-v2.schema.json` — Z
- `.agents/skills/delegate-change/contracts/decision-v2.schema.json` — Z
- `.agents/skills/delegate-change/contracts/decision.schema.json` — Z
- `.agents/skills/delegate-change/contracts/report.schema.json` — Z
- `.agents/skills/delegate-change/contracts/task.schema.json` — Z
- `.agents/skills/delegate-change/prompts/final-reviewer.md` — Z
- `.agents/skills/delegate-change/prompts/implementer.md` — Z
- `.agents/skills/delegate-change/prompts/reviewer.md` — Z
- `.agents/skills/delegate-change/prompts/specialist.md` — Z
- `.agents/skills/delegate-change/prompts/supervisor.md` — Z
- `.agents/skills/delegate-change/references/harnesses.md` — Z
- `.agents/skills/delegate-change/references/help.md` — Z
- `.agents/skills/delegate-change/references/telegram.md` — Z
- `.agents/skills/delegate-change/references/worker-protocol.md` — Z
- `.agents/skills/delegate-change/scripts/agent-delivery` — Z
- `.agents/skills/delegate-change/scripts/delivery/__init__.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/adapters.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/cli.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/config.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/context.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/contracts.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/dialog.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/evidence.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/obligations.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/outcomes.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/process.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/progress.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/recovery.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/retention.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/runner.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/sqlite_store.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/storage.py` — Z
- `.agents/skills/delegate-change/scripts/delivery/verification.py` — Z
- `.agents/skills/provision-vm/SKILL.md` — Z
- `.agents/skills/provision-vm/agents/openai.yaml` — Z
- `.agents/skills/provision-vm/scripts/provision-vm.py` — Z
- `.agents/skills/template-update/SKILL.md` — Z
- `.agents/skills/template-update/agents/openai.yaml` — Z
- `.agents/skills/template-update/references/migration.md` — Z
- `.agents/skills/template-update/scripts/check-update.py` — Z; nur lesende Prüfungen
- `.claude/skills/delegate-change/SKILL.md` — Z; Verweis auf den kanonischen Skill
- `.devcontainer/devcontainer.json` — P
- `.dockerignore` — Z
- `.env.example` — P
- `.gitignore` — P
- `AGENTS.md` — P
- `Makefile` — Z
- `README.md` — P
- `docker-compose.yml` — Z
- `infra/Dockerfile` — Z
- `infra/agent-tools/sandbox-smoke.py` — Z
- `infra/agent-tools/smoke.py` — Z
- `infra/dev-container.py` — Z
- `infra/devenv.mk` — Z
- `infra/docker-session.sh` — Z
- `infra/entrypoint.sh` — Z
- `infra/interactive_env.py` — Z
- `infra/project_config.py` — Z
- `infra/security/README.md` — Z
- `infra/security/apparmor.profile` — Z
- `infra/security/engine-container.py` — Z
- `infra/security/install-host.sh` — Z
- `infra/security/prepare.py` — Z
- `infra/security/runtime-check.py` — Z
- `infra/security/seccomp.json` — Z
- `infra/security/upstream/LICENSE` — Z
- `infra/security/upstream/SOURCES.json` — Z
- `infra/security/upstream/apparmor-template.go` — Z
- `infra/security/upstream/seccomp-default.json` — Z
- `project/interactive-env.json` — P
- `project/packages.txt` — P

## Prüfnachweis dieser Umsetzung

Der Kandidat unter `work/055c2c8d-7991-4638-9300-36416bbb0f73/source` wurde
als lesbare Vorarbeit geprüft. Wiederverwendet wurden Vorlage, Regelauflösung,
Make-Include und Bereichstests. Seine Symlink-Adapter wurden durch reguläre
Dateien ersetzt; die Vorlage enthält ebenfalls keine Symlinks. Die folgenden
Protokolle wurden für den revidierten Auftrag neu erzeugt.

- Task 1.1: vollständiges Inventar und COPY-Tabelle oben; lokale COPY-Quellen,
  externe Buildstufen und Provider-Einstiege werden isoliert geprüft.
- Task 1.2: kanonische Infrastruktur unter template/, reguläre Root-Adapter und
  bestehende Tests auf ausgelieferte Quellen umgestellt. Ein Aufruf aus fremdem
  Verzeichnis prüft den Entwicklungsroot; echtes `docker compose config` prüft
  kanonischen Build-Kontext und Root-Workspace ohne Daemonzugriff.
- Task 1.3: Projekt-bootstrap ohne Entwicklungs-Testpakete, neutrale Projektregeln,
  Paketliste, Make-Include und Compose-Dateiliste. Projektziele und zusätzliche
  Compose-Dienste werden in isolierter Kopie geprüft.
- Task 1.4: vollständige Vorlagenkopie außerhalb des Repositorys ohne Filter für
  Quelldateien; ausgeschlossen sind nur generierte Python-Caches. Prüfung auf
  fehlende COPY-Eingaben, Symlinks und unerwünschte Entwicklungsdaten.
- Tasks 2.1–2.3: gemeinsame Regelauflösung, beide Python-/Make-Einstiege,
  Standardregeln, zusätzliche Variablen, feste Werte, Deaktivierung, getrennte
  missing/empty-Regeln, Sonderzeichen und ungültige/widersprüchliche Regeln.
  Ein Docker-Ersatz beobachtet die Exec-Argumente beim ersten tmux-Aufruf und
  erneutem Attach; daraus folgt keine Änderung bestehender Prozesse.

- Task 1.5: `python3 -m unittest discover -s tests -v` ausgeführt: 463 Tests,
  22 Fehler. [Gesamtlauf](template-unittest.log). Vor Änderungen wurden
  mit demselben Befehl am unveränderten Ausgangsstand 453 Tests mit 22 Fehlern
  ausgeführt: [Baseline](template-baseline-unittest.log).
  Fehler-IDs einschließlich Unterfällen und Assertion-Meldungen sind identisch:
  [maschineller Vergleich](template-baseline-comparison.json).
  Die geerbte Rekursionssperre ist ein häufiger Auslöser; sie wurde nicht geändert.
  Auch die alten Kandidatenprotokolle bestätigen 86 erfolgreiche Bereichstests
  und genau diese 22 Gesamttestfehler. Unabhängige Fehler wurden nicht repariert.
- Abschließender gezielter Lauf: 87 Tests erfolgreich, einschließlich zusätzlichem
  Root-Compose-Adaptertest und der vorhandenen VM-Verhaltenstests:
  [Bereichstests](template-targeted.log).
- Shellsyntax für die drei kanonischen Shellskripte und ihre drei regulären
  Root-Adapter, vollständiger Inventarabgleich, Symlinkvergleich gegen HEAD,
  unveränderte Steuerungsdateien und `git diff --check` erfolgreich:
  [statische Prüfungen](template-static.log).

### Reviewkorrektur: kanonische Skill-Laufzeit

Der Befund `DUPLICATE-SKILL-RUNTIME-SOURCES` wurde behoben: Die 17 doppelten
Delivery-Module wurden entfernt und durch einen regulären Paketadapter ersetzt.
Vor der Entfernung waren alle 17 Module bytegleich mit ihren kanonischen Quellen.
Der Root-VM-Einstieg ist nun ebenfalls eine reguläre Python-Weiterleitung.
Skillanweisungen, Delivery-Steuerungsdateien, OpenSpec und vorhandene Symlinks
bleiben unverändert. Die frühere Kandidatenvorlage wurde erneut lesend verglichen;
ihre Laufzeitquellen werden weiterhin verwendet, ihre Symlinks nicht übernommen.

Sechs neue Tests prüfen sämtliche Delivery-Modulherkünfte, tatsächlichen
CLI-Dispatch einschließlich Argumenten und Exitstatus, die Projektkonfiguration
aus einem verschachtelten Arbeitsverzeichnis sowie VM-Import, CLI-Vorschau und
Root-Speicherpfade. Fünf dieser Tests schlugen vor der Korrektur fehl; nachher
bestehen alle sechs. Docker-Aufrufe im VM-Speichertest sind vollständig ersetzt.
Die isolierte Vorlage bleibt eigenständig; der VM-CLI-Test unterscheidet explizit
den Entwicklungsroot vom ausgelieferten Projektroot.

Die gezielten Läufe umfassen 78 erfolgreiche Bereichstests einschließlich der
sechs neuen Tests und zusätzlich 15 erfolgreiche Sicherheitsprofiltests:
[aktuelle Bereichsprotokolle](skill-adapters-targeted.log).
Der zugewiesene Gesamtlauf und sein Vergleich mit den unveränderten alten
Protokollen sind in [Gesamtlauf](skill-adapters-unittest.log) und
[Fehlervergleich](skill-adapters-comparison.json) dokumentiert.
Aktuell wurden 469 Tests ausgeführt; die 22 Fehler stimmen hinsichtlich IDs,
Unterfällen und Assertion-Meldungen mit der Baseline (453 Tests), dem bisherigen
revidierten Stand (463 Tests) und dem früheren Kandidaten (460 Tests) überein.
Es wurden keine zusätzlichen Fehler festgestellt. Der frühere Bereichsnachweis
mit 86 erfolgreichen Tests ist im Kandidatenprotokoll ebenfalls bestätigt.
[Aktuelle statische Prüfungen](skill-adapters-static.log) bestätigen
Shellsyntax, Symlinkbestand, geschützte Dateien und den finalen Diff.
Diese lokalen Nachweise ersetzen weder Runner-Pflichtnachweise noch den unten
weiterhin ausstehenden Hostnachweis. Kein vollständiger Release-Gate wurde gestartet.

**Status partial:** Der Implementierungsumfang und lokale Bereichsnachweise liegen
vor. Der Pflichtcheck `unittest` hat weiterhin Status failed wegen der belegten
Ausgangsfehler; ein vollständiger Umsetzungserfolg wird nicht behauptet. Der
Supervisor muss diese Testblockade im Runner einordnen und den ausstehenden
Hostnachweis organisieren. OpenSpec-Aufgabenhäkchen und Steuerungsdateien bleiben
entsprechend dem Auftrag unverändert.

**Hostprüfung ausstehend:** Kein Image-Build, Containerstart, Profilinstallation,
privilegierter Docker-Aufruf oder Live-Sandboxnachweis. Nach konkreter Freigabe auf
geeignetem Host Image bauen, Sandboxstart und Laufzeitprüfung gemäß
`template/infra/security/README.md` ausführen; anschließend shell sowie neue tmux-
Sitzung und erneutes Attach prüfen. Die lokalen Tests beweisen diesen Hostbetrieb
nicht. Dienste und Hostkonfiguration wurden nicht verändert. Der vollständige
Release-Gate wurde nicht gestartet; lokale Läufe ersetzen keinen Runner-Nachweis.


## Quelle: `docs/template-releases.md`

# Versionierte Generierung und lokale Releases

Die kanonische Projektvorlage liegt unter `template/`; `copier.yml` verwendet
`_subdirectory: template`. Die Vorlagentrennung ist im
[Inventar](../development.md) dokumentiert. Dieses Werkzeug stellt lokale
Artefakte her und veröffentlicht nichts. Ein konsumierbares Release darf erst
nach Abschluss von `separate-template-source`, `add-copier-template-releases`
und `adapt-template-update-to-copier` freigegeben werden. Insbesondere bleiben
Hostnachweis und Veröffentlichung eigenständige Aufträge. Der
[Copier-Update-Skill](../../template/.agents/skills/template-update/SKILL.md) ist
ausgeliefert; seine lokalen Nachweise sind keine Releasefreigabe. Bestehende
Projekte werden hier nicht migriert.

## Installation und Versionsgrenzen

Getestet und unterstützt wird **Copier 9.19.1**, festgelegt in
`requirements-dev.txt`, `copier.yml` und `tools/template-release.py`. Voraussetzungen
sind Python >=3.10 und Git >=2.27. Im Entwicklungsrepository:

```sh
make bootstrap
. .venv/bin/activate
copier --version
```

`make bootstrap` installiert die Entwicklungsabhängigkeiten in `.venv`.
Für reine Updates in einem erzeugten Projekt genügt separat
`pipx install 'copier==9.19.1'`. Weder Image noch Projektruntime benötigen Copier.
Eine Versionsänderung erfordert erneute Lebenszyklustests und angepasste Pins.
Das Releasewerkzeug lehnt jede andere Version vor Ausgabeänderungen ab;
Copier selbst lehnt durch `_min_copier_version` ältere Versionen vor dem Rendern
ab. Die Mindestversion ist keine Freigabe neuerer Versionen. Für die hier
unterstützte Generierung den Wrapper verwenden; ein beliebig installiertes
`copier copy` erzwingt weder den exakten Pin noch eine explizite Releasewahl.

## Neues Projekt aus einem ausdrücklichen Release

Die Beispiele setzen ein bereits vorhandenes, geprüftes Tag voraus; sie erzeugen
keine Tags im Entwicklungsrepository. `v1.0.0` und `v1.1.0` sind Beispielwerte,
keine Aussage über veröffentlichte Releases.

```sh
TEMPLATE_SOURCE=/absoluter/pfad/zum/template-repository
python3 tools/template-release.py generate \
  --source "$TEMPLATE_SOURCE" --ref v1.0.0 \
  --project-name mein-projekt --output /tmp/mein-projekt
```

`--source`, `--ref`, `--project-name` und `--output` sind erforderlich.
Die Quelle darf ein lokales Git-Repository oder eine Git-URL ohne eingebettete
Zugangsdaten sein. Für weitergegebene Archive eine dauerhaft erreichbare
Quelladresse wählen: `.copier-answers.yml` speichert sie für spätere Updates.
Relative lokale Quellen werden in absolute Pfade umgewandelt. Ausgabeverzeichnisse
müssen neu sein, ihr Elternverzeichnis muss existieren. Bestehende Ausgaben
werden auch dann abgelehnt, wenn sie leer sind. Nicht vorhandene Tags werden
abgewiesen; es gibt keinen Rückfall auf `HEAD` oder das neueste Release.

Projektname: `[a-z0-9][a-z0-9_-]*`, mindestens ein Zeichen. Beispiele:
`mein-projekt`, `app_23`, `42app`. Großbuchstaben, Leerzeichen, Punkte,
Pfadtrenner, Steuerzeichen und führende Bindestriche/Unterstriche sind ungültig.
Die gleiche Validierung liegt in Copier selbst und im Wrapper; ungültige Namen
verändern keine Projektdateien. Der Name wird in `.env.example` als
`COMPOSE_PROJECT_NAME` voreingestellt. `.env` wird erst lokal durch `make init`
erzeugt. Keine Secrets als Copier-Antworten verwenden.

Der Wrapper rendert mit Copier aus dem gewählten Ref in einem frischen temporären
Verzeichnis außerhalb des Quellbaums; `TMPDIR` entsprechend außerhalb des
Repositorys belassen. Tags müssen unveränderlich `vMAJOR.MINOR.PATCH` heißen.
Fehlerhafte Releases durch ein neues Tag ersetzen, niemals umtaggen. Die
generierten Antworten enthalten `_src_path`, `_commit`, `project_name` und
`_source_commit` (vollständiger Commit des tatsächlich gerenderten Checkouts).
Nur Vorlageninhalt und Metadaten werden ausgegeben, ohne Quellhistorie,
Entwicklungstests, OpenSpec, Delivery-Konfiguration oder lokale Daten. Git wird
nicht initialisiert. Es gibt keine Copier-Tasks, Migrationen oder zusätzlichen
Jinja-Erweiterungen und keinen Aufruf mit `--trust`.

Der unveränderte Klartext `.env.example` bleibt für Entwicklungsadapter und
isolierte Kopiertests verfügbar. Bei einer Copier-Generierung ersetzt sein
templatisiertes Geschwister `.env.example.jinja` die Ausgabedatei; es bindet den
Klartext ein und setzt nur den Projektnamen. Andere Dateien mit Go-/Docker-
Templateklammern bleiben unverändert, da nur `.jinja` gerendert wird.

## Lokales Releasebundle

```sh
python3 tools/template-release.py release \
  --source "$TEMPLATE_SOURCE" --ref v1.0.0 \
  --project-name mein-projekt --output /tmp/mein-projekt-release
cd /tmp/mein-projekt-release
sha256sum --check mein-projekt-v1.0.0.sha256
mkdir ../mein-projekt-aus-archiv
tar -xzf mein-projekt-v1.0.0.tar.gz -C ../mein-projekt-aus-archiv
```

Das neue Bundleverzeichnis enthält genau:

- `mein-projekt-v1.0.0.tar.gz`: der frisch gerenderte Projektbaum inklusive
  `.copier-answers.yml` und versteckter Vorlagendateien, ohne `.git` oder lokale Daten.
- `mein-projekt-v1.0.0.manifest.json`: Quelladresse, Quellcommit, Ref,
  Copier-Version, nicht geheime Antworten und Dateiinventar mit SHA-256 und Modus.
- `mein-projekt-v1.0.0.sha256`: SHA-256 für Archiv und Manifest.

Manifest und Prüfsumme liegen neben dem TAR, damit der entpackte Projektbaum
einer frischen Generierung entspricht. Das Werkzeug prüft Namen, Typen, Modi und
Inhaltshashes sämtlicher TAR-Einträge gegen den Renderbaum, bevor es das Bundle
ausgibt. Links und Spezialdateien werden abgelehnt. Archivpfade sind relativ;
die Dateien liegen unmittelbar im Projektroot, ohne zusätzliche Hüllverzeichnisse.
Normale Dateien erhalten Modus 0644, ausführbare Dateien 0755, Verzeichnisse 0755.
TAR-Besitzer und Zeitstempel sowie GZip-Zeitstempel sind normalisiert. Gleiche
Quelle, Antworten und Werkzeugversion ergeben denselben Dateibaum; auch die
Bundlebytes sind in den Integrationstests identisch. Ein Upload, Git-Release oder
Push ist nicht implementiert.

Das ist Dateibaum-Reproduzierbarkeit. `CORE_IMAGE=devenv/core:latest`, weitere
bewegliche Image-Tags, apt/npm-Quellen und externe Downloads machen einen späteren
Imagebau dadurch nicht reproduzierbar. Dafür müssen Images/Digests und weitere
Buildabhängigkeiten gesondert festgelegt und auf einem geeigneten Host geprüft werden.

## Eigene Historie und Updates

Für direkte Generierungen und entpackte Archive gilt derselbe Ablauf:

```sh
cd /tmp/mein-projekt
git init
git add .
git commit -m "Initialize generated project"
```

`.copier-answers.yml` versionieren, nicht löschen oder von Hand ändern. Vor dem
Update lokale Anpassungen bewusst committen; `git status --short` muss leer sein.
Die gespeicherte Quelladresse und beide Release-Tags müssen erreichbar sein.
Der [kanonische Update-Skill](../../template/.agents/skills/template-update/SKILL.md)
führt Vorprüfung, Releasewahl, einmaliges Update auf separatem Branch,
Konfliktprüfung, Projektchecks und lokale Integration aus. Er verwendet den
aufgelösten vollständigen Zielcommit. Wiederaufnahme rendert nicht erneut.
Ein nacktes `copier update` umgeht diese zusätzlichen Prozessprüfungen und ist
keine vollständige Updateanleitung. Bei fehlerhaften Updates den Diagnosebranch
erhalten; integrierte Änderungen gegebenenfalls durch geprüften Revert zurücknehmen.
Die [Altprojektmigration](../../template/.agents/skills/template-update/references/migration.md)
ist ein gesonderter Auftrag mit belegter alter Basis und echter Generierung.

## Gezielte Verifikation

```sh
. .venv/bin/activate
python3 -m unittest discover -s tests -p test_copier_releases.py -v
```

Die Tests erzeugen ausschließlich temporäre Fixture-Repositories mit zwei lokalen
Tags (leichtgewichtiges A und annotiertes B). Sie prüfen echte Copier-Generierung,
validierte Namen, Versionsablehnung, Herkunft, Ausschlüsse, Dateibaum-/Archivgleichheit,
Modi, Prüfsummen, sauberes Update, lokale Anpassung, Konflikt, Löschung,
Wiederholungsupdate und den Updatepfad eines Archivnutzers. Commits/Tags entstehen
ausschließlich in diesen Fixtures. Docker, Dienste und Hostprofile bleiben unberührt.
Die [lokalen Prüfergebnisse](history.md) unterscheiden diese
Nachweise vom Runner-Pflichtnachweis und vorhandenen Gesamttestfehlern.

Referenzen: [Copier-Konfiguration](https://copier.readthedocs.io/en/stable/configuring/),
[Copier-Updates](https://copier.readthedocs.io/en/stable/updating/),
[Copier 9.19.1 auf PyPI](https://pypi.org/project/copier/9.19.1/).


## Quelle: `docs/checks/copier-verification.md`

# Lokaler Nachweis: add-copier-template-releases

## Aktuelle Nachprüfung mit System-Python

Untersuchter `base_snapshot`:
`5975d35e175b817c6785a9f39ac8d18c3ae050a9bed08381485df53cd65c3ab3`.
Diese Nachprüfung ersetzt die nachfolgend dokumentierte Empfehlung, den
externen venv-Python über `PATH` zu verwenden. Der System-Python bleibt
`/usr/bin/python3`; nur die Entwicklungsabhängigkeiten werden über
`PYTHONPATH=/tmp/copier-check-env/lib/python3.13/site-packages` eingebunden.
Die externe Umgebung war bereits vorhanden; es wurde keine `.venv` im
Quellbaum angelegt und kein Produktcode, Test oder Sandboxverhalten geändert.

Die relevanten Produktdateien sind bereits bytegleich mit dem zugewiesenen
Kandidaten vorhanden, einschließlich `template/.env.example.jinja`.
Eine erneute Übernahme ist daher nicht erforderlich. Der Vorläuferabschluss
`separate-template-source` ist im zugewiesenen `completion.json` weiterhin
`PASSED`; seine dokumentierte Hostnachweisgrenze bleibt unverändert.

Tatsächlich ausgeführt, jeweils mit obigem `PYTHONPATH` und normalem `PATH`:

- `python3 -m unittest tests.test_copier_releases tests.test_template_boundary tests.test_template_compose -v`:
  **25 Tests erfolgreich**, davon 13 Copier-Integrationstests und zwölf
  Vorlagen-/Compose-Tests; [Protokoll](copier-system-python.log).
- `python3 -m unittest tests.test_agent_delivery.DeliveryTests.test_real_sandbox_dependencies_and_adapter_files tests.test_agent_delivery.DeliveryTests.test_timeout_kills_owned_child_group -v`:
  **zwei Tests erfolgreich**; [Protokoll](copier-runner-environment.log).
  Dies ist ausschließlich eine gezielte Nachprüfung der gemeldeten Fehler,
  kein eigener Pflichtlauf und keine unabhängige Delivery-Reparatur.
- `python3 -m pip check`: erfolgreich. Syntax, Kandidatenvergleich,
  unveränderte Steuerungs-/OpenSpec-Dateien und Symlinks werden im
  [statischen Protokoll](copier-system-static.log) festgehalten.

Der erhaltene Runner-Pflichtnachweis unter
`evidence/25603627-2911-4c8f-b327-c3a3e82490a5` ist **failed**:
482 Tests mit sieben fehlgeschlagenen Assertions. Sechs betreffen den in
Bubblewrap unsichtbaren `/tmp/copier-check-env/bin/python3`; eine betrifft
den Timeout-PID-Test. Beide betroffenen Testmethoden bestehen bei der aktuellen
gezielten Nachprüfung unverändert. Daraus folgt kein bestandenes Ergebnis für
die vollständige Suite. Die früher bekannten 22 Rekursionssperrenfehler sind
keine neu eingeführten Produktfehler und wurden nicht unabhängig repariert.

**Nachweisstatus partial:** Alle Produktanforderungen und Tasks 1.1 bis 1.5
sind lokal abgeglichen und gezielt geprüft. Der vollständige Pflichtcheck
`python3 -m unittest discover -s tests -v` wurde in diesem Worker ausdrücklich
**nicht erneut ausgeführt**. Nächster Schritt: Runner-Pflichtlauf mit
System-Python, normalem `PATH` und dem angegebenen externen `PYTHONPATH`,
anschließend unabhängiger Review. Keine Dienst-, Gate- oder Runtimeänderung
ist hierfür Teil dieses Auftrags. OpenSpec-Dateien und Checkboxen bleiben
auf ausdrücklichen Auftrag unverändert; Fixture-Commits und Tags bleiben
auf temporäre Test-Repositories beschränkt.

## Vorherige Nachprüfung des zugewiesenen Kandidaten

Damals untersuchter `base_snapshot`:
`5ba2a8e00e401db1e13c78bed30b5bb73917e38e788ee9d612d914d18db501c0`.
Der folgende frühere Bericht beschreibt den vorherigen Arbeitsstand; seine
Erfolgsaussagen wurden für diesen Auftrag gezielt erneut geprüft.

Entgegen der Erwartung, dass ausschließlich die Prüfumgebung zu korrigieren sei,
fehlte im aktuellen Snapshot `template/.env.example.jinja`. Der erste gezielte
Lauf endete mit vier fehlgeschlagenen Namensfällen innerhalb von 13 Tests:
`COMPOSE_PROJECT_NAME` blieb jeweils auf `my-project`. Die vorhandenen Tests
erkannten den Fehler ohne Änderungen an ihren Anforderungen. Der fehlende
reguläre Generatorinput wurde bytegleich aus dem zugewiesenen Kandidaten
`work/5f61fc06-5782-4e5c-a822-5e5b4843ebad/source` übernommen. Seine bestehende
Ignore-Ausnahme war bereits vorhanden; Steuerungsdateien wurden nicht geändert.

Die Nachprüfung verwendet ausschließlich die vorhandene externe Umgebung
`/tmp/copier-check-env` mit Copier 9.19.1 und PyYAML 6.0.3. Nach der Reparatur:

- `PATH=/tmp/copier-check-env/bin:$PATH python3 -m unittest tests.test_copier_releases -v`:
  **13 Tests erfolgreich**, einschließlich aller Namen, Archivgleichheit und
  der Updatefälle aus Task 1.5.
- `PATH=/tmp/copier-check-env/bin:$PATH python3 -m unittest tests.test_template_boundary tests.test_template_compose -v`:
  **12 Tests erfolgreich** nach Übernahme des Generatorinputs.
- `pip check`, Python-Syntax, Kandidatenvergleich und Symlinkprüfung erfolgreich.
  Alle 22 vorhandenen Symlinks einschließlich ignorierter Pfade sind unverändert;
  im Quellbaum gibt es keine `.venv`. Die relevanten Produktdateien entsprechen
  dem zugewiesenen Kandidaten. OpenSpec und Steuerungsdateien sind unverändert.

Das [Nachprüfungsprotokoll](copier-recheck.log) enthält die tatsächlich
ausgeführten lokalen Prüfungen. Der vollständige `unittest`-Pflichtcheck wurde
hier ausdrücklich **nicht ausgeführt**; damals war für den Runner ein
vorangestellter Umgebungs-PATH vorgesehen. Diese Empfehlung ist durch die
aktuelle Nachprüfung mit System-Python oben ersetzt. Der zuvor gemeldete
fehlende `yaml`-Import im Systempython
ist ein vorhandener Umgebungsfehler, kein eigener aktueller Gesamttestlauf.
Die bekannten Rekursionssperrenfehler werden nicht unabhängig repariert.

**Nachweisstatus partial:** Die Produktumsetzung ist gezielt geprüft; die
übergreifende Anforderung vollständiger Nachweisbarkeit bleibt bis zum
Runner-Pflichtnachweis offen. Nächster Schritt: Runner-Pflichtcheck und
unabhängiger Review. Keine Dienste, Hostprofile oder Prüfpflichten wurden
geändert; Commits und Tags entstanden ausschließlich in temporären Test-Fixtures.

## Vorheriger lokaler Bericht

Untersuchter `base_snapshot`:
`58efc25af990638cfec356a7cd9330e0ca05ca6e65519c7f95a178c88d5b208f`.
Diese Nachweise beziehen sich auf die lokale Implementierung in diesem Auftrag;
sie sind kein vom Runner ausgeführter Pflichtnachweis und keine Releasefreigabe.
OpenSpec-Artefakte und Aufgabencheckboxen bleiben unverändert.

## Implementierung und Bereichsnachweis

| Originalbereich | Umsetzung | Nachweis in `tests/test_copier_releases.py` |
| --- | --- | --- |
| Task 1.1: Copier, Installation, Konfiguration, Antworten | `requirements-dev.txt`, Root-`copier.yml`, `template/.copier-answers.yml.jinja`; Mindestversion und exakter Wrapper-Pin 9.19.1 | `test_installed_version_and_config_match_pin`, `test_copier_minimum_version_guard_precedes_output`, `test_unsupported_versions_and_invalid_inputs_leave_output_untouched` |
| Task 1.2: Namen, Erzeugung, eigene Git-Historie, Releasewahl | Copier-Validator und CLI-Validierung; `.env.example` erhält den Projektnamen; Anleitung in `docs/template-releases.md` und Projekt-README | `test_valid_names_record_origin_without_source_history_or_development_data`, `test_invalid_names_are_rejected_by_copier_before_any_project_change`, `test_cli_requires_explicit_release_and_reports_invalid_name`, `test_missing_release_and_existing_output_do_not_modify_projects` |
| Task 1.3: frischer Render, TAR, Manifest, Prüfsumme, kein Upload | `tools/template-release.py release`; Archivprüfung vor Ausgabe, normalisierte TAR-/GZip-Metadaten und Dateimodi, nebenliegendes Manifest und SHA-256-Datei | `test_fresh_renders_and_verified_archive_have_identical_trees_and_modes`, `test_archive_verification_detects_changed_content` |
| Task 1.4: Namen, Dateibaum, Archiv, Entwicklungsdaten | Echte Copier-Generierungen außerhalb des Repositorys; versionierte lokale Daten als Ausschluss-Canaries und uncommittierte Änderungen nach den Tags | Namenstests und Archivtest; Vergleich von Bytes und vollständigen Dateirechten bei verschiedenen Ausgabepfaden/umask-Werten |
| Task 1.5: zwei Releases, Anpassung, Konflikt, Löschung, Wiederholung | Temporäre Git-Fixtures mit v1.0.0 und annotiertem v1.1.0; jedes Zielprojekt initialisiert eigene Historie | `test_two_releases_clean_update_and_repeat_are_clean`, `test_two_releases_preserve_local_changes_and_local_deletion`, `test_two_releases_show_conflict_and_preserve_both_versions`, `test_archive_user_can_initialize_own_git_and_update` |

Die Szenarien „Neue Instanz“, „Ungültiger Name“, „Archivprüfung“ und „Zwei Releases“
sind damit lokal abgedeckt. Der Konflikttest prüft die eigenen und die neuen
Vorlageninhalte, sämtliche Inline-Konfliktmarker und Git-Status `UU`. Erst nach
expliziter Konfliktauflösung und eigenem Fixture-Commit wird ein unverändertes
Wiederholungsupdate geprüft. Der Löschungstest umfasst sowohl eine upstream
entfernte Datei als auch eine lokal entfernte, upstream weiterhin vorhandene Datei.
Der Archivtest vergleicht frische Renderbäume, extrahierte Inhalte, ausführbare
Dateien, Manifestangaben, beide SHA-256-Summen und die Bytes zweier Releasebundles.

Die Klartextdatei `template/.env.example` bleibt kanonisch und weiterhin direkt
kopierbar. Copier wählt bei Generierung ihr `.jinja`-Geschwister. Die einzige
Ignore-Ergänzung erlaubt die Versionierung genau dieses geheimnisfreien
Vorlageninputs. Es werden keine zusätzlichen Konfigurationswerte oder Secrets
als Antworten abgefragt. Tags und Commits entstehen nur in isolierten Tests.

## Ausgeführte Prüfungen dieses Auftrags

Der erhaltene Kandidat wurde dateiweise gelesen und ausschließlich als reguläre
Produkt-/Dokumentationsdateien übernommen. Seine `.venv` und alten Testlogs
wurden nicht übernommen. Die anfänglich saubere Arbeitskopie enthielt keine
fremden Änderungen. Die neue Testumgebung wurde mit
`python3 -m venv --copies --system-site-packages` ausschließlich außerhalb des
Quellbaums unter `/tmp/copier-releases-clean-*/venv` angelegt. Im Quellbaum
entstand keine `.venv`; insbesondere kein neuer `.venv/lib64`-Symlink.

- Installation aus `requirements-dev.txt`, `copier --version` und `pip check`
  in der externen Testumgebung: [statischer Nachweis](copier-static.log).
- `python3 -m unittest discover -s tests -p test_copier_releases.py -v`:
  **13 Tests erfolgreich**, [aktuelles Protokoll](copier-targeted.log).
  Die Tests vergleichen auch Inhaltsbytes und Dateimodi bei umask 077.
- `python3 -m unittest tests.test_template_boundary tests.test_template_compose -v`:
  **12 Tests erfolgreich**, [aktuelles Protokoll](copier-boundary.log).
  Enthalten sind echte Compose-Konfigurationsprüfungen ohne Containerstart
  sowie bestehende Prüfungen der direkt kopierbaren Vorlagenquellen.
- Python-Syntax, lokale Dokumentationslinks, `git diff --check`, unveränderte
  OpenSpec-/Skill-/Delivery-Steuerung und alle Symlinks einschließlich ignorierter
  Pfade: [statischer Nachweis](copier-static.log).

Die Integrationstests führen Copier-Updates in einem eigenen Kindprozess mit
umask 022 aus. Dadurch verändert eine private umask aus anderen CLI-Tests die
Fixture-Dateirechte nicht; Inhalts- und Dateirechtevergleiche bleiben strikt.
Die Produktionsimplementierung des Delivery-Skills und seine umask bleiben
unverändert. Commits und Tags entstehen ausschließlich in temporären Fixtures.

## Nicht ausgeführte Prüfungen und bekannte Ausgangslage

Der zugewiesene Pflichtcheck `python3 -m unittest discover -s tests -v`
wurde hier **nicht ausgeführt**. Gemäß Supervisorauftrag führt ihn der Runner
nach vollständiger Implementierung in seiner Supervisorumgebung aus. Ein eigener
Release-Gate wurde nicht gestartet; Gate-Auswahl und Prüfpflichten bleiben
unverändert. Die erfolgreichen lokalen Tests ersetzen diesen Pflichtnachweis
nicht und sind für sich allein kein Beweis vollständiger Umsetzung.

Die 22 identischen Workerfehler durch die aktive Rekursionssperre sind gemäß
Supervisorauftrag bekannte Ausgangsfehler. Sie werden hier weder als neu
verursacht noch als aktuelles eigenes Testergebnis oder neuer Blocker gemeldet.
Es wurden keine unabhängigen Delivery-Reparaturen oder Umgehungen vorgenommen.

Der Vorläufer `separate-template-source` ist laut dem zugewiesenen
`completion.json` des Runs `bb0a022e9c1d4bcdbe355f237a16e22e` **PASSED** für
obigen Snapshot. Seine ausdrücklich dokumentierte Hostnachweisgrenze ist keine
zusätzliche Voraussetzung für die Umsetzung dieses Changes.

## Stand und nächster Schritt

Die Produktanforderungen und Tasks 1.1 bis 1.5 sind anhand der Implementierung,
der Dokumentation und der gezielten Nachweise abgeglichen. Autoritative
OpenSpec-Dateien einschließlich Aufgabencheckboxen bleiben auf ausdrücklichen
Auftrag unverändert; sie werden nicht als Implementierungsnachweis umgeschrieben.

**Nachweisstatus partial:** Der Runner-Pflichtnachweis steht noch aus. Nächster
Schritt ist dessen Ausführung in der Supervisorumgebung mit installierten
Entwicklungsabhängigkeiten einschließlich Copier 9.19.1 sowie der unabhängige
Review des finalen Kandidaten. Es bestehen keine neuen Implementierungsblocker.

Kein Imagebau, Containerstart, Live-Sandboxnachweis, Hostprofilinstallation oder
privilegierter Docker-Aufruf wurde ausgeführt. Dienste blieben unverändert.
Es gibt keine Veröffentlichung oder Migration realer Nutzerprojekte. Für eine
spätere konsumierbare Releasefreigabe gelten weiterhin die dokumentierten
separaten Changes und der eigenständige Hostnachweis; dieser Auftrag erklärt
keine Releasefreigabe. Dateibaum-Reproduzierbarkeit garantiert keine
reproduzierbaren Images bei `latest`-Tags und beweglichen Paketquellen.


## Quelle: `docs/checks/template-update-verification.md`

# Copier-Update-Skill: lokaler Nachweis

Auftrag: `copier-update-skill`, Run `9a3b2cca1bf94207a2414863f060128e`.
Untersuchter Ausgangssnapshot:
`c75106590062a5603741fc82a44d9da1b00275d257c16566ff9837299f1034d2`.
Die nachfolgenden Prüfungen beziehen sich auf den uncommitteten Implementierungsdiff
auf diesem Ausgangsstand. Kein Projektcommit oder Tag wurde erzeugt.

## Umsetzung und Nachweiszuordnung

| Aufgabe / Anforderung | Umsetzung | Verhalten in isolierten Fixtures |
| --- | --- | --- |
| 1.1: Copier-Skill, Herkunft und Releaseauswahl | Kanonischer Skill unter `template/.agents/skills/template-update/`; Root-Skill und regulärer Python-Adapter verweisen dorthin. Beide READMEs und Releaseanleitung verknüpfen denselben Ablauf. `plan` prüft Pin, Metadaten und Quellhash, löst Tags auf und wählt ohne Vorgabe das neueste kompatible stabile Release derselben Major-Linie. | Beide Einstiege aus fremdem CWD, annotiertes Zieltag, explizite/default Releasewahl, inkompatible Zukunft, Prerelease, fehlendes Release, Downgrade, verschobene Basis und unerreichbare Quelle. |
| 1.2: Vorprüfung, Branch, Konflikte, Checks und Integration | Skill Abschnitte 1–3; lesendes Prüfwerkzeug `plan`/`inspect`/`review`. Projektchecks bleiben projektspezifisch; Git-Prüfungen ersetzen diese nicht. Lokale Fast-forward-Integration nach Review und Checks. | Dirty Worktree/Index/untracked, detached HEAD, fremde Git-Vorgänge, Branchmehrdeutigkeit/-kollision, Eigenhistorie, Featurebranch-Erhalt, Konfliktmarker auch im Index, ignorierte `.rej`, echter Projektcheck und lokale Integration. |
| 1.3: Wiederaufnahme | Eigener Abschnitt mit externem Zustandsprotokoll, unveränderlichen Commits und Phasen. Kein zweiter Render/Branch; bei geändertem Hauptbranch anhalten. | Echter Copier-Konflikt, erhaltene manuelle Lösung, gezielt fehlschlagender Projektcheck mit Reparatur, Resume vor/nach lokalem Updatecommit, falscher Branch/Basis, unvollständiger Render und fortgeschrittener Hauptbranch. |
| 1.4: Explizite Migration | `references/migration.md`: Herkunftsnachweis, drei temporäre Bäume, pfadweise Zuordnung, echte Generierungsmetadaten, Erhalt von Fachinhalten und Zustimmungen, separater Migrationsbranch, Probeupdate vor Integration. `legacy-base` prüft nur den Git-Teil des Herkunftsbelegs; es ersetzt keine fachliche Zuordnung. | Alter belegter Templatecommit, exportierter alter Baum, frischer Render durch vorhandene Releasefunktionen, erhaltene Projektabweichung, Fachdatei und lokale Zustimmung. Unbekannte/nicht erreichbare alte Basis stoppt unverändert. |
| 1.5: Lebenszyklus | Echte Git-/Copier-Fixtures mit temporären Commits/Tags. Keine neuen Kopier- oder Releasealgorithmen. | Erfolgsfall, Dirty Worktree, fehlende Basis, Konflikt, Wiederaufnahme sowie Migration mit anschließendem Update auf ein zweites Release in einer Wegwerfkopie vor Migrationsintegration. |
| Begrenzte Autorisierung | Skill begrenzt den Updateauftrag auf lokale Integration mit nötigen Commits. Push, Veröffentlichung, Neustart und privilegierte Hostschritte bleiben getrennte Aufträge/Freigaben. | Fixture-Operationen lokal, kein Remote-Push, kein Dienststart, keine Hostprofiländerung. Inhaltliche Autorisierungsgrenzen zusätzlich manuell mit der Spezifikation abgeglichen. |

Die Fixture-Repositories und Generierungen liegen außerhalb des Quellbaums in
`tempfile.TemporaryDirectory`. Die vorhandenen Releasefunktionen aus
`tools/template-release.py` erzeugen die neue Basis; tatsächliche Updates laufen
mit `python3 -m copier update --vcs-ref <vollständiger_commit> --defaults`.
Bei Resume wird nur der bestehende Zustand geprüft und weiterbearbeitet.
Alle Testcommits und Tags entstehen ausschließlich in temporären Repositories.
Keine echte Projektmigration, Veröffentlichung, Containeränderung oder Delegation.

## Ausgeführte Prüfungen

Gezielter Bereichslauf (keine vollständige Suite und kein Release-Gate):

```sh
PYTHONPATH=/tmp/copier-check-env/lib/python3.13/site-packages:tests \
  python3 -m unittest test_template_update test_copier_releases \
  test_template_boundary test_skill_adapters -v
```

Ergebnis: **45 Tests erfolgreich**, davon 16 neue Update-/Migrationsfälle.
Vollständige Testnamen: [Bereichsprotokoll](template-update-targeted.log).
Die Negativtests erzeugen absichtlich Konflikte, fehlgeschlagene Projektchecks
und Validierungsfehler. Das sind erwartete Fixturezustände, keine bestehenden
Projektfehler. Die Compose-Tests validieren Konfiguration ohne Dienststart.

Zusätzlich: beide Skill-Frontmatter mit `skill-creator/scripts/quick_validate.py`
geprüft; Python-Syntax, Markdown-Ziele innerhalb der isolierten Vorlage,
Auslieferungsinventar, neue Dateien ohne Symlinks, unveränderte OpenSpec- und
Steuerungsdateien sowie finaler Diff geprüft. Ergebnisse im
[statischen Protokoll](template-update-static.log).

Der erste Fixture-Lauf zeigte einen Fehler der dokumentierten Abschlussreihenfolge:
`git branch -d` nach Rückkehr auf einen unabhängigen Featurebranch scheiterte.
Korrigiert: erst auf dem integrierten Hauptbranch löschen, dann Originalbranch
wiederherstellen. Ein Zwischenlauf hatte eine falsch platzierte neue Testassertion;
sie wurde im passenden Releaseauswahltest korrigiert, ohne die Prüfung abzuschwächen.

## Ausstehende und bestehende Prüfgrenzen

- `unittest` / `python3 -m unittest discover -s tests -v`: **nicht im Worker
  ausgeführt**. Pflichtnachweis verbleibt beim Runner in der Supervisorumgebung.
  Dieser Bereichslauf ersetzt ihn nicht. Keine Gate-Auswahl oder Prüfpflicht geändert.
- Laut Auftragskontext hat die Vollsuite im Worker 22 bekannte Fehler durch die
  Rekursionssperre. Diese Information wurde hier nicht durch einen eigenen
  Vollsuitelauf erneut erhoben; unabhängige Delivery-Fehler wurden nicht bearbeitet.
- Privilegierte Live-/Hostprüfungen, Releasefreigabe und echte Projektmigration
  sind nicht Bestandteil dieses Auftrags und wurden nicht ausgeführt. Die
  Dokumentations-/Fixtureprüfung ist kein Laufzeit- oder Veröffentlichungsnachweis.
- Autoritative OpenSpec-Artefakte einschließlich ihrer Checkboxen bleiben wie
  beauftragt unverändert. Die Umsetzung wird hier zugeordnet; kein Archivieren
  oder Umdeuten der Anforderungen.

Nächster Schritt: Runner-Pflichtcheck und unabhängiger Review des Implementierungsdiffs.

## Reviewkorrektur TU-001 / TU-002

Untersuchter `base_snapshot` dieser Korrektur:
`99a438e50c377a40ef8e2204c5372fa6681c53063ab37574721e42e2d69a3645`.
Die vorhergehenden Abschnitte dokumentieren den ursprünglichen Implementierungsstand;
die folgenden Ergebnisse gelten für den darauf aufbauenden Korrekturdiff.

- **TU-001 behoben:** Eine alleinstehende Gleichheitszeichen-Unterstreichung
  sperrt normale RST-Dokumentation nicht mehr. Öffnende, schließende und
  Diff3-Basismarker bleiben verdächtig, auch ohne vollständigen Konfliktblock.
  Worktree und Index werden unabhängig geprüft. Fachlich geprüfte Literale
  benötigen im externen Protokoll einen Beleg mit exaktem Pfad, SHA-256 des
  vollständigen Inhalts und Begründung. Andere Inhalte/Pfade und veraltete oder
  ungenutzte Belege gelten nicht. Weder Indexkonflikte noch `.rej` lassen sich
  damit freigeben. `git diff --check` läuft weiterhin für Worktree und Index;
  ausschließlich seine separat überprüften Markerdiagnosen werden eingeordnet.
  Whitespacefehler und unbekannte Git-Fehler bleiben Sperren.
- **TU-002 behoben:** Vor dem Branchwechsel wird der geprüfte Projektcommit
  als `integration_commit` protokolliert. Nach Fast-forward akzeptieren derselbe
  `inspect`-/`review`-Einstieg den Hauptbranch und den bereits wiederhergestellten
  Originalbranch. Der Hauptbranch muss exakt auf diesem Commit stehen, vom
  Ausgangscommit abstammen und die Zielmetadaten tragen; der Status muss sauber
  sein. Ein separater Originalbranch bleibt unverändert. Ein vorhandener
  Updatebranch muss denselben Commit bezeichnen, ein bereits gelöschter ist
  zulässig. Geprüft wird der integrierte Baum, nicht der alte Featurebaum.
  Fehlender Integrationsbeleg, weiterbewegte Branches und zusätzliche ungeprüfte
  Hauptbranchcommits blockieren. Es wird weder gerendert noch ein Branch angelegt.

Regressionen in `tests/test_template_update.py` decken die unveränderte Datei
`manual.rst` mit `Heading`, sieben Gleichheitszeichen und
`Ordinary project documentation.` bis zur erfolgreichen Integration ab. Auch neue
gestagte RST-Dokumentation, echte Marker, gültige/ungültige Literalbelege,
verdeckte Indexmarker, nicht freigebbare `.rej`/Indexkonflikte und erhaltene
Whitespaceprüfungen sind geprüft. Die Abschluss-Fixture prüft Hauptbranch und
unabhängigen Originalbranch, jeweils vor und nach Branchbereinigung, sowie beide
CLI-Kommandos über den Root-Adapter. Fehlende Belege, Dirty Worktree, veränderte
Update-/Originalbranches und zusätzliche Hauptbranchcommits stoppen unverändert.

Ausgeführter Bereichslauf nach den Code- und Testkorrekturen:

```sh
PYTHONPATH=/tmp/copier-check-env/lib/python3.13/site-packages:tests \
  python3 -m unittest test_template_update test_copier_releases \
  test_template_boundary test_skill_adapters -v
```

Ergebnis: **50 Tests erfolgreich**, davon 21 Update-/Migrationsfälle einschließlich
fünf zusätzlicher Regressionstests. Nachweis:
[Review-Bereichsprotokoll](template-update-review-targeted.log).
Die früheren Lebenszyklusnachweise einschließlich expliziter Migration und
anschließendem Update wurden in diesem Lauf erneut geprüft.
Skill-Validierung, Python-Syntax, Diff, unveränderte OpenSpec-/Steuerungsdateien
und fehlende neue Symlinks sind im
[Review-Statikprotokoll](template-update-review-static.log) festgehalten.

**Gesamtnachweis partial:** Der Runner-Pflichtcheck `unittest` für den korrigierten
Diff ist noch offen und wird vom Supervisor/Runner ausgeführt. Der Bereichslauf
ersetzt ihn nicht. Kein vollständiger Release-Gate, keine Live-/Hostprüfung,
keine Commits oder Tags im Projektrepository; nur temporäre Fixture-Repositories.
Die im Auftrag genannten 22 Workerfehler durch die Rekursionssperre wurden nicht
erneut erhoben oder verändert. Keine bekannten offenen Fehler in diesem Bereich.

Nächster Schritt: Runner-Pflichtcheck und unabhängige Prüfung der beiden Korrekturen.


## Quelle: `.agents/skills/delegate-change/references/acceptance-verification-retention.md`

# Verification and retention integration evidence

Change: `optimize-delegate-change-verification-and-retention`.
Observation date: 2026-11-03. Runner run: `eb3df1329b244bd888ca4941d9373d0b`.
Current assigned repair base snapshot: `e13cbd929e214706b679807ed8a4335055a9385bb44c303e5787a55bf1b3ad06`.
Earlier assigned repair base: `1483f875b225e4e951b9d9ca0b5a425cc412edaddfd913d5164586d6bb2fcd49`.
Earlier integration base: `646ccfd45add0a191f5b084772d4d4d466814d3f2e4b7c1989ee4461bf87bc10`.

## Scope and status

This report records observed fixture results and existing independent runner
reviews. It does not authorize acceptance of a changed candidate using an earlier
snapshot's evidence. The repair updates resume cleanup scheduling and passes the
complete measured input manifest to the broker; focused regressions cover both
boundaries without adding an external broker adapter.

- **5.1 complete:** the scenarios below ran successfully with exact execution counts.
- **5.2 partial:** independent component reviews cover all requested areas and
  report resolved findings. The subsequent integration review found two additional
  defects; both are corrected with regression tests as detailed below. The runner
  must independently review this repaired candidate.
- **5.3 partial:** the documented suite passed with 409 tests on the repair base
  snapshot. Local checks passed, but the runner's suite on the finished candidate is
  outstanding. Final diff and documentation checks do not replace that execution.

Keep 5.2 and 5.3 unchecked until their remaining runner evidence exists. Any later
source checkbox, documentation or evidence-link edit changes the candidate and
requires evidence for that new manifest. Completion evidence belongs in private
runtime metadata; no planning-directory or bookkeeping exemption is implied.

## Scenario-to-result mapping

`gate_invocations` counts actual `final_verify` check launches. It does not count
`package` or `pre_final_review` launches, and counts checks rather than abstract
gate packages. Total check launches below include all phases; reused receipts add
no launches. Each row describes its own isolated fixture, not a shared live run.
All listed scenarios passed in the focused runs recorded below.

Verification fixtures live in
[`tests/test_agent_delivery_verification.py`](../../tests/test_agent_delivery_verification.py),
class `VerificationTests`.

| Scenario | Test method | Final gate launches | Total check launches | Observed result |
| --- | --- | ---: | ---: | --- |
| Clean optimized success | `test_optimized_clean_candidate_has_one_gate` | 1 | 1 | PASSED; one published check attempt; implementer, reviewer and final reviewer calls only |
| Review repair before gate | `test_review_repairs_before_any_gate` | 1 | 1 | PASSED after implementer/reviewer repair cycle before final review and gate |
| Failed gate and source repair | `test_gate_failure_source_repair_requires_review_and_new_gate` | 2 | 2 | Failed first execution; repaired candidate reviewed and second execution passes |
| Unchanged eligible resume | `test_resume_reuses_intact_same_run_receipt_and_records_origin` | 1 | 1 | Fresh Runner loads SQLite state; one reuse with origin, no second execution |
| Checkbox and evidence-link invalidation | `test_checkbox_and_evidence_link_edits_execute_new_gates_after_resume` | 3 | 3 | Initial execution plus one after each edit; zero reuse |
| Gate mutates input | `test_gate_input_mutation_refuses_success` | 1 | 1 | Check is failed despite subprocess exit success |
| Broker consumes declared ignored input, reuse disabled | `test_broker_manifest_binds_declared_ignored_inputs_with_reuse_disabled` | 2 | 2 | Validating broker checks bytes, manifest and request digest; both executions pass; zero reuse |
| Broker mutates declared input or returns stale receipt | `test_broker_declared_input_mutation_and_stale_receipt_cannot_pass` | 1 per isolated subtest | 1 per isolated subtest | Both failed as required; original input unchanged |
| Declared input changes after review | `test_declared_ignored_input_edit_after_review_requires_new_review` | 0 | 0 | Candidate rejected before gate launch |
| Legacy explicit phases | `test_legacy_and_explicit_fresh_phases_are_preserved` | 1 | 3 | Executes package, pre-final-review and final-verify phases; schedule remains legacy |
| Crash before check-publication commit | `test_gate_publication_crash_before_commit_retains_uncertain_execution` | 1 | 1 | SQLite exposes no check success or receipt; reconciliation protects uncertain attempt and files |
| Crash after check-publication commit | `test_gate_publication_crash_after_commit_resumes_without_duplicate_gate` | 1 | 1 | Complete receipt survives diagnostic-export failure; resume reuses it; one attempt remains |

Storage and retention fixtures live in
[`tests/test_agent_delivery_sqlite.py`](../../tests/test_agent_delivery_sqlite.py)
and [`tests/test_agent_delivery_retention.py`](../../tests/test_agent_delivery_retention.py).

| Scenario | Class and test method | Final gate launches | Total check launches | Observed result |
| --- | --- | ---: | ---: | --- |
| Legacy backend authority | `SQLiteTests.test_legacy_json_keeps_schedule_counters_and_no_marker` | 0 | 0 | Original JSON counters and schedule retained without SQLite import |
| Interrupted cleanup | `RetentionTests.test_interrupted_deletion_recovers_idempotently` | 0 | 0 | Pending intent makes run unavailable; same target recovered once; second recovery empty |
| Cleanup restores reserve | `RetentionTests.test_cleanup_can_restore_reserve_without_external_cache_deletion` | 0 | 0 | One sweep; measured free bytes restore reserve; external cache unchanged |
| Insufficient reserve and explicit resume | `RetentionCLITests.test_guarded_disk_pressure_deletes_once_and_explicit_retry_rechecks` | 0 | 0 | BLOCKED after exactly one sweep; explicit resume rechecks restored reserve before any worker/check launch |
| First CLI resume under pressure without a prior marker, then restored space | `RetentionCLITests.test_cli_first_pressure_resume_shares_one_sweep_across_lifecycle_boundaries` | 0 while blocked; 1 after restoration | 0 while blocked; 1 after restoration | Eight finalized old runs, MAX_SWEEP_RUNS=1: startup, handoff, continue and reserve share one sweep; each of two retries deletes exactly one run and persists that deletion; restored space reaches PASSED |
| Repeated CLI resume under persisted pressure, then restored space | `RetentionCLITests.test_cli_pressure_resume_bounds_sweep_and_persists_actual_deletions` | 0 while blocked; 1 after restoration | 0 while blocked; 1 after restoration | Same CLI/drive assertions with a previously persisted disk-pressure marker |
| Lifecycle cleanup already restored reserve | `RetentionTests.test_lifecycle_deletions_are_reported_when_reserve_is_already_restored` | 0 | 0 | Reserve check preserves the lifecycle sweep's complete deletion result without a second sweep |
| Identical config adoption on completed run | `VerificationTests.test_completed_cli_adopts_identical_config_preserving_completion` | 1 | 1 | Real CLI resume preserves completion.json and retention_finalized; reloaded state passes deterministic completion validation |
| Budget-only, repair-only and final-repair-only config adoption | `VerificationTests.test_completed_cli_budget_only_config_requires_revalidation`, `test_completed_cli_repair_only_config_requires_revalidation`, `test_completed_cli_final_repair_only_config_requires_revalidation` | 2 per isolated test after explicit continuation | 2 per isolated test | Adoption returns NEEDS_SUPERVISOR with old consumption/history intact and no completion/finalization; explicit continuation obtains new review and gate evidence; reloaded final state validates |
| Storage error during active check | `RetentionCLITests.test_active_check_storage_exhaustion_retains_run_and_does_not_sweep` | 0 | 1 | Package check reports evidence-storage-error; no sweep; unfinished run protected |

The SQLite class also exercises atomic rollback, idempotent publication, stale
revisions, unavailable/corrupt/schema-incompatible storage, export non-authority,
configuration rollback without budget rewind, consistent backup and storage errors.
The retention class exercises independent identical artifacts, hard links,
ownership/protection, deletion commit rejection, directory/symlink replacement,
read-only directories, real hot-journal recovery, lock conflicts and accounting.

## Earlier local checks actually executed

Run focused commands from the repository root. `PYTHONPATH=tests` makes the
existing fixture modules importable; no release-check selection is changed.

```sh
python3 -m unittest discover -s tests -p test_agent_delivery_verification.py -v
PYTHONPATH=tests python3 -m unittest test_agent_delivery_sqlite.SQLiteTests test_agent_delivery_retention.RetentionTests test_agent_delivery_retention.RetentionCLITests.test_guarded_disk_pressure_deletes_once_and_explicit_retry_rechecks test_agent_delivery_retention.RetentionCLITests.test_active_check_storage_exhaustion_retains_run_and_does_not_sweep -v
```

Observed: **48 tests passed** in 28.367s and **45 tests passed** in 6.137s,
respectively, without skips. After adding explicit count assertions to four
existing scenarios, those four tests were rerun: **4 passed** in 1.584s.
Those earlier local checks changed no production behavior or check requirements.

Captured local logs and SHA-256 (temporary session evidence, not portable links):

| Log | SHA-256 |
| --- | --- |
| `/tmp/acceptance-verification.log` | `8acb2c4baf6a9ae901601cdd2564d148a0fb317057ff5511ff7b6af3c52dffa2` |
| `/tmp/acceptance-storage.log` | `152feadcf74e8d1e1a64bacd75256d2f3c3f3a414d836bd66bd972303caf37a4` |
| `/tmp/acceptance-counts.log` | `267305954a30a15fa9236dfa7c53a8f8fadcf414576eb20aba39be5205ef3cc6` |

## Repair checks actually executed

```sh
PYTHONPATH=tests python3 -m unittest test_agent_delivery_verification.VerificationTests test_agent_delivery_retention.RetentionTests test_agent_delivery_retention.RetentionCLITests -v
PYTHONPATH=tests python3 -m unittest test_agent_delivery.DeliveryTests.test_broker_receipt_is_bound_to_check_snapshot_and_invocation test_agent_delivery.DeliveryTests.test_broker_rejects_missing_stale_replayed_failed_or_invalid_receipts test_agent_delivery.DeliveryTests.test_broker_cannot_validate_an_externally_changed_original test_agent_delivery.DeliveryTests.test_direct_mode_broker_receives_only_manifested_source -v
```

Observed: **91 tests passed** in 37.251s and **4 tests passed** in 0.963s,
respectively, without skips. These include the new real CLI/drive regression,
the validating broker fixtures, existing restored-space handling and the
earlier scenario coverage. No release-check selection or requirement changed.
After strengthening the receipt-validity assertions in the negative broker
regression, that method alone passed again: **1 test** in 0.361s.

| Local log | SHA-256 |
| --- | --- |
| `/tmp/acceptance-fixes-regression.log` | `31146833911a81d5eb3cc5f801ac3d70a8ef184636ec7e59994542b15a2dcf9b` |
| `/tmp/acceptance-fixes-broker.log` | `ee114be689b68974ca0d53ba6753f5bea04106da6f938c594d9b2c2fb32ef275` |
| `/tmp/acceptance-fixes-receipt-binding.log` | `121dc0a2310b80846bfb504678de421b44ecf92432710ab0ef7ef991febca8a3` |

At that repair step, `git diff --check` passed. Its diff was limited to the two
implementation boundaries, their regressions and this report. Frozen requirement
text and source task checkboxes were unchanged. No live infrastructure change was needed.

## Observed independent reviews

These are existing runner reports under
`<git-common-dir>/agent-delivery/runs/eb3df1329b244bd888ca4941d9373d0b/reports/`.
They were read during the earlier integration step; no new reviewer was started
by this implementer.

| Review report | Reviewed snapshot | Coverage and reported resolution |
| --- | --- | --- |
| `b4de6fad-a1cf-4b5b-8bb7-b423922849dd.json` | `080d00f86ca8f4d3ff3a53085db6e809da7007c7320ba636b3bba371a8c61198` | Backend authority, atomic state/receipt publication and budget recovery; persistence findings resolved |
| `26f7af0e-f9c1-4a44-9026-a01115347243.json` | `34085e9fb7e40ba5b57e84d6510083ca53a99fbfbf98bb915effe11546eb7787` | Scheduling, deterministic acceptance, all-phase binding, input/toolchain measurement and resume freshness; verification findings resolved |
| `7d590058-fe37-4027-a855-cad3b69974ba.json` | `646ccfd45add0a191f5b084772d4d4d466814d3f2e4b7c1989ee4461bf87bc10` | Transaction/file deletion boundaries and protections; hot-journal recovery, read-only deletion, duplicate pressure sweep and cancel/deletion race resolved |

Targeted regressions for the reported defects are retained in the corresponding
SQLite, verification and retention test modules. These component reviews concern
their recorded snapshots. They do not constitute an independent review of this
new integration diff or prove the entire assignment complete.

## Integration review findings and repairs

The observed acceptance review of repair base `1483f875b225e4e951b9d9ca0b5a425cc412edaddfd913d5164586d6bb2fcd49`
reported two blocking findings despite its successful 409-test suite:

- `RETENTION-DUPLICATE-PRESSURE-SWEEP`: the CLI swept before loading the
  persisted disk-pressure blocker, then allocation swept again. Resume now
  reconciles deletion intents, loads authoritative state, and skips the lifecycle
  sweep while that blocker exists. The allocation check performs the sole sweep
  and records its actual deletions. Recovery still precedes loading a possibly
  unavailable run. The CLI/drive regression above checks two successive blocked
  resumes and successful continuation after free space returns; only preflight
  and free-space readings are replaced, with bounded cleanup set to one run.
- `VERIFICATION-BROKER-DECLARED-INPUTS`: the copied source included declared
  ignored files, but the request manifest omitted them. The broker now receives
  the same extended manifest used for measurement, copying and check evidence.
  Its request snapshot and response binding include those bytes, even when
  reuse is disabled. The installed synthetic broker validates manifest hashes
  against actual source bytes and echoes the request binding; additional cases
  reject a stale response and a source-copy mutation. No external service ran.

These fixes resolved those implementation defects locally. Subsequent independent
integration reviews and runner suite evidence are recorded below; the newest
review found two further CLI boundary defects, addressed in the final repair.

## Final repair and observed acceptance evidence

Independent integration report `7804876d-f256-4e1a-996b-011f9e761645.json`
confirmed the earlier integration repairs on snapshot
`3dc7087a0ae84dbb2bf46ac2900ec277c762363b5b34c9aa65fe1ca5b605691b`.
The later independent report `ff19fb5f-b507-4461-afdf-0a12afb4e621.json`
tested twelve additional interfaces on that same snapshot and reported:

- `RESUME-CONFIG-STALE-COMPLETION`: completed-run resume excluded budget and
  repair settings from invalidation and removed completion/finalization even for
  identical adoption. Resume now compares the complete selected execution config
  and prompts before accepting completion. An identical selection passes the
  existing deterministic predicate and returns without changing completion or
  finalization. Every actual config change reopens supervision and review/check
  validation, preserving consumed counters and historical attempts. Four real CLI
  regressions cover identical, budget-only, repair-only and final-repair-only
  adoption; the latter three explicitly continue to a newly validated completion.
- `RETENTION-FIRST-PRESSURE-MULTIPLE-SWEEPS`: startup, handoff and continue
  transitions could each sweep before the first reserve failure. A shared
  allocation boundary now owns one sweep and its full deletion result across
  startup/resume, lifecycle transitions and reserve checks. It resets only after
  a successful reserve check, never per transition. The disk-pressure diagnostic
  persists the actual deletion list, including a sweep performed before reserve
  measurement; successful reserve diagnostics also retain earlier deletions.
  The CLI regression covers the exact first-pressure path without a marker,
  repeated persisted pressure and successful continuation after space returns.

Local checks executed during this final repair:

```sh
PYTHONPATH=tests python3 -m unittest test_agent_delivery_verification.VerificationTests test_agent_delivery_retention.RetentionTests test_agent_delivery_retention.RetentionCLITests -v
```

Observed: **96 tests passed** in 44.967s, without skips. The subsequent focused
boundary selection passed **13 tests** in 11.698s, including the final cleanup-result
plumbing, restored-space diagnostic and existing startup/legacy-resume fixtures.
After retaining the original startup hook ordering for cancelled/legacy resumes,
the six affected resume fixtures passed again in 5.565s. `git diff --check` and
`openspec validate optimize-delegate-change-verification-and-retention --strict`
also passed. No gate selection or obligation changed.

The first six-test development
run exposed an invalid fixture reservation when increasing final_repair_max;
the fixture now reserves sufficient calls before its original completion, so the
test changes only that repair setting and retains all production validation.
An initial boundary run passed ten cases but rejected three existing synthetic CLI
fixtures because this worker inherited AGENT_DELIVERY_WORKER. Those three passed
in 1.745s with that variable removed only from the test process environment; the
complete 13-case rerun used the same isolated environment. Production recursion
protection was unchanged, and no real worker/provider was launched.

The final boundary selection consists of the four `test_completed_cli_*config*`
tests, both `test_cli_*pressure_resume*` tests, the guarded pressure/retry test,
the three reserve/deletion-result tests, and the existing
`DeliveryTests.test_run_config_file_can_approve_inherited_broker`,
`test_resume_external_edit_invalidates_passed_preserves_budget` and
`test_resume_review_interrupt_does_not_restart_writer` fixtures. Commands use
`env -u AGENT_DELIVERY_WORKER PYTHONPATH=tests python3 -m unittest <test names> -v`.

| Local log | SHA-256 |
| --- | --- |
| `/tmp/final-repair-components.log` | `86a1c197113ec29e14df7b0926eb8d2ea802a8e3f388cdb48feaf4d0cb2e7fb4` |
| `/tmp/final-repair-boundaries-clean.log` | `eca6b8f671ea093f0f565cbf3674a693a9bb34ab605a86718fb846cdb3ca4c9d` |
| `/tmp/final-repair-resume-hooks.log` | `ac86ff7f23fdd819b3080b107f46fabdbf5893bbb818438994eb5748b2df9aa9` |

Tasks 5.2 and 5.3 are checked based on the actually completed independent component
and integration reviews, observed 412-test runner suite, and targeted resolution
of their remaining findings, as instructed for this final repair. Checkboxes were
updated before final boundary checks. They do not declare a future runner result:
the runner must execute its mandatory suite on the new candidate and obtain a
fresh independent final review. Overall acceptance remains pending those checks.

## Third authorized repair: symlinks, adopted checks and live status

The supplied independent review of base
`e13cbd929e214706b679807ed8a4335055a9385bb44c303e5787a55bf1b3ad06`
reports 421 passing runner tests and three additional failing probes. Those
historical results do not validate this repaired candidate. The three findings
are addressed at their existing interfaces:

- `VERIFICATION-UNMEASURED-SYMLINK-TARGET`: any source-manifest symlink now
  produces the conservative `unmeasured-symlink` reuse miss. No target resolver or
  cache framework was added. Final validation recomputes this predicate, rejecting
  old non-null execution identities and reused receipts that bound only link text.
- `CONFIG-ADOPTION-ORPHANED-CHECK-EVIDENCE`: current completion coverage selects
  only currently configured check IDs and phases. Empty phase execution also
  clears obsolete active bindings. Unknown IDs remain historical and cannot fill
  current required obligations. Immutable SQLite attempts, receipts and consumed
  budgets are retained; no historical outcome is deleted or reset.
- `STATUS-LOCK-HIDES-LIVE-PROGRESS`: the existing five-second progress publisher
  also writes atomically to `<git-common-dir>/agent-delivery/progress/<run>.json`.
  This advisory metadata lives outside whole-run deletion targets and is counted
  as protected metadata by existing accounting. Status accepts it only for the
  requested run and the live authoritative runner process identity. It exposes
  current elapsed time, output time, role/check and counters without opening run
  artifacts. Artifact inventory/outcome access and maintenance still require the
  same nonblocking repository lock. The existing run-local progress file remains
  available to legacy readers under that lock. Progress never authorizes success,
  receipt reuse, recovery or deletion.

| Scenario | Regression | Gate executions / reuses | Observed behavior |
| --- | --- | --- | --- |
| Direct absolute link into ignored `.local/input`, target changes good to bad | `test_direct_absolute_link_to_ignored_input_never_reuses_changed_target` | 2 / 0 | Actual second execution fails; no reused success |
| Old symlink execution identity and reused receipt | `test_completion_rejects_pre_fix_symlink_identity_and_receipt` | 2 / 1 historical reuse | Old completion identity rejected; next execution fails |
| Real ignored config file removes focused/package; CLI adoption and explicit continue | `test_completed_cli_config_removes_focused_check_and_continues_with_history` | 2 / 0 | PASSED with current gate evidence only; old attempts and consumed counters retained |
| Empty package phase and unknown historical check ID | `test_empty_phase_clears_obsolete_bindings_and_unknown_ids_are_historical` | 1 / 0 | No StopIteration; obsolete active bindings cleared without rewriting history |
| Living output-producing gate, simulated 65 additional seconds, held repository lock | `test_status_reads_live_gate_metadata_while_artifacts_and_maintenance_are_busy` | 1 / 0 | CLI status exposes current check, output time and elapsed time; artifact access and maintenance report busy; wrong-run/stale-owner metadata rejected |
| Active reviewer metadata under held repository lock | `test_status_live_metadata_preserves_active_role` | 0 / 0 | CLI status exposes reviewer role, output time and current elapsed time |

The direct fixtures stub only snapshot Git preparation, so no fixture commit is
created. The living-gate fixture uses a real subprocess and advances the accounting
clock; it explicitly publishes using the same method as the five-second thread,
without waiting 65 wall-clock seconds. No provider or live service is used.

Local checks actually executed for this repair:

```sh
env -u AGENT_DELIVERY_WORKER PYTHONPATH=tests python3 -m unittest test_agent_delivery_verification.VerificationTests test_agent_delivery_sqlite.SQLiteTests test_agent_delivery_retention.RetentionTests test_agent_delivery_retention.RetentionCLITests -v
openspec validate optimize-delegate-change-verification-and-retention --strict
git diff --check
```

Observed: **125 tests passed** in 52.466s, without skips, including all six new
regressions. Strict OpenSpec validation and the final whitespace/diff check passed.
The local component selection includes existing legacy execution, freshness,
configuration rollback, transaction/publication and deletion-protection scenarios.
It is not a run of the configured full `unittest` gate.

| Local log | SHA-256 |
| --- | --- |
| `/tmp/third-repair-components.log` | `4667d554a471335790c6eff435aa1f48f02969a278f1cb870ffed42789de2a1d` |
| `/tmp/third-repair-openspec.log` | `121bb735132226121fba8a3a267536be0e75326c6627a7a6b4a71f99dc912d04` |

The first six-test development run passed five scenarios and exposed an incorrect
fixture expectation for maintenance's documented busy exit code (5). The fixture
now asserts that unchanged behavior. No production check or requirement changed.

The full `unittest` gate and fresh independent completion review remain owned by
the runner. Overall change acceptance is **partial** until those mandatory results
exist for the final candidate. The authorized implementation repair and its focused
checks are complete. No future check result is claimed.

## Documented regression suite and limitations

The documented template suite is `python3 -m unittest discover -s tests -v`.
Observed runner evidence `9aeb6201-0589-44df-b5bf-ec5eb51ce3ef/manifest.json`
binds that earlier check to the earlier integration base: exit 0, **406 tests passed** in
101.553s, complete untruncated capture. Both stream hashes were verified:

- stdout: `77f78b35a09c44cc527b7ef480bc32a1e46ea6e290aaed73af1ae09d724aaeb5`
- stderr: `2cccf5f15ddbe97313fe7e70f79046f2e10516944045d08d90a64a2d0217a79a`

Newly inspected runner evidence
`7213fcb9-fc5d-4d90-8629-2758955b4bc0/manifest.json` binds `unittest` to repair base
`1483f875b225e4e951b9d9ca0b5a425cc412edaddfd913d5164586d6bb2fcd49`: exit 0,
**409 tests passed** in 103.062s (capture duration 104.223s), complete untruncated
capture. Both stream hashes were independently checked during this repair:

- stdout: `77f78b35a09c44cc527b7ef480bc32a1e46ea6e290aaed73af1ae09d724aaeb5`
- stderr: `90d55ef8a88cb767e5c6c86c97793098e807e6bda8cefe9cb92fcdcdd5605380`

Observed final-repair base evidence
`c708cb81-131a-40fc-9fdc-fdf10ecc529b/manifest.json` binds `unittest` to
`3dc7087a0ae84dbb2bf46ac2900ec277c762363b5b34c9aa65fe1ca5b605691b`: exit 0,
**412 tests passed** in 104.355s (capture duration 105.027s), complete untruncated
capture. Both stream hashes were independently checked during this final repair:

- stdout: `77f78b35a09c44cc527b7ef480bc32a1e46ea6e290aaed73af1ae09d724aaeb5`
- stderr: `11f72b1b8569cd87027dc2ae2788f0a739f439519a1b5146e8fa5f1295d63b73`

The implementer did **not** rerun the full suite. The runner owns the mandatory
finished-candidate suite and independent reviews. These observed earlier suite
results are historical evidence, not proof of the changed source inputs. Earlier focused regressions were
initially red while reproducing the defects; temporary broker-fixture quoting
and digest errors were corrected before final verification. Final local results
are recorded above; these development failures are not outstanding regressions.

Fixtures use synthetic workers and a sandbox double. Publication crashes are
injected at real SQLite publication boundaries; retention tests also create real
hot rollback journals. Space pressure uses controlled free-space readings and
evidence-write failures, without filling a host filesystem. These checks do not
establish power-loss durability, live provider behavior, real sandbox availability
or application-specific correctness. No application release gate, live migration,
shared-cache framework, external maintenance adapter, privileged action or live
infrastructure change was performed or required.

Next required action: the runner runs its configured `unittest` check on the new
candidate and obtains a fresh independent final review; record those results
against their actual snapshot before claiming full-change acceptance. No future
PASSED result is claimed by this implementation report.

## Quelle: Harnessintegration und historische Hostbefunde

# Harnessintegration und Prüfstand

## Aktueller Integrationsstand (26.10.2026)

Bubblewrap und die drei Harnesses werden im Image installiert. Der reguläre
Template-Start verwendet jetzt `make up` beziehungsweise den VS-Code-
Initialisierungsschritt: Compose liefert eine gestoppte Konfigurationsvorlage,
die Engine erstellt den gleichnamigen Entwicklungscontainer mit den geprüften
AppArmor-/Seccomp-Regeln und der gezielten procfs-Ausnahme. Voraussetzung ist die
einmalige Hosteinrichtung. Ein separater `-sandbox`-Container ist dafür nicht nötig.

Ein isolierter Live-Test des neuen Startwegs mit neuem Projektnamen bestand
Erstellung, Wiederverwendung, Neustart, Neubau und alle 13 Sandbox-Smoke-Prüfungen.
Die vollständige Host-/VS-Code-Migration und authentifizierte Modellaufträge
stehen noch aus. Neubauten erfolgen auf dem Host mit `make stop; make recreate`,
danach **Reopen in Container**; der native VS-Code-Rebuild wird nicht unterstützt.
Details und Grenzen: [regulärer Template-Start](../../template/docs/security.md#regulärer-template-start).
Die späteren datierten Befunde dokumentieren den vorherigen Stand.

Die Installation gehört ausschließlich zum Image-Build in `infra/Dockerfile`,
unmittelbar neben OpenCode/OpenSpec: globale npm-Pakete `@openai/codex@latest`,
`@anthropic-ai/claude-code@latest` und `@deepseek-ai/dsh@latest`. Der Skill bringt
nur seinen Helper mit und findet extern bereitgestellte Harnesses über `PATH`.
Projektabhängigkeiten und das persistente Home werden dabei nicht verändert.
Es gibt weder ein Tool-Lockfile noch eine feste Versionssperre im Adapter.
`doctor` meldet die vorgefundene Version und prüft die benötigten Headless-Flags.
Fehlende CLIs oder inkompatible Hilfe führen weiterhin zur Ablehnung.
Keine Zugangsdaten oder Build-Logins.

`latest` wird nur bei Ausführung des npm-Buildschritts neu aufgelöst. Für Updates
den Image-Build ohne Cache ausführen (`docker compose build --no-cache`) und
den Entwicklungscontainer neu erstellen; laufende Container aktualisieren sich
nicht automatisch. Paketwahl und Installationsoptionen bleiben im Dockerfile
anpassbar. Projekte können eigene CLIs über `PATH` bereitstellen.

| Paket | Adapter |
| --- | --- |
| @openai/codex | exec, JSONL, output-schema, sandbox |
| @anthropic-ai/claude-code | print, JSON, json-schema, explizite Tools |
| @deepseek-ai/dsh | headless, JSONL, Modell über Profil-Patch |

Node 24 erfüllt die Paket-Engines; getestet wurde Linux x86_64. ARM64 ist nicht
praktisch geprüft. npm-Lifecycle-Skripte bleiben aktiviert. Claude-Autoupdates sind
per DISABLE_AUTOUPDATER deaktiviert; DSH-Pluginänderungen werden im Workerprofil
abgeschaltet. Worker bekommen keine unbudgetierten Subagent-Tools.

Kanonischer Skillpfad ist `.agents/skills/delegate-change` für Codex und DSH.
Claude verwendet den relativen Symlink `.claude/skills/delegate-change`.
DSH-Discovery und Ereignisse wurden gegen die installierten Paketquellen geprüft;
CLI-Flags aller drei Pakete gegen deren echte Hilfe. Keine einheitliche Slash-Syntax
voraussetzen; `agent-delivery` bleibt die verbindliche Schnittstelle.

Offizielle Ausgangsquellen:
[Codex Headless](https://learn.chatgpt.com/docs/non-interactive-mode),
[Claude Headless](https://code.claude.com/docs/en/headless),
[Claude Skills](https://code.claude.com/docs/en/skills),
[DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness).
Maßgeblich für die lokale Kompatibilitätsprüfung sind die tatsächlich installierten
CLIs und deren Hilfe. Die folgenden Prüfberichte sind historische Befunde und
belegen keine Abnahme zukünftiger `latest`-Versionen.

## Tatsächliche Prüfungen

- Docker-Image gebaut; Build-Smoke als Entwicklungsbenutzer erfolgreich für
  Versionen und Headless-Hilfe aller drei Harnesses, ohne Provider-Aufrufe.
- Python-Suite: 58 Tests, davon 57 bestanden und ein Sandbox-Test übersprungen.
  Enthalten: Konfiguration, Locks/Worktrees, Fake-Prozesse, echter Prüfprozess,
  Reparatur, finales Re-Review, Budgeterhalt und Resume nach externem Edit.
- Shellsyntax und `git diff --check` geprüft.
- Unabhängige Vorwärtsprüfung identifizierte Fehler bei Resume und finaler
  Schlichtungsevidenz; diese wurden korrigiert und Regressionstests ergänzt.

## Frühere Abnahmegrenzen vor Host-/Engine-Integration

Bubblewrap kann auf diesem Host weder im laufenden noch im neu gebauten
Standardcontainer User-Namespaces anlegen. Die reale Schreibschutzprüfung und
isolierte Harnessausführung bleiben daher offen; der Runner lehnt den Start ab.
Fake-Sandbox-Tests sind ausschließlich interne Testdoubles, kein Laufzeit-Fallback.
Es wurde keine Sicherheitskontrolle gelockert und kein privilegierter Container gestartet.

Keine authentifizierten Live-Modelltests, keine echten erfolgreichen Providerberichte
als Fixtures. Erfolgsberichte der E2E-Tests sind ausdrücklich synthetisch; Adapterparser
wurden zusätzlich gegen die installierten Ereignisdefinitionen geprüft.
Das ist noch keine vollständige fachliche Abnahme des Arbeitsauftrags.

npm audit meldete im Toolbaum 12 moderate Befunde, keine hohen/kritischen;
ursächliche transitive Pakete: @modelcontextprotocol/client und fflate. Kein
ungeprüftes Major-Upgrade per audit fix --force vorgenommen.

## Reproduzierbare Sandbox-Diagnose (24.10.2026)

```sh
agent-delivery doctor
python3 /opt/agent-tools/sandbox-smoke.py
```

`doctor` prüft beide tatsächlich verwendeten Mount-/Namespace-Policies, einschließlich
Netzwerkisolation für Checks. Es zeigt AppArmor-Profil, Seccomp-Modus, Kernelgrenzen
und den konkreten Bubblewrap-Fehler. Eine fehlende Sandbox führt zu Exitcode 4,
auch wenn alle Harness-Binärdateien installiert sind. Keine kostenpflichtigen Calls.

Der separate Smoke startet nach erfolgreichem Preflight echte Python-Prozesse zur
Prüfung von Reviewer-Schreibverbot, begrenzten Implementiererrechten, schreibbarer
Testkopie, Netzwerksperre und ausgeblendeten Docker-Sockets. Danach startet er die
Headless-Hilfe aller drei echten Harnesses innerhalb derselben Sandbox. Ein blockierter
Preflight wird als BLOCKED gemeldet; nachfolgende Fälle gelten dann nicht als bestanden.

Gemessen im Standardcontainer mit Docker Engine 29.1.2 als UID 1000:

- AppArmor: `docker-default (enforce)`; Seccomp-Modus `2` (Filter aktiv).
- `kernel.apparmor_restrict_unprivileged_userns=1`.
- `user.max_user_namespaces=124717`: die Mengengrenze ist nicht null.
- Bereits `unshare --user true` und `unshare --mount true` liefern EPERM.
- Beide produktiven Bubblewrap-Policies scheitern vor Ausführung des Zielprogramms.
- Realer Smoke: BLOCKED, Exit 4, ohne zusätzliche Capabilities, Geräte,
  Host-Namensräume, Host-Mounts, Netzwerk oder Credentials.

Damit ist die derzeitige Standard-Containerkonfiguration auf diesem Host nicht
mit dem Runner kompatibel. EPERM allein trennt Seccomp- und AppArmor-Ablehnungen
nicht eindeutig; dafür werden Host-Auditdaten benötigt. Das aktive AppArmor-Sysctl
allein beweist ebenfalls nicht, dass genau diese Regel den Aufruf abgelehnt hat.

Docker dokumentiert Namespace-/Mount-Beschränkungen seines
[Seccomp-Standardprofils](https://docs.docker.com/engine/security/seccomp/).
Ubuntu beschreibt die gezielte Freigabe unprivilegierter User-Namespaces über
[AppArmor-Profile](https://documentation.ubuntu.com/security/security-features/privilege-restriction/apparmor/).
Ein passender Host-/Containerprofilwechsel muss administrativ geprüft und ausdrücklich
freigegeben werden. `--privileged`, zusätzliche SYS_ADMIN-Rechte, deaktiviertes
Seccomp/AppArmor oder globale Sysctl-Lockerungen sind kein eingebauter Fallback.
Ein Dockerfile kann die vom Host auferlegten Filter nicht aufheben.

Authentifizierte Modellinferenz ist weiterhin ungeprüft und benötigt separat
freigegebene Providerkosten; erfolgreiche Headless-Hilfe belegt keine Modellnutzbarkeit.

Die anschließend bereitgestellten Host-Auditmeldungen zu
`ubuntu_pro_esm_cache_systemd_detect_virt` und `ubuntu_pro_esm_cache//cloud_id`
betreffen `perfmon` und sind kein Nachweis einer Bubblewrap-Ablehnung. Fehlende
SECCOMP-Logzeilen schließen eine Seccomp-Sperre nicht aus: Die Standardaktion
SCMP_ACT_ERRNO liefert einen Fehlercode und ist keine Audit-Logaktion.
Die Referenzdatei für den gemeldeten Engine-Tag 29.1.2 war über die geprüften
Moby-Quellpfade nicht abrufbar; eine Prüfung genau dieses Quellstands ist daher
nicht belegt. Das allgemeine Docker-Standardprofil bleibt eine begründete
Ursachenhypothese, keine abschließend identifizierte Einzelregel.

Der anschließend vom Nutzer auf dem Docker-Host ausgeführte Vergleich
`unshare --user --map-root-user true` scheitert mit
`write failed /proc/self/uid_map: Operation not permitted` und Exit 1.
Das ist ein anderer Fehlerpunkt als der Namespace-Erzeugungsfehler im Container:
Der Hosttest erreicht die Einrichtung der UID-Zuordnung. Dies passt zur in den
[Ubuntu-24.04-Release-Notes](https://documentation.ubuntu.com/release-notes/24.04/)
beschriebenen AppArmor-Policy, welche Namespace-Erzeugung gestattet, anschließende
Capabilities jedoch einschränkt. Eine konkrete AppArmor-Auditmeldung für diesen
Aufruf fehlt weiterhin; andere Mapping-/LSM-Beschränkungen sind damit nicht ausgeschlossen.
Ein generischer unshare-Test beweist nicht, dass ein gezielt freigegebenes
Bubblewrap-Programm auf dem Host ebenfalls scheitern würde.

Der ursprüngliche Auditfilter war zu eng: Er erfasste nur `apparmor="DENIED"`
oder `SECCOMP`, nicht alle AppArmor-Meldungen zur Namespace-Erzeugung. Für einen
gezielten Vergleich unmittelbar nach dem Test die Host-Kernelmeldungen der letzten
zwei Minuten nach `apparmor|userns|uid_map|unshare|bwrap|seccomp` durchsuchen.
Vor einer Host-Policyänderung muss die betroffene Regel konkret identifiziert werden.

## Bestätigter Hostbefund

Die vom Nutzer bereitgestellten Auditmeldungen des Hosttests um 23:39:44 belegen:

```text
apparmor="AUDIT" operation="userns_create" profile="unconfined"
info="Userns create - transitioning profile" target="unprivileged_userns"
execpath="/usr/bin/unshare"
apparmor="DENIED" operation="capable" profile="unprivileged_userns"
comm="unshare" capability=21 capname="sys_admin"
```

Damit ist die AppArmor-Ursache des fehlgeschlagenen Host-UID-Mappings bestätigt.
Die Verweigerung betrifft die Capability im neuen User-Namespace; sie begründet
keine Empfehlung, dem Entwicklungscontainer CAP_SYS_ADMIN zu geben.

Der Containerfehler bleibt davon getrennt: Dort scheitert bereits die
Namespace-Erzeugung unter `docker-default` und aktivem Seccomp. Eine Freigabe
für das Hostprogramm `/usr/bin/unshare` behebt diesen Containerpfad nicht.
Auch ein Hostprofil für `/usr/bin/bwrap` allein ist kein Nachweis, dass das
im Container laufende Bubblewrap unter seinem Containerprofil funktionieren wird.

Für eine Containerlösung sind ein ausdrücklich geprüftes AppArmor-Profil mit
User-Namespace-/Sandbox-Mount-Rechten und ein passendes Seccomp-Profil vorzubereiten.
Sie müssen die vorhandenen übrigen Beschränkungen erhalten und opt-in sein.
Die Hostinstallation eines AppArmor-Profils und ein Containerstart mit veränderten
Sicherheitsprofilen benötigen vor Ausführung die konkrete Freigabe gemäß AGENTS.md.
Keine globale Abschaltung des Userns-Schutzes, kein `--privileged`, kein pauschales
CAP_SYS_ADMIN und keine unconfined-Profile als Produktionslösung.

Abnahme nach einer freigegebenen Profilintegration: Namespace-Probe, realer
Sandbox-Smoke einschließlich Schreib-/Netzwerkgrenzen und echte Headless-Prozesse.
Erst danach kann ein separat autorisierter Modell-Smoke folgen. Der aktuelle
Status bleibt BLOCKED; die bestätigte Diagnose ersetzt diese Prüfungen nicht.

## Vorbereitete opt-in Profile

Die konkreten [Profile und Freigabeschritte](../../template/docs/security.md)
liegen unter `infra/security/`. Der Generator übernimmt den aktuellen Projektdienst
und erzeugt ein separates Compose-Override; die Standardkonfiguration wird nicht
verändert. Die Basis ist ein festgeschriebener Moby-Profiles-Quellstand mit Lizenz
und SHA-256-Nachweisen, kein Export des derzeit installierten Daemonprofils.

Früherer Vorprüfungsstand: sechs Policy-/Generatortests erfolgreich, AppArmor-Syntaxprüfung mit
Parser 4.1.0 im separaten Build und `--skip-kernel-load --skip-cache` erfolgreich,
Compose-Merge mit beiden security_opt-Einträgen erfolgreich. Keine Hostprofile geladen,
kein Container mit diesen Profilen gestartet. Reale Isolation unter den neuen
Profilen, mögliche procfs-Maskierungsblocker und Modellaufrufe bleiben ungeprüft.

## Aktualisierter Laufzeitstand vom 25. Oktober 2026

Das AppArmor-Profil ist nach Freigabe auf dem Testhost geladen. Mit den normalen
Docker-procfs-Maskierungen scheitert der Runner an `VFS: Mount too revealing`.
Ein separat freigegebener Vergleichstest nahm ausschließlich die Docker-Maskierungen
und Schreibschutz-Mounts unter `/proc` aus; sämtliche `/sys`-Maskierungen blieben
erhalten. Dabei wurde das private Runner-Home nach `/tmp/delivery-home` verlegt,
damit dessen Mountpunkt im privaten tmpfs angelegt werden kann.

Unter diesen Bedingungen bestanden alle 13 realen Smoke-Prüfungen, einschließlich
Schreibgrenzen, Netzwerksperre und Headless-Hilfe aller drei Harnesses. Details und
Image-ID stehen in der [Profil-Dokumentation](../../template/docs/security.md).
Es gab keine Modellaufrufe. Der Entwicklungscontainer und das Compose-Override
haben die procfs-Ausnahme nicht erhalten; deren Status bleibt BLOCKED.
