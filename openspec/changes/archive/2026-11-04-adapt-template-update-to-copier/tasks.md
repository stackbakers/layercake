# Tasks

## 1. Umsetzung und zugehörige Verifikation

- [x] 1.1 Nach Abschluss von add-copier-template-releases kanonischen Skill und README vom Git-Merge auf Copier-Metadaten und Releaseauswahl umstellen. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.
- [x] 1.2 Vorprüfungen, Branchführung, Konfliktprüfung, Checkauswahl und erfolgreiche lokale Integration konkret beschreiben. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.
- [x] 1.3 Wiederaufnahme für Konflikt, fehlgeschlagene Prüfung und zwischenzeitlich veränderten Hauptbranch definieren und prüfen. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.
- [x] 1.4 Separaten Migrationsablauf mit temporärem Render, belegter Altbasis und Schutz fachlicher Dateien dokumentieren. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.
- [x] 1.5 Mit lokalen Fixture-Repositories Erfolgsfall, Dirty Worktree, fehlende Basis, Konflikt, Wiederaufnahme und Migration samt anschließendem Update verifizieren. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.

## Review vom 2026-11-04

Beim Review wurden Tasks 1.2, 1.3 und 1.5 wegen folgender Befunde offen gelassen
(inzwischen behoben, siehe Nachprüfung unten):

- 1.2: Mehrere Release-Tags auf demselben Quellcommit können zu einer Abweichung
  zwischen gewähltem Zielref und Copiers `_commit` führen. Der Plan akzeptiert
  das Ziel, die Prüfung lehnt den bereits gerenderten Stand anschließend ab.
- 1.2 / 1.3: Bei einem Projekt mit Git-Submodul bestehen Vorprüfung und Update;
  nach Fast-forward scheitern Abschluss und Wiederaufnahme, weil `inspect`
  den Gitlink mit `git show <commit>:<path>` als Dateiblob lesen will.
- 1.5: Der dokumentierte Make-Prüfeinstieg verwendet Discovery mit `-t .`.
  Damit scheitert der Import von `tests.test_template_update` wegen des absoluten
  Imports `from test_copier_releases ...`. Reproduziert mit
  `python3 -m unittest discover -s tests -t . -p test_template_update.py -v`.

Die beiden Laufzeitbefunde wurden zusätzlich in temporären Git-/Copier-Fixtures
reproduziert. Implementierungscode wurde beim Review nicht verändert.

## Korrektur und Nachprüfung vom 2026-11-04

Alle drei Befunde sind behoben. Die Markerprüfung liest nach Integration nur
Blobs aus dem Git-Baum und überspringt Submodul-Gitlinks. Ein abweichendes
Copier-Tag wird ausschließlich nach erneuter Auflösung beider Tags auf den
protokollierten Zielcommit akzeptiert. Der Testimport unterstützt beide
Discovery-Einstiege. Regressionstests decken Integration/Wiederaufnahme mit
Submodul, Releasealias und ungültige Alias-Tags ab.

- Gezielte Updateprüfung mit `discover -s tests -t . -p test_template_update.py -v`:
  23 Tests erfolgreich.
- Gesamtsuite mit `discover -s tests -v`: 505 Tests erfolgreich.
- `make check PYTHON=python3`: 404 Tests, zwei bestehende Importfehler in den
  unveränderten Modulen `test_agent_delivery_retention` und
  `test_agent_delivery_verification` (`test_agent_delivery` wird mit `-t .`
  nicht gefunden). Der neue Update-Testimport ist erfolgreich; die vorhandenen
  fremden Importprobleme wurden nicht verändert.
- Shellsyntax der Root-/Template-Einstiege und `git diff --check` erfolgreich.

Copier-Abhängigkeiten wurden über die vorhandene private Testumgebung per
PYTHONPATH bereitgestellt. Keine privilegierten Hosttests, Commits oder Pushes.
Die Implementierungsaufgaben sind abgeschlossen; der dokumentierte Make-Gesamtlauf
bleibt durch die zwei bestehenden Importprobleme eingeschränkt.

### Nachprüfung: Major-Grenzen bei Releasealiasen

Ein Alias über Major-Grenzen hinweg wird nun bei `inspect` und `review` auch
bei identischem Quellcommit ausdrücklich blockiert. Der Diagnosebranch bleibt
erhalten, der Hauptbranch unverändert. Die Fehlermeldung verlangt ein Release
mit eindeutigem Major-Tag auf eigenem Commit; keine manuellen Metadatenänderungen
und kein erneuter unkontrollierter Render. Aliase innerhalb derselben Major-Linie
bleiben nach Prüfung beider Tags zulässig. Damit kann keine falsche Major-Linie
über die Alias-Ausnahme integriert werden.

Regression für explizites Ziel `v2.0.0` mit Copiers gespeichertem `v1.1.0`
ergänzt. Gezielte Update-Suite mit Paket-Discovery (`-s tests -t .`):
24 Tests erfolgreich, einschließlich zulässigem Alias und Wiederaufnahme.
`git diff --check` erfolgreich. Die Gesamtsuite wurde für diese begrenzte
Prüfbedingung nicht erneut ausgeführt; die oben dokumentierten bestehenden
Make-Importfehler bleiben unverändert.

### Nachprüfung: Make-Testimporte

Die bestehenden absoluten Fixture-Importe in `test_agent_delivery_retention`
und `test_agent_delivery_verification` unterstützen jetzt sowohl Paket-Discovery
als auch direkte Discovery aus dem Testverzeichnis. Damit ist die zuvor genannte
Make-Einschränkung behoben. `make check PYTHON=python3` mit den vorhandenen
Copier-Abhängigkeiten per PYTHONPATH: 506 Tests erfolgreich, anschließend
Shellsyntaxprüfung erfolgreich. `git diff --check` ebenfalls erfolgreich.
