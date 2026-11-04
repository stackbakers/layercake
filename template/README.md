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
AppArmor ABI 4. Siehe [Hosteinrichtung](infra/security/README.md). Privilegierte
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
[template-update-Skill](.agents/skills/template-update/SKILL.md) prüft die Basis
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
beauftragte [Migration](.agents/skills/template-update/references/migration.md)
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
