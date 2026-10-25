# Optionale Profile für agent-delivery

**Opt-in; Laufzeit-Smoke mit separat freigegebener procfs-Ausnahme bestanden.** Ziel ist ein
Linux-x86_64-Docker-Host mit AppArmor ABI 4 und Kernel-Usernamespace-Unterstützung.
Der normale Compose-Start verwendet weiterhin die bisherigen Docker-Profile.
Die Profile gelten für den ganzen Entwicklungscontainer, nicht nur für Bubblewrap.
Sie erweitern dessen erlaubte Kernel-Angriffsfläche; das ist eine bewusste Ausnahme.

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

Die folgenden Befehle sind **nur Vorschläge zur Prüfung und Freigabe**. Sie wurden
nicht ausgeführt. Die ersten beiden installieren/laden ein neues Hostprofil;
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
