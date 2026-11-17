# Explicit sandbox compatibility mode

This document applies only after selecting `mode: sandbox` in `.devenv.json`
and consciously configuring the reviewed host profile. The ordinary Compose
mode does not load this policy or require AppArmor. Never silently fall back
when sandbox verification fails. Run host setup only with concrete privileged
authorization; retain persistent volumes when replacing containers.

# Sicherheitsprofile

## Quickstart

Host: Linux x86_64, AppArmor ABI 4 mit Parser, Kernel-Usernamespaces, Python 3,
Make und Docker Compose ≥2.24. Rootless Docker und Docker Desktop sind nicht validiert.
Ein verfügbares Debian-Basisimage mit Nicht-root-Benutzer bereitstellen.

Nach Prüfung und ausdrücklicher administrativer Freigabe auf dem Docker-Host:

```sh
sudo sh infra/security/install-host.sh
make init
make host-check
make up
```

`install-host.sh` prüft Syntax, installiert/lädt ausschließlich
`/etc/apparmor.d/devenv-agent-delivery-v1`; abweichende vorhandene Profile werden
abgelehnt. Identische Profile nach Hostneustart erneut ladbar. Keine Änderung an
globalen Sysctls oder `docker-default`. Make/VS Code installieren keine Hostprofile.

## Regulärer Template-Start

- `host-check`: Plattform und Docker-AppArmor-Unterstützung; kein Containerstart.
  Ob das benannte Profil geladen ist, prüft Docker beim Start.
- Compose erzeugt einen gestoppten Prototyp. Die Engine übernimmt Image-ID,
  Mounts, Ports, Netzwerke, Umgebung und Compose-Labels.
- Gleichnamiger Entwicklungscontainer mit AppArmor/Seccomp und gezielter
  procfs-Ausnahme; kein zusätzlicher Sandboxcontainer, kein ungeschützter Fallback.
- Unabhängige Services zuerst `up --no-start --no-deps`; direkte/indirekte
  Abhängige nach der Engine-Erstellung. Bei Austausch neu erstellen, damit
  Namespaceverweise den endgültigen Container verwenden.
- Compose startet mit `--no-recreate --no-build`; Healthchecks und
  Abhängigkeitsreihenfolge bleiben erhalten. Weitere Images vorher bauen/ziehen.
- Aktives AppArmor-Profil und beide Bubblewrap-Policies werden geprüft.
  Fehler stoppen den Entwicklungscontainer.
- Fingerprint bindet Image, Compose und Richtlinien; geänderte Konfiguration
  benötigt bewussten Austausch auf dem Host:

```sh
make stop
make recreate
```

Kein Force, keine Volume-Löschung. Die beschreibbare Container-Rootschicht geht
beim Austausch verloren. Anonyme Volumes bei gleichem Ziel wiederverwenden;
explizit geänderte benannte Volumes respektieren. Fehlende benötigte Volumes
führen zum Abbruch statt zu leeren Ersatzvolumes.

| Datei | Zweck |
| --- | --- |
| `.local/dev-container/previous-inspect.json` | Bisherige Containerkonfiguration |
| `.local/dev-container/request.json` | Neue Engine-Anfrage |
| `.local/dev-container/replacement.json` | Ursprüngliche Volume-Zuordnung für Wiederaufnahme |

Dateien: Modus 0600, potenziell Secrets; nicht veröffentlichen. Ein Prozesslock
verhindert parallele Erstellungen. Nach unterbrochenem Austausch `make up` erneut
aufrufen. Den Wiederaufnahmestand nicht löschen; Entfernung erst nach bestandenem
Runtimecheck. Keine veralteten Image-IDs aus anderen Projekten verwenden.

## Optional editor access

The generated project does not require or ship a Dev Container configuration.
An optional project-owned editor adapter may attach to the same Compose service
after `make up`; it must not independently recreate the Engine container with
Docker defaults. Configure any editor post-start check explicitly as
`python3 /opt/agent-tools/runtime-check.py`. Rebuild via `make stop` and
`make recreate`, then reconnect the editor.

