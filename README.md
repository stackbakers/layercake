# Entwicklungsumgebung als Template

Copier-Vorlage für Docker, VS Code Dev Containers und Coding-Agenten.
Auslieferung: `template/`. Repository-Root: Template-Entwicklung.

## Quickstart: Template verwenden

Generierung auf dem Host: vorhandener Checkout, Make, POSIX-Shell, Docker-CLI
und erreichbarer lokaler Docker-Daemon mit denselben absoluten Dateipfaden.
Python, Git und Copier liefert die temporäre Toolchain. Der erste Imagebau
benötigt Netzwerkzugriff; spätere Aufrufe verwenden den Buildcache.

Für den anschließenden Projektbetrieb zusätzlich: Python ≥3.10, Git ≥2.27,
Docker Compose ≥2.24, lokaler Linux-x86_64-Docker-Host mit AppArmor ABI 4 und
Usernamespaces. SSH-Agent mit gültigem `SSH_AUTH_SOCK` vor `make init` bereitstellen.
Basisimage: Debian mit vorhandenem Nicht-root-Benutzer, standardmäßig
`devenv/core:latest` und `vscode`. UID/GID im Basisimage passend zum Host wählen.

Aus einem Entwicklercheckout, mit geprüftem Release-Tag:

```sh
make bootstrap                  # optional: Toolchain-Image vorab bauen
mkdir -p /tmp/template-ausgaben  # separater Parent außerhalb des Checkouts
make generate NAME=mein-projekt REF=v1.0.0 OUT=/tmp/template-ausgaben/mein-projekt
cd /tmp/template-ausgaben/mein-projekt
make init
# .env prüfen: COMPOSE_PROJECT_NAME, CORE_IMAGE, USER_NAME, USER_HOME, SSH_AUTH_SOCK
```

`v1.0.0` ist ein Beispiel, kein veröffentlichtes Releaseversprechen.
Ausgabeordner darf neu oder bereits vorhanden und leer sein; Parent muss existieren.
`OUT=~/prj/mein-projekt` wird relativ zum Home-Verzeichnis aufgelöst;
alternativ `OUT="$HOME/prj/mein-projekt"` verwenden. Quelladresse dauerhaft
verfügbar halten. Optional `SOURCE=https://example.org/team/template.git` für
eine dauerhafte öffentliche Git-Adresse setzen; Standard ist der absolute lokale
Checkout. Kein eingebettetes Passwort oder Token. Der Starter erzeugt Host-Dateien
mit der aufrufenden UID/GID und entfernt den Toolchaincontainer nach Ende.
Ein Ausgabeparent innerhalb oder oberhalb der Quelle wird abgewiesen.

Für SSH-Quellen, etwa `SOURCE=git@gitlab.com:team/template.git`, werden der
Host-SSH-Agent aus `SSH_AUTH_SOCK` und `$HOME/.ssh/known_hosts` schreibgeschützt
eingebunden. Den Server-Schlüssel vorher auf dem Host prüfen und bestätigen;
die Toolchain behält die strikte Host-Key-Prüfung bei. Details:
[SSH-Quellen](docs/development.md).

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
make bootstrap                  # devenv-template:toolchain bauen
make check                      # unittest und Shellsyntax
make init                       # lokale .env; vorhandene Werte bleiben
# Auf dem geeigneten, eingerichteten Host:
make host-check
make up
```

Die Root-Targets `bootstrap`, `generate`, `release`, `check`, `test` und
`test-plain` laufen über die temporäre Toolchain. `make build` und `make up`
betreiben weiterhin die interaktive Entwicklungsumgebung.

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

Im erzeugten Zielrepository verwendet `$template-update` versionierte
Copier-Metadaten, separate Updatebranches, Konfliktprüfung und Projektchecks. Copier exakt **9.19.1**;
`COPIER_PYTHON` muss auf dessen Pythoninterpreter zeigen. Lokale Commits und
Integration gehören zum Updateauftrag; Push, Veröffentlichung und Neustart
benötigen eigene Aufträge. Altprojekte benötigen eine ausdrücklich beauftragte
Migration mit belegter alter Templatebasis.

[Update-Skill](template/.agents/skills/template-update/SKILL.md) ·
[Migration](template/.agents/skills/template-update/references/migration.md)

### Delegation

`$delegate-change` nimmt Klartextaufträge und vorhandene OpenSpec-Changes an.
Die aktive Sitzung koordiniert Implementierung → gezieltes Staging → `commit` →
frisches unabhängiges `review-agent`-Review bis keine offenen Befunde bleiben.
Supervisor-Empfehlung: GPT-6.1 Sol High; Implementierer: Terra/Sol Low bis High;
erstes Review: Astra High. Native Delegation, Modelle, `commit` und `review-agent`
müssen verfügbar sein; fehlende Voraussetzungen werden vor Beginn gemeldet.

Der alte `agent-delivery`-Runner samt Konfiguration, Ressourcenregister, Budgets,
Receipt-Prüfungen und persistenter Wiederaufnahme entfällt. Private Altdaten
bleiben erhalten. Es gibt keine Zeit- oder Rundengrenzen und keinen zweiten Modus.
Telegram bietet Status und beliebige Nachrichten an denselben Supervisor;
Queuefehler und offene Übernahmen bleiben sichtbar. Bestehende Images benötigen
einen separat beauftragten Neubau für die globale Helferinstallation.

Bei jedem Aufruf Telegram prüfen und verwenden: bestehende Sitzung weiterverwenden
oder nach geordnetem Empfängerübergang `adopt --thread UUID` ausführen. Die
Projektbindung samt Nachrichten, Claims und Cursor bleibt erhalten. `bind` erzeugt
eine neue Autorisierung und trennt alte Einträge. Ohne funktionierende Bridge
mit ausdrücklichem Hinweis lokal weiterarbeiten; keine Zustellung behaupten.

Eigene Implementierungen werden gezielt committed und nach Prüfungen sowie
gegebenenfalls unabhängigem Review einmal lokal mit einem annotierten SemVer-Tag
abgeschlossen. Inkompatible Änderungen erhöhen Major, Features Minor, übrige
Änderungen Patch; ohne Basis gilt `v0.1.0`. Passende Abschlusstags wiederverwenden,
Kollisionen niemals überschreiben. Reine Planung ist ausgenommen. Push,
Veröffentlichung und Deployment benötigen gesonderte Aufträge; Details in AGENTS.md.

[Skill](template/.agents/skills/delegate-change/SKILL.md) ·
[Telegram-Einrichtung und Fehlerbehandlung](template/.agents/skills/delegate-change/references/telegram.md)

### Dokumentgrenzen

`AGENTS.md`, Skills, Prompts und OpenSpec-Dateien sind funktionsgebundene
Arbeitsregeln bzw. Spezifikationen. Ihre Werkzeugpfade bleiben erhalten.
Betriebswissen steht in den oben verlinkten Anleitungen; historische Nachweise
sind in einem Dokument zusammengeführt. Rohprotokolle liegen unter `docs/checks/`.
