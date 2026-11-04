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

Ergänzung für die [versionierte Generierung](template-releases.md):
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
  22 Fehler. [Gesamtlauf](checks/template-unittest.log). Vor Änderungen wurden
  mit demselben Befehl am unveränderten Ausgangsstand 453 Tests mit 22 Fehlern
  ausgeführt: [Baseline](checks/template-baseline-unittest.log).
  Fehler-IDs einschließlich Unterfällen und Assertion-Meldungen sind identisch:
  [maschineller Vergleich](checks/template-baseline-comparison.json).
  Die geerbte Rekursionssperre ist ein häufiger Auslöser; sie wurde nicht geändert.
  Auch die alten Kandidatenprotokolle bestätigen 86 erfolgreiche Bereichstests
  und genau diese 22 Gesamttestfehler. Unabhängige Fehler wurden nicht repariert.
- Abschließender gezielter Lauf: 87 Tests erfolgreich, einschließlich zusätzlichem
  Root-Compose-Adaptertest und der vorhandenen VM-Verhaltenstests:
  [Bereichstests](checks/template-targeted.log).
- Shellsyntax für die drei kanonischen Shellskripte und ihre drei regulären
  Root-Adapter, vollständiger Inventarabgleich, Symlinkvergleich gegen HEAD,
  unveränderte Steuerungsdateien und `git diff --check` erfolgreich:
  [statische Prüfungen](checks/template-static.log).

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
[aktuelle Bereichsprotokolle](checks/skill-adapters-targeted.log).
Der zugewiesene Gesamtlauf und sein Vergleich mit den unveränderten alten
Protokollen sind in [Gesamtlauf](checks/skill-adapters-unittest.log) und
[Fehlervergleich](checks/skill-adapters-comparison.json) dokumentiert.
Aktuell wurden 469 Tests ausgeführt; die 22 Fehler stimmen hinsichtlich IDs,
Unterfällen und Assertion-Meldungen mit der Baseline (453 Tests), dem bisherigen
revidierten Stand (463 Tests) und dem früheren Kandidaten (460 Tests) überein.
Es wurden keine zusätzlichen Fehler festgestellt. Der frühere Bereichsnachweis
mit 86 erfolgreichen Tests ist im Kandidatenprotokoll ebenfalls bestätigt.
[Aktuelle statische Prüfungen](checks/skill-adapters-static.log) bestätigen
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
