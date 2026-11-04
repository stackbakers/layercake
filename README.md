# Entwicklungsumgebung als Template

Copier-Vorlage für Docker, VS Code Dev Containers und Coding-Agenten.
Auslieferung: `template/`. Repository-Root: Template-Entwicklung.

## Quickstart: Template verwenden

Voraussetzungen: Python ≥3.10, Git ≥2.27, Make, Docker Compose ≥2.24;
lokaler Linux-x86_64-Docker-Host mit AppArmor ABI 4 und Usernamespaces.
SSH-Agent mit gültigem `SSH_AUTH_SOCK` vor `make init` bereitstellen.
Basisimage: Debian mit vorhandenem Nicht-root-Benutzer, standardmäßig
`devenv/core:latest` und `vscode`. UID/GID im Basisimage passend zum Host wählen.

Aus einem Entwicklercheckout, mit geprüftem Release-Tag:

```sh
make bootstrap
.venv/bin/python tools/template-release.py generate \
  --source /absoluter/pfad/zum/template-repository --ref v1.0.0 \
  --project-name mein-projekt --output /tmp/mein-projekt
cd /tmp/mein-projekt
make init
# .env prüfen: COMPOSE_PROJECT_NAME, CORE_IMAGE, USER_NAME, USER_HOME, SSH_AUTH_SOCK
```

`v1.0.0` ist ein Beispiel, kein veröffentlichtes Releaseversprechen.
Ausgabeordner muss neu sein; Parent muss existieren. Quelladresse dauerhaft
verfügbar halten. Kein eingebettetes Passwort oder Token.

Einmal pro Docker-Host nach administrativer Freigabe:

```sh
sudo sh infra/security/install-host.sh
make host-check
make up
make shell                      # alternativ: make tmux
```

VS Code: **Dev Containers: Reopen in Container**. Für Updates eigenes Git anlegen:

```sh
git init
git add .
git commit -m "Initialize generated project"
```

Details: [Projektbetrieb](template/README.md), [Sicherheitsprofile](template/docs/security.md).

## Quickstart: Template entwickeln

Im Repository-Root:

```sh
make bootstrap                  # .venv und requirements-dev.txt
make check                      # unittest und Shellsyntax
make init                       # lokale .env; vorhandene Werte bleiben
# Auf dem geeigneten, eingerichteten Host:
make host-check
make up
```

Root-Compose baut aus `template/`, bindet aber den Repository-Root nach
`/workspace`. Root-Adapter verwenden dieselben Laufzeitquellen wie neue Projekte.
Keine Entwicklungstests oder OpenSpec-Dateien in die Vorlage kopieren.

## Dokumentation

| Thema | Dokument |
| --- | --- |
| Betrieb, Persistenz, Erweiterungen, Shell/tmux, Updates, VMs | [Projektanleitung](template/README.md) |
| Quellgrenzen, Generierung, Releases, Entwicklung und Tests | [Entwicklung](docs/development.md) |
| Hostinstallation, Sicherheitsmodell und Diagnose | [Sicherheit](template/docs/security.md) |
| Historische Abnahmen und unveränderte Rohprotokolle | [Nachweise](docs/checks/history.md) |

Die Projektanleitung und Sicherheitsdokumentation liegen im auslieferbaren
`template/`; nach Generierung sind sie als `README.md` und `docs/security.md`
verfügbar. Entwicklungsdokumentation bleibt unter `docs/` am Repository-Root.

### Betrieb

- Start: `make up`; Konfiguration: `make config`.
- Image-/Konfigurationswechsel: `make stop`, `make recreate` auf dem Host.
- Neue Toolversionen: `make stop`, `make rebuild`, `make recreate`.
- `make down` erhält das Home-Volume; `down -v` löscht Daten.
- VS Code: **Reopen in Container**; Neubau über Make auf dem Host.

### Template-Updates

`$template-update` verwendet versionierte Copier-Metadaten, separate
Updatebranches, Konfliktprüfung und Projektchecks. Copier exakt **9.19.1**;
`COPIER_PYTHON` muss auf dessen Pythoninterpreter zeigen. Lokale Commits und
Integration gehören zum Updateauftrag; Push, Veröffentlichung und Neustart
benötigen eigene Aufträge. Altprojekte benötigen eine ausdrücklich beauftragte
Migration mit belegter alter Templatebasis.

[Update-Skill](template/.agents/skills/template-update/SKILL.md) ·
[Migration](template/.agents/skills/template-update/references/migration.md)

### Agent-Delivery

```sh
agent-delivery help
agent-delivery doctor
agent-delivery config
agent-delivery run --change mein-change
agent-delivery status RUN --follow
```

Rollen, Budgets und Zustimmungen im Projekt konfigurieren. Die aufrufende Sitzung
bleibt Supervisor. `execution.mode: direct` verwendet deren Umgebung und
Docker-Zugang; `sandbox` bleibt separat konfigurierbar. Modellanmeldungen erfolgen
zur Laufzeit, nicht beim Build. Der Root-CLI-Adapter verwendet den aktuellen
Quellstand; die globale Image-Installation entspricht dem letzten Imagebau.

[CLI-Referenz](template/.agents/skills/delegate-change/references/help.md) ·
[Telegram](template/.agents/skills/delegate-change/references/telegram.md) ·
[Worker-Protokoll](template/.agents/skills/delegate-change/references/worker-protocol.md)

### Dokumentgrenzen

`AGENTS.md`, Skills, Prompts und OpenSpec-Dateien sind funktionsgebundene
Arbeitsregeln bzw. Spezifikationen. Ihre Werkzeugpfade bleiben erhalten.
Betriebswissen steht in den oben verlinkten Anleitungen; historische Nachweise
sind in einem Dokument zusammengeführt. Rohprotokolle liegen unter `docs/checks/`.
