# Template-Entwicklung

## Quellgrenzen

| Pfad | Zuständigkeit |
| --- | --- |
| `template/infra/`, `template/docker-compose.yml`, `template/Makefile`, ausgewählte Skills | Kanonische auslieferbare Laufzeitquellen |
| `template/project/`, `.devcontainer/`, `.env.example`, `AGENTS.md`, README | Generierte Projektbasis; im Zielprojekt anpassbar |
| Root-`Makefile`, `docker-compose.yml`, `infra/`, Python-Skilleinstiege | Entwicklungsadapter auf `template/`; keine zweite Implementierung |
| Root-`.devcontainer/`, `.agents/skills/openspec-*`, Providerintegration | Entwicklungswerkzeuge |
| `tests/`, `requirements-dev.txt`, `tools/`, `copier.yml`, `docs/`, `openspec/` | Entwicklung und Releases; nicht ausliefern |
| `.env`, `.local/`, `.venv/`, `.agent-delivery/`, `node_modules/` | Lokaler Zustand; nicht ausliefern |

- Copier verwendet `_subdirectory: template`; neue Projekte erhalten keine Quellhistorie.
- Root-Compose: `extends` auf den kanonischen Service, Build-Kontext `./template`, Workspace Root.
- Root-Make: Include `template/infra/devenv.mk`; `bootstrap` baut das separate Toolchain-Image.
- Python-Adapter laden kanonischen Code. Telegram bindet den expliziten Projektroot;
  VM- und Entwicklungscontaineradapter übergeben den Entwicklungsroot explizit.
- Neue Projekte initialisieren OpenSpec selbst; Delegation benötigt native Agentenwerkzeuge,
  commit und separat verfügbares review-agent.
- `.env.example.jinja` bindet den Klartext ein und setzt den Projektnamen.
  Nur `.jinja` wird gerendert; Go-/Docker-Templateklammern bleiben unverändert.
- Projektanpassungen: `project/packages.txt`, `project.mk`, `compose.project.yml`.
- Keine neuen Symlinks oder parallelen Laufzeitimplementierungen.

## Docker-Build

Kontext: `template/`; Dockerfile: `infra/Dockerfile`.

| COPY-Quelle relativ zum Kontext | Ziel |
| --- | --- |
| `infra/agent-tools/{smoke,sandbox-smoke,sandbox}.py` | `/opt/agent-tools/` |
| `infra/security/runtime-check.py` | `/opt/agent-tools/runtime-check.py` |
| `.agents/skills/delegate-change/scripts/delegate-telegram.py` | `/usr/local/bin/delegate-telegram` (0755) |
| `project/packages.txt` | `/tmp/project-packages.txt` |
| `infra/entrypoint.sh` | `/usr/local/bin/dev-entrypoint` |
| `infra/docker-session.sh` | `/usr/local/libexec/docker-session` |

Node und npm kommen aus `node:24-bookworm-slim`. Externe Buildabhängigkeiten:
CORE_IMAGE, Debian-/Docker-APT-Quellen und npm. Das Image installiert OpenCode,
OpenSpec, Codex, Claude Code und DeepSeek Harness. Bewegliche Images und Pakete
machen den Imagebau nicht reproduzierbar; ein reproduzierbarer Renderbaum ist
kein reproduzierbares Image.

## Temporäre Host-Toolchain

Unterstützter Einstieg: POSIX-Shell auf einem Linux-Host, vorhandener Checkout,
Make, Docker-CLI und lokaler Docker-Daemon. Host-Python, Git und Copier sind für
die Toolchainoperationen nicht nötig. Containeraufrufe mit abweichenden Hostpfaden
und Remote-Daemons sind kein unterstützter Einstieg. Der Starter verwendet die
POSIX-Hilfsprogramme `id`, `dirname`, `basename`, `sed` und `pwd`.

| Hosttarget | Ausführung |
| --- | --- |
| `make bootstrap` | Toolchain-Image vorbereiten |
| `make generate NAME=… REF=… OUT=… [SOURCE=…]` | Versioniertes Projekt erzeugen |
| `make release NAME=… REF=… OUT=… [SOURCE=…]` | Releasebundle erzeugen |
| `make check`, `make test`, `make test-plain` | Vorhandene Prüfungen im Toolchaincontainer |
| `make build`, `make up`, `make init`, `make host-check` | Bestehende Entwicklungsumgebung; eigene Hostvoraussetzungen |

