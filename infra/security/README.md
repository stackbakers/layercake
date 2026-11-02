# Sicherheitsprofile für agent-delivery

Der reguläre Make-/VS-Code-Start verwendet einen Engine-Container mit gezielter
procfs-Ausnahme. Die Profile gelten für den ganzen Entwicklungscontainer und
erweitern bewusst seine erlaubte Kernel-Angriffsfläche. Ein direkter Compose-Start
verwendet die bisherigen Docker-Profile. Für den allgemeinen Projektstart siehe
[Projektstart](../../README.md#development).

## Quickstart

1. [Hostvoraussetzungen prüfen](#regulärer-template-start) und das Basis-Image
   bereitstellen.
2. Nach administrativer Freigabe auf dem Host `sudo sh infra/security/install-host.sh`
   ausführen. [Wirkung und Grenzen](#regulärer-template-start).
3. Auf dem Host `make init`, `make host-check` und `make up` ausführen; optional
   [VS Code verbinden](#vs-code). Details: [Projektstart](../../README.md#development).
4. Nach Änderungen `make stop` und `make recreate` ausführen; siehe
   [Neuerstellung](#regulärer-template-start) und [Projektverwendung](../../README.md#verwendung).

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
`initializeCommand` ruft auf dem Host `make DOCKER_ACCESS=1 up` auf und wählt
damit ausdrücklich den Docker-Socket-Override. Ein einfaches `make up` lässt
diesen Override aus. Zum Neuerstellen der VS-Code-Variante auf dem Host
`make stop; make DOCKER_ACCESS=1 recreate` verwenden. VS Code verbindet sich mit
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
allgemeine Bedienung und Datenpersistenz stehen unter [Verwendung](../../README.md#verwendung)
und [Persistentes Home](../../README.md#persistentes-home-und-aktualisierungen).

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
Sicherheitsgrenzen: [Runner-Hilfe](../../.agents/skills/delegate-change/references/help.md#infrastrukturprüfungen-über-einen-broker).
