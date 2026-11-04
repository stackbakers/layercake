# Versionierte Generierung und lokale Releases

Die kanonische Projektvorlage liegt unter `template/`; `copier.yml` verwendet
`_subdirectory: template`. Die Vorlagentrennung ist im
[Inventar](template-boundary.md) dokumentiert. Dieses Werkzeug stellt lokale
Artefakte her und veröffentlicht nichts. Ein konsumierbares Release darf erst
nach Abschluss von `separate-template-source`, `add-copier-template-releases`
und `adapt-template-update-to-copier` freigegeben werden. Insbesondere bleiben
Hostnachweis und Anpassung des bisherigen `template-update`-Skills eigenständige
Aufträge. Bestehende Projekte werden hier nicht migriert.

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
Dann mit installiertem Copier **9.19.1** ausdrücklich das Ziel wählen:

```sh
copier update --vcs-ref v1.1.0 --defaults
git status --short
git diff
git diff --check
git ls-files --unmerged
```

Copier übernimmt neue/entfernte Vorlagendateien und erhält lokale Anpassungen,
soweit sie vereinbar sind. Überlappende Änderungen werden standardmäßig als
Inline-Konflikt mit Git-Konfliktstatus sichtbar; ein erfolgreicher Prozessstatus
allein bedeutet keinen konfliktfreien Updateerfolg. Konflikte fachlich auflösen
und Änderungen prüfen, bevor sie bewusst committed werden. Ein wiederholtes
Update auf dasselbe Tag lässt danach den Dateibaum und Git-Status unverändert.
Die Tests prüfen auch eine lokal gelöschte Datei und eine upstream entfernte Datei.
Bei fehlerhaften Updates den Diagnosebranch erhalten; integrierte Änderungen
gegebenenfalls durch einen geprüften Revert zurücknehmen. Dies führt keinen
eigenen Mergealgorithmus und keine Migration des bisherigen Update-Skills ein.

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
Die [lokalen Prüfergebnisse](checks/copier-verification.md) unterscheiden diese
Nachweise vom Runner-Pflichtnachweis und vorhandenen Gesamttestfehlern.

Referenzen: [Copier-Konfiguration](https://copier.readthedocs.io/en/stable/configuring/),
[Copier-Updates](https://copier.readthedocs.io/en/stable/updating/),
[Copier 9.19.1 auf PyPI](https://pypi.org/project/copier/9.19.1/).