Jede Toolchainoperation baut zuerst `devenv-template:toolchain` über den Docker-
Buildcache. Das Dockerfile `tools/toolchain.Dockerfile` nutzt als Kontext den
Checkoutroot; seine spezifische Ignore-Datei erlaubt ausschließlich die benötigten
Buildinputs. `.git`, `.env`, lokale Secrets und Projektinhalte gehen nicht an den
Builder. Downloads von Python-/Docker-Basisimages, Debian-Paketen und Python-
Abhängigkeiten benötigen Netzwerk. Der Cache vermeidet wiederholte Installation;
bewegliche Basisimages und Systempakete sind nicht vollständig reproduzierbar.

Die entsprechenden direkten Hostaufrufe lauten:

```sh
sh tools/template-toolchain.sh bootstrap
sh tools/template-toolchain.sh check
# Einzelprüfung mit denselben Rechten und Mounts:
sh tools/template-toolchain.sh run python -m unittest tests.test_copier_releases -v
```

Der Starter startet `docker run --rm --init --user UID:GID` ohne festen
Containernamen, Docker-Socket, Geräte, zusätzliche Capabilities oder Host-Namensräume. Parallele
Aufrufe verwenden getrennte Container; Dockerfehler und Prozessstatus bleiben
sichtbar. Der Starter ersetzt sich durch die Docker-CLI, sodass Signale diese
erreichen. Der Docker-Initprozess leitet Signale an Python weiter und räumt
Kindprozesse auf; Python läuft dadurch nicht als signalignorierender PID 1.
HOME, Renderdaten und temporäre Dateien liegen unter `/tmp` im
entfernten Container; Bytecode wird nicht im Checkout geschrieben. Eine bestehende
lokale `.venv` bleibt erhalten und wird vom Standardablauf nicht verwendet.

Checkout und lokale Quelle werden mit ihren aufgelösten absoluten Pfaden readonly
eingebunden. Ausschließlich der neue oder vorhandene leere Zielordner wird unter demselben
Pfad read-write eingebunden. Der Starter lehnt Überlappungen in beiden Richtungen
ab, auch über Symlinks. Ein separater Ausgabeparent außerhalb aller Quellen ist
der Standard. Mounts direkt auf `/tmp` sowie auf oder unter
`/tmp/toolchain-home` werden vor dem Build abgewiesen, damit interne temporäre
Daten im Container bleiben. `OUT=/tmp/mein-projekt` ist möglich, da nur der Zielordner eingebunden wird. Relative Pfade beziehen sich auf den
Repositoryroot; fehlende Parents werden nicht automatisch angelegt. In `OUT`
werden `~` und der führende Präfix `~/` durch das Host-`HOME` ersetzt;
`~benutzer` wird nicht erweitert. Alternativ `OUT="$HOME/prj/mein-projekt"`
verwenden. Pfade mit
Leerzeichen, Kommas, Anführungszeichen und Shellsonderzeichen bleiben einzelne
Argumente. Ein temporärer NSS-Benutzereintrag unterstützt beliebige Host-UIDs
ohne Änderung von `/etc/passwd`. Dateibesitz entspricht der Host-UID/GID;
der Hostbenutzer benötigt
Zugriff auf die Quelle und Schreibrechte im Ausgabeparent.

Lokale Git-Worktrees und getrennte Git-Verzeichnisse bleiben verwendbar: Der
Starter liest `.git`-Verweisdateien und `commondir` ohne Host-Git und bindet die
benötigten externen Metadaten unter ihren absoluten Pfaden readonly ein. Auch
diese Verzeichnisse sind vor überlappenden Ausgabeparents geschützt. Der
persistierte `_src_path` bleibt der lokale Quell- bzw. Worktreepfad.