Compose services, mounts and runtime options remain in the project Compose files.
`.devenv.json` supplies the ordered `compose_files` list, relative to project root;
`COMPOSE_FILE` explicitly overrides this selection. No Devcontainer/JSONC parsing
or editor feature installation is part of the runtime controller.
`DOCKER_CMD='docker --context name'` may select a local Unix endpoint; Engine
and CLI use the same connection. SSH/TCP is unsupported for this compatibility
workflow. Commands remain argument lists, never evaluated shell strings.

## Migration vom separaten Testcontainer

Alten `<projekt>-sandbox` auf dem Host bewusst stoppen; anschließend
`make stop`, `make recreate`, Reopen. Parallelbetrieb mit gemeinsamem Home
wird abgelehnt. Der alte Testcontainer wird nicht automatisch gelöscht.

## Quellen und Umfang

Basis: Moby Profiles Commit `4b8214fc4971e06172938a1f1554ccff6647ee80`.
Originale, Quellenbeleg und Apache-2.0-Lizenz unter
[infra/security/upstream](../infra/security/upstream/LICENSE).
[Seccomp-Basis](https://github.com/moby/profiles/blob/4b8214fc4971e06172938a1f1554ccff6647ee80/seccomp/default.json),
[AppArmor-Basis](https://github.com/moby/profiles/blob/4b8214fc4971e06172938a1f1554ccff6647ee80/apparmor/template.go),
[Bubblewrap 0.12.0](https://github.com/containers/bubblewrap/blob/v0.12.0/bubblewrap.c).
Kein Export der installierten Docker-Version; bei Updates Basis und Mountflags vergleichen.
`infra/security/prepare.py` erzeugt Profile offline.

- Seccomp: ERRNO-Default und Basisregeln; amd64-Ergänzungen für clone mit NEWUSER
  und begrenzten Flags, unshare NEWUSER/NEWPID, mount, umount2 und pivot_root.
- Keine zusätzlichen Container-Capabilities und kein allgemeines clone3/setns/bpf/ptrace-Allow.
- Seccomp prüft keine Pfade/Namespacebesitzer; AppArmor und Kernelrechte begrenzen Mounts.
- AppArmor: Basisverbote für proc/sys, sysfs und gefährliche Socketfamilien;
  ABI 4 mit `userns,`, explizite Unix-Sockets sowie Bind-, Remount-, Propagation-,
  tmpfs-, proc- und devpts-Regeln. Breite Bind-Zielpfade wegen frei wählbarer Workspaces.
- `rprivate` auf `/oldroot/` nach pivot_root; Varianten mit relatime/noatime/nodiratime
  und `silent` berücksichtigen Bubblewrap-Mountflags.
- Gezielte procfs-Ausnahme im Engine-Start; andere Docker-Pfadmaskierungen bleiben.
  Kein allgemeines `systempaths=unconfined` als Fehlerumgehung.
- Die erweiterten Kernelrechte gelten für den gesamten Container, nicht nur Worker.
  Worker-Mountkonfiguration und Umgebungsfilter bleiben zusätzliche Grenzen.

## Prüfung ohne Aktivierung

```sh
python3 infra/security/prepare.py
apparmor_parser --skip-kernel-load --skip-cache infra/security/apparmor.profile
```

Im Entwicklungsrepository: Profile unter `template/infra/security/`, Test:
`python3 -m unittest discover -s tests -p test_security_profiles.py -v`.

## Verifikation der Integration

Nach Freigabe auf geeignetem Host: Imagebau, Engine-Erstellung, gleiche Service-ID
bei Wiederverwendung, Stop/Start, expliziter Neubau, alle 13 Sandbox-Smokes,
Socket-Rechte/GID und beide Worker-Policies prüfen. VS-Code-Oberfläche, direkte
und indirekte Compose-Abhängigkeiten, anonyme/benannte Volumes sowie fehlendes
Hostprofil separat testen. Lokale Fixturetests ersetzen keinen Live-Nachweis.

Historische Hostabnahmen gelten nur für ihren protokollierten Stand; alte manuelle
Testcontainer-/Engine-Befehle sind kein aktueller Startweg.
Betrieb und Projektanpassung: [Projektanleitung](../README.md).
