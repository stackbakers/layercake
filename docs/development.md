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
- Root-Make: Include `template/infra/devenv.mk`; `bootstrap` installiert Testabhängigkeiten.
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

## Copier und Generierung

Python ≥3.10, Git ≥2.27, Copier exakt **9.19.1**.
Pin: `requirements-dev.txt`, `copier.yml`, Releasewerkzeug und Updateprüfer.
Versionsänderungen benötigen angepasste Pins und Lebenszyklustests.
`_min_copier_version` sperrt ältere Versionen; nur der Wrapper erzwingt den exakten Pin.

```sh
make bootstrap
.venv/bin/python tools/template-release.py generate \
  --source /absoluter/pfad/zur/quelle --ref v1.0.0 \
  --project-name mein-projekt --output /tmp/mein-projekt
```

| Eingabe | Vertrag |
| --- | --- |
| `--source` | Git-URL ohne Credentials oder lokales Repository; lokale Pfade werden absolut gespeichert |
| `--ref` | Explizites stabiles `vMAJOR.MINOR.PATCH`; kein HEAD-Fallback |
| `--project-name` | `[a-z0-9][a-z0-9_-]*`; mindestens ein Zeichen |
| `--output` | Neuer Ordner, auch leere bestehende Ordner werden abgelehnt; Parent muss existieren |

Ungültige Namen und falsche Generatorversionen werden vor Projektänderungen
abgelehnt. Rendern erfolgt temporär außerhalb der Quelle; `TMPDIR` entsprechend
wählen. `.copier-answers.yml` enthält `_src_path`, `_commit`, `_source_commit`
und `project_name`. Keine Secrets als Antworten. Keine automatische Git-Initialisierung,
Copier-Tasks, Migrationen, Jinja-Erweiterungen oder `--trust`.

Tags sind unveränderlich. Fehler durch ein neues Release beheben, nie umtaggen.
Für verteilte Archive eine dauerhaft erreichbare Quelladresse verwenden.
Die Beispiele setzen vorhandene geprüfte Tags voraus und erstellen keine Releases.

## Releasebundle

```sh
.venv/bin/python tools/template-release.py release \
  --source /absoluter/pfad/zur/quelle --ref v1.0.0 \
  --project-name mein-projekt --output /tmp/mein-projekt-release
cd /tmp/mein-projekt-release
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
.venv/bin/python -m unittest discover -s tests -p test_template_boundary.py -v
.venv/bin/python -m unittest discover -s tests -p test_copier_releases.py -v
.venv/bin/python -m unittest discover -s tests -p test_template_update.py -v
```

- Boundary: isolierte Kopie, COPY-Eingaben, Links, Auslieferungsgrenzen, Adapter,
  Erweiterungspunkte, Shell-/tmux-Umgebung einschließlich Sonderzeichen.
- Copier: validierte Namen, Pin, Herkunft, Ausschlüsse, Modi, Archive und Prüfsummen;
  zwei lokale Tags, lokale Änderungen/Löschungen, Konflikte, Wiederholungsupdate.
- Update: saubere Basis, Konflikte, Wiederaufnahme, Migration samt Probeupdate,
  Submodule, Releasealiase und Major-Grenzen.
- Fixtures erstellen Commits und Tags ausschließlich in temporären Repositories.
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
Ein Imagebau und der privilegierte Container-Laufzeitnachweis wurden nicht ausgeführt. Der alte Runner und seine ausschließlich zugehörigen Tests
sind entfernt; private Altdaten und historische Prüfprotokolle bleiben erhalten.

## Dokumentpflege

Root-README: Quickstarts und Navigation. `docs/development.md`: Entwicklung und
Releases. Ausgelieferte Anleitungen: `template/README.md`, `template/docs/security.md`.
Prüfgeschichte: `docs/checks/history.md`; Rohprotokolle daneben. Neue Betriebsdetails
im passenden Abschnitt ergänzen statt eine weitere Statusdatei anzulegen.

Skill- und Provideranweisungen sowie OpenSpec-Specs behalten ihre Werkzeugpfade.
Historische Pfadnamen und Ergebnisstände sind im Prüfarchiv ausdrücklich als
historisch gekennzeichnet. Aktuelle Markdown-Links auf verschobene Dokumente nachführen.