Das Toolchain-Image enthält Git und den OpenSSH-Client für SSH-Quelladressen.
Git `safe.directory` gilt ausschließlich für die explizite lokale Quelle.
Private Quellen können als lokaler Checkout oder über SSH verwendet werden.
Bei `SOURCE=git@host:pfad`, `ssh://…` oder `git+ssh://…` benötigen `generate`
und `release` einen laufenden Host-SSH-Agenten mit gültigem `SSH_AUTH_SOCK`
und eine lesbare `$HOME/.ssh/known_hosts`. Beide werden schreibgeschützt
unter `/run/host-ssh-agent` bzw. `/run/host-ssh-known-hosts` eingebunden.
Der Container erhält `SSH_AUTH_SOCK=/run/host-ssh-agent`; Git verwendet
`BatchMode=yes`, `StrictHostKeyChecking=yes` und die eingebundene Hostdatei.
Fehlende Voraussetzungen werden vor dem Imagebau gemeldet. Unbekannte oder
geänderte Host-Schlüssel werden abgewiesen; den Schlüssel zuerst auf dem Host
prüfen und bestätigen, beispielsweise mit `ssh -T git@gitlab.com`.
Private Schlüssel und die SSH-Konfiguration des Hosts werden nicht eingebunden.
HTTPS-Quellen und lokale Checkouts erhalten keinen Agent-Zugriff.
Für spätere Updates muss die gespeicherte Quelladresse dauerhaft verfügbar bleiben.

## Copier und Generierung

Im Toolchain-Image: Python ≥3.10, Git ≥2.27, Copier exakt **9.19.1**.
Pin: `requirements-dev.txt`, `copier.yml`, Releasewerkzeug und Updateprüfer.
Versionsänderungen benötigen angepasste Pins und Lebenszyklustests.
`_min_copier_version` sperrt ältere Versionen; nur der Wrapper erzwingt den exakten Pin.

```sh
make bootstrap
mkdir -p /tmp/template-ausgaben
make generate NAME=mein-projekt REF=v1.0.0 OUT=/tmp/template-ausgaben/mein-projekt
# Dauerhafte öffentliche Quelle statt des lokalen Checkoutpfads:
make generate NAME=anderes-projekt REF=v1.0.0 OUT=/tmp/template-ausgaben/anderes-projekt \
  SOURCE=https://example.org/team/template.git
```

| Eingabe | Vertrag |
| --- | --- |
| `SOURCE` | Optional: Git-URL ohne Credentials oder lokales Repository; Standard ist der absolute Checkoutpfad |
| `REF` | Explizites stabiles `vMAJOR.MINOR.PATCH`; kein HEAD-Fallback |
| `NAME` | `[a-z0-9][a-z0-9_-]*`; mindestens ein Zeichen |
| `OUT` | Neuer oder vorhandener leerer Ordner; belegte Ordner und Symlinks werden mit Pfadangabe abgelehnt; Parent muss existieren |

Fehlende Pflichtparameter werden vor dem Imagebau mit Aufrufhilfe abgewiesen.
Ungültige Namen und falsche Generatorversionen werden vor Projektänderungen
abgelehnt. Rendern erfolgt temporär außerhalb der Quelle. `.copier-answers.yml`
enthält `_src_path`, `_commit`, `_source_commit` und `project_name`; lokale
Quellpfade bleiben ohne nachträgliches Umschreiben der Metadaten erhalten.
Keine Secrets als Antworten. Keine automatische Git-Initialisierung, Copier-Tasks,
Migrationen, Jinja-Erweiterungen oder `--trust`.

Tags sind unveränderlich. Fehler durch ein neues Release beheben, nie umtaggen.
`v1.0.0` bleibt ein Beispieltag; die Beispiele setzen vorhandene geprüfte Tags
voraus und veröffentlichen keine Releases. Die separate Initialisierung und der
Start der generierten Entwicklungsumgebung stehen im [Root-Quickstart](../README.md).

## Releasebundle

```sh
mkdir -p /tmp/template-ausgaben
make release NAME=mein-projekt REF=v1.0.0 OUT=/tmp/template-ausgaben/mein-projekt-release
cd /tmp/template-ausgaben/mein-projekt-release
sha256sum --check mein-projekt-v1.0.0.sha256
mkdir ../mein-projekt-aus-archiv
tar -xzf mein-projekt-v1.0.0.tar.gz -C ../mein-projekt-aus-archiv
```

| Datei | Inhalt |
| --- | --- |
| `*.tar.gz` | Frisch gerenderter Projektroot einschließlich versteckter Dateien und Copier-Metadaten |
| `*.manifest.json` | Quelle, Commit, Ref, Generatorversion, Antworten, Inventar mit Modi und SHA-256 |
| `*.sha256` | Prüfsummen für TAR und Manifest |

