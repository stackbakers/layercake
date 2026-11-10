# Tasks

## 1. Toolchain-Image und Containerstarter

- [x] 1.1 Dediziertes Dockerfile samt begrenztem Buildkontext unter tools/ anlegen; Python, Git, Make, Copier 9.19.1 und benötigte Testwerkzeuge installieren. Imagebau und Versionsprüfung im Container müssen erfolgreich sein, lokale Secrets und .git dürfen nicht im Buildkontext liegen.
- [x] 1.2 POSIX-Starter für docker run --rm mit Host-UID/GID, temporärem HOME und readonly Quellen implementieren. Tests müssen Argumentgrenzen, Leerzeichen, Shellsonderzeichen, Quell-/Ausgabeüberlappung, Fehlerweitergabe und das Fehlen privilegierter Optionen sowie des Docker-Sockets prüfen.
- [x] 1.3 Buildcache, Hostvoraussetzungen, Pfadauflösung und Containerlebenszyklus in docs/development.md dokumentieren; die beschriebenen Build- und Startbefehle gegen den Starter prüfen.

## 2. Make-Einstiege und Generierung

- [x] 2.1 Root-bootstrap auf Imagevorbereitung umstellen und generate/release mit NAME, REF, OUT sowie optional SOURCE ergänzen. Fehlende Parameter müssen vor Dockerbuild mit Hilfe abbrechen; gezielte Tests prüfen Defaults, Overrides und unveränderte ausgelieferte Makefiles.
- [x] 2.2 Vorhandenen Generator im Container anbinden und absolute lokale Quellpfade erhalten. Integrationstests mit temporären Release-Tags prüfen Projektinhalt, vollständigen Quellcommit, _src_path, UID/GID, existierende Ziele sowie Releasearchiv und Prüfsummen.
- [x] 2.3 Root-README und Generierungs-/Releaseabschnitte in docs/development.md auf Host-Make umstellen; Beispiele, Parameter, neuen Ausgabeordner, SOURCE für dauerhafte URLs und separate Projektinitialisierung auf Konsistenz prüfen. Updates weiterhin eindeutig dem Skill im Zielrepo zuordnen.

## 3. Containerisierte Prüfungen

- [x] 3.1 Root-check, test und test-plain im Toolchaincontainer ausführen, interne Aufrufe ohne Dockerrekursion definieren und temporäre Schreiborte verwenden. Vorhandene unittest- und Shellsyntaxprüfungen müssen laufen; fehlschlagende Prüfungen müssen Make fehlschlagen lassen.
- [x] 3.2 Runner-Tests für Fehlerstatus und Aufräumen ergänzen; Testgrenzen und sichtbare umgebungsbedingte Skips in docs/development.md dokumentieren und mit dem tatsächlichen Testreport vergleichen.

## 4. Gesamtverifikation

- [x] 4.1 Auf einem geeigneten lokalen Docker-Host den README-Ablauf ohne lokale Python-/Copier-Umgebung durchspielen: bootstrap, check, generate und release. Erfolgs- und Fehlerläufe müssen entfernte Container, korrekte Dateibesitzer und unveränderte Quelldateien hinterlassen; fehlende Laufzeitmöglichkeiten ausdrücklich protokollieren.
- [x] 4.2 Bestehende Copier-Lebenszyklustests und einen Übergang von generiertem Release A zu B mit lokaler Anpassung prüfen, damit Herkunft und Updatefähigkeit erhalten bleiben. Abschließend Diff und Auslieferungsgrenzen auf unbeabsichtigte Änderungen kontrollieren.