Das Werkzeug vergleicht alle Archivpfade, Typen, Modi und Inhaltshashes mit dem
Renderbaum. Links und Spezialdateien werden abgelehnt. Relative Archivpfade ohne
Hüllordner; Dateimodi 0644/0755, Verzeichnisse 0755. TAR-Besitzer und Zeitstempel
sowie GZip-Zeitstempel sind normalisiert. Identische Quelle und Antworten mit
identischer Werkzeugversion ergeben identische Bäume und Bundlebytes.

Archivnutzer initialisieren eigenes Git und versionieren `.copier-answers.yml`.
Updates und Altprojektmigration: [Projektanleitung](../template/README.md#eigene-git-historie-und-vorlagenupdates).
Upload, Releaseveröffentlichung und reale Projektmigration sind separate Aufträge.

## Verifikation

```sh
make bootstrap
make check
# Einzelne Bereiche:
sh tools/template-toolchain.sh run python -m unittest tests.test_template_boundary -v
sh tools/template-toolchain.sh run python -m unittest tests.test_copier_releases -v
sh tools/template-toolchain.sh run python -m unittest tests.test_template_update -v
```

- Boundary: isolierte Kopie, COPY-Eingaben, Links, Auslieferungsgrenzen, Adapter,
  Erweiterungspunkte, Shell-/tmux-Umgebung einschließlich Sonderzeichen.
- Copier: validierte Namen, Pin, Herkunft, Ausschlüsse, Modi, Archive und Prüfsummen;
  zwei lokale Tags, lokale Änderungen/Löschungen, Konflikte, Wiederholungsupdate.
- Update: saubere Basis, Konflikte, Wiederaufnahme, Migration samt Probeupdate,
  Submodule, Releasealiase und Major-Grenzen.
- Fixtures erstellen Commits und Tags ausschließlich in temporären Repositories.
- `tools/toolchain-checks.mk` ist der interne Einstieg ohne Dockerrekursion.
- Runner-Tests verwenden eine isolierte Docker-Attrappe für Argumente, Mounts,
  Fehlerstatus und `--rm`. Dies beweist keine reale Containerentfernung.
- Die Live-Toolchainintegration ist standardmäßig sichtbar ausgelassen; auf einem
  geeigneten Host ausdrücklich mit `TOOLCHAIN_DOCKER_TESTS=1 python3 -m unittest
  tests.test_template_toolchain.ToolchainDockerTests -v` starten (hierfür lokal die
  Testabhängigkeiten bereitstellen). Sie prüft Tags, Herkunft, UID/GID, vorhandene
  Ziele, Quellschutz, Bundle und Prüfsummen einschließlich eines echten lokalen
  Worktrees über den Hoststarter. Ein zweiter Livetest prüft SIGTERM bis zur
  Containerentfernung mit einem laufenden Pythonprozess.
- Bubblewrap-Livetests weisen fehlende Produktionspolicies als Skip aus. Diese
  Skips gelten nicht als Live-Sandboxnachweis; es werden keine Rechte hinzugefügt.
- Compose-Konfigurationsprüfung ersetzt keinen Imagebau oder Live-Sandboxnachweis.
- Hostprüfung nach Freigabe: Build, Start, Runtimecheck, Socket-Rechte/GID,
  Shell/tmux, VS Code; VM-Konsole und Persistenz separat prüfen.

Historische Workerfehler durch `AGENT_DELIVERY_WORKER` und nicht im Sandboxbaum
sichtbare `/tmp`-Interpreter sind im [Prüfarchiv](checks/history.md) dokumentiert.
Private Testabhängigkeiten gegebenenfalls per `PYTHONPATH` einbinden; nicht den
externen venv-Interpreter über PATH in Bubblewrap-Tests einschleusen. Keine
Rekursionssperre oder Sicherheitskontrolle zum Bestehen eines Tests abschwächen.

Die generische Bubblewrap-Policy liegt unabhängig vom Delegations-Skill unter
`template/infra/agent-tools/sandbox.py`; Runtimechecks verwenden den eigenständigen
Sandbox-Smoke. Transporttests testen Telegram isoliert ohne Credentials/Provideraufrufe.
Bei dieser Umstellung wurden Botidentität, fehlender Webhook, explizite neue
Threadbindung und eine tatsächlich versandte Statusmeldung live geprüft.
Eine neue freie Nutzernachricht wurde live empfangen, von der Codex-Queue
angenommen und in der aktiven Sitzung gelesen, beantwortet und bestätigt.
Ein Resume nach beendeter Sitzung wurde nicht separat live geprüft.
Für die frühere Delegationsumstellung wurden weder Entwicklungsimagebau noch
privilegierter Container-Laufzeitnachweis ausgeführt. Der alte Runner und seine
ausschließlich zugehörigen Tests
sind entfernt; private Altdaten und historische Prüfprotokolle bleiben erhalten.

### Toolchain-Prüfstand dieser Änderung

Der Imagebau einschließlich Copier-Pinprüfung und ein Aufruf mit beliebiger
UID/GID (`12345:12345`) samt Benutzerauflösung wurden erfolgreich geprüft.
Der erste direkte Lauf im Toolchain-Image mit readonly Checkout bestand mit
160 Tests und vier sichtbaren Skips: drei Bubblewrap-Prüfungen ohne verfügbare
Produktionspolicies sowie die damalige Hoststarter-Liveintegration. Nach dem
Review bestanden 13 isolierte Runner-Tests einschließlich Git-Metadatenmounts
und deren Ausgabeschutz. Die zwei aktuellen Hoststarter-Livetests bleiben
standardmäßig sichtbar ausgelassen. Ein direkter nichtprivilegierter Docker-
Signaltest mit `--rm --init --user 1000:1000` und laufendem Pythonprozess
bestätigte: SIGTERM an die Docker-CLI ergibt Status 143 innerhalb von zehn
Sekunden; anschließend existiert der Container nicht mehr. Die Shellsyntaxprüfung
bestand; der Prüfcontainer wurde entfernt. Die Copier-Lebenszyklustests einschließlich Release A → B mit
lokaler Anpassung bestanden ebenfalls. Der direkte native Gesamtlauf in der
restriktiven Agentensitzung scheiterte an fehlenden Python-Abhängigkeiten und
verbotenen Unix-/TCP-Sockets; das sind keine erfolgreichen Containerprüfungen.
Die anschließende manuelle Abnahme auf einem passenden lokalen Docker-Host
wurde vom Nutzer als erfolgreich bestätigt: `make bootstrap` und `make check`
bestanden mit 164 Tests, fünf sichtbaren Skips und erfolgreicher Shellsyntaxprüfung.
Die opt-in Hoststarter-Livetests wurden dabei weiterhin ausgelassen.

Für die manuelle Generierung und das Releasebundle verwendete der Nutzer ein
temporäres Fixture-Tag `v1.0.0` mit Quellcommit
`111ad70aef52e8aef0f0361b6c7bac2a31acc4cd`. Die erzeugten Antworten enthielten
den korrekten lokalen Quellpfad und Commit; UID/GID `1000:1000` entsprachen dem
Hostbenutzer. Das Projekt enthielt kein `.git`. Archiv und Manifest bestanden
die SHA-256-Prüfung. Ein bestehendes Ausgabeziel wurde abgewiesen; die Datei
mit dem Inhalt `Eigene Anpassung` blieb erhalten. Auch die Generierung aus einem
verknüpften Worktree lieferte den korrekten Worktreepfad und denselben Commit;
der Vergleich der erzeugten Makefiles mit `cmp` war erfolgreich. Die abschließende
Containerliste für das Toolchain-Image war leer. Damit sind die manuellen
Hostnachweise für Tasks 2.2 und 4.1 laut Nutzerabnahme abgeschlossen.

## Dokumentpflege

Root-README: Quickstarts und Navigation. `docs/development.md`: Entwicklung und
Releases. Ausgelieferte Anleitungen: `template/README.md`, `template/docs/security.md`.
Prüfgeschichte: `docs/checks/history.md`; Rohprotokolle daneben. Neue Betriebsdetails
im passenden Abschnitt ergänzen statt eine weitere Statusdatei anzulegen.

Skill- und Provideranweisungen sowie OpenSpec-Specs behalten ihre Werkzeugpfade.
Historische Pfadnamen und Ergebnisstände sind im Prüfarchiv ausdrücklich als
historisch gekennzeichnet. Aktuelle Markdown-Links auf verschobene Dokumente nachführen.
