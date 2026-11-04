# Copier-Update-Skill: lokaler Nachweis

Auftrag: `copier-update-skill`, Run `9a3b2cca1bf94207a2414863f060128e`.
Untersuchter Ausgangssnapshot:
`c75106590062a5603741fc82a44d9da1b00275d257c16566ff9837299f1034d2`.
Die nachfolgenden Prüfungen beziehen sich auf den uncommitteten Implementierungsdiff
auf diesem Ausgangsstand. Kein Projektcommit oder Tag wurde erzeugt.

## Umsetzung und Nachweiszuordnung

| Aufgabe / Anforderung | Umsetzung | Verhalten in isolierten Fixtures |
| --- | --- | --- |
| 1.1: Copier-Skill, Herkunft und Releaseauswahl | Kanonischer Skill unter `template/.agents/skills/template-update/`; Root-Skill und regulärer Python-Adapter verweisen dorthin. Beide READMEs und Releaseanleitung verknüpfen denselben Ablauf. `plan` prüft Pin, Metadaten und Quellhash, löst Tags auf und wählt ohne Vorgabe das neueste kompatible stabile Release derselben Major-Linie. | Beide Einstiege aus fremdem CWD, annotiertes Zieltag, explizite/default Releasewahl, inkompatible Zukunft, Prerelease, fehlendes Release, Downgrade, verschobene Basis und unerreichbare Quelle. |
| 1.2: Vorprüfung, Branch, Konflikte, Checks und Integration | Skill Abschnitte 1–3; lesendes Prüfwerkzeug `plan`/`inspect`/`review`. Projektchecks bleiben projektspezifisch; Git-Prüfungen ersetzen diese nicht. Lokale Fast-forward-Integration nach Review und Checks. | Dirty Worktree/Index/untracked, detached HEAD, fremde Git-Vorgänge, Branchmehrdeutigkeit/-kollision, Eigenhistorie, Featurebranch-Erhalt, Konfliktmarker auch im Index, ignorierte `.rej`, echter Projektcheck und lokale Integration. |
| 1.3: Wiederaufnahme | Eigener Abschnitt mit externem Zustandsprotokoll, unveränderlichen Commits und Phasen. Kein zweiter Render/Branch; bei geändertem Hauptbranch anhalten. | Echter Copier-Konflikt, erhaltene manuelle Lösung, gezielt fehlschlagender Projektcheck mit Reparatur, Resume vor/nach lokalem Updatecommit, falscher Branch/Basis, unvollständiger Render und fortgeschrittener Hauptbranch. |
| 1.4: Explizite Migration | `references/migration.md`: Herkunftsnachweis, drei temporäre Bäume, pfadweise Zuordnung, echte Generierungsmetadaten, Erhalt von Fachinhalten und Zustimmungen, separater Migrationsbranch, Probeupdate vor Integration. `legacy-base` prüft nur den Git-Teil des Herkunftsbelegs; es ersetzt keine fachliche Zuordnung. | Alter belegter Templatecommit, exportierter alter Baum, frischer Render durch vorhandene Releasefunktionen, erhaltene Projektabweichung, Fachdatei und lokale Zustimmung. Unbekannte/nicht erreichbare alte Basis stoppt unverändert. |
| 1.5: Lebenszyklus | Echte Git-/Copier-Fixtures mit temporären Commits/Tags. Keine neuen Kopier- oder Releasealgorithmen. | Erfolgsfall, Dirty Worktree, fehlende Basis, Konflikt, Wiederaufnahme sowie Migration mit anschließendem Update auf ein zweites Release in einer Wegwerfkopie vor Migrationsintegration. |
| Begrenzte Autorisierung | Skill begrenzt den Updateauftrag auf lokale Integration mit nötigen Commits. Push, Veröffentlichung, Neustart und privilegierte Hostschritte bleiben getrennte Aufträge/Freigaben. | Fixture-Operationen lokal, kein Remote-Push, kein Dienststart, keine Hostprofiländerung. Inhaltliche Autorisierungsgrenzen zusätzlich manuell mit der Spezifikation abgeglichen. |

Die Fixture-Repositories und Generierungen liegen außerhalb des Quellbaums in
`tempfile.TemporaryDirectory`. Die vorhandenen Releasefunktionen aus
`tools/template-release.py` erzeugen die neue Basis; tatsächliche Updates laufen
mit `python3 -m copier update --vcs-ref <vollständiger_commit> --defaults`.
Bei Resume wird nur der bestehende Zustand geprüft und weiterbearbeitet.
Alle Testcommits und Tags entstehen ausschließlich in temporären Repositories.
Keine echte Projektmigration, Veröffentlichung, Containeränderung oder Delegation.

## Ausgeführte Prüfungen

Gezielter Bereichslauf (keine vollständige Suite und kein Release-Gate):

```sh
PYTHONPATH=/tmp/copier-check-env/lib/python3.13/site-packages:tests \
  python3 -m unittest test_template_update test_copier_releases \
  test_template_boundary test_skill_adapters -v
```

Ergebnis: **45 Tests erfolgreich**, davon 16 neue Update-/Migrationsfälle.
Vollständige Testnamen: [Bereichsprotokoll](template-update-targeted.log).
Die Negativtests erzeugen absichtlich Konflikte, fehlgeschlagene Projektchecks
und Validierungsfehler. Das sind erwartete Fixturezustände, keine bestehenden
Projektfehler. Die Compose-Tests validieren Konfiguration ohne Dienststart.

Zusätzlich: beide Skill-Frontmatter mit `skill-creator/scripts/quick_validate.py`
geprüft; Python-Syntax, Markdown-Ziele innerhalb der isolierten Vorlage,
Auslieferungsinventar, neue Dateien ohne Symlinks, unveränderte OpenSpec- und
Steuerungsdateien sowie finaler Diff geprüft. Ergebnisse im
[statischen Protokoll](template-update-static.log).

Der erste Fixture-Lauf zeigte einen Fehler der dokumentierten Abschlussreihenfolge:
`git branch -d` nach Rückkehr auf einen unabhängigen Featurebranch scheiterte.
Korrigiert: erst auf dem integrierten Hauptbranch löschen, dann Originalbranch
wiederherstellen. Ein Zwischenlauf hatte eine falsch platzierte neue Testassertion;
sie wurde im passenden Releaseauswahltest korrigiert, ohne die Prüfung abzuschwächen.

## Ausstehende und bestehende Prüfgrenzen

- `unittest` / `python3 -m unittest discover -s tests -v`: **nicht im Worker
  ausgeführt**. Pflichtnachweis verbleibt beim Runner in der Supervisorumgebung.
  Dieser Bereichslauf ersetzt ihn nicht. Keine Gate-Auswahl oder Prüfpflicht geändert.
- Laut Auftragskontext hat die Vollsuite im Worker 22 bekannte Fehler durch die
  Rekursionssperre. Diese Information wurde hier nicht durch einen eigenen
  Vollsuitelauf erneut erhoben; unabhängige Delivery-Fehler wurden nicht bearbeitet.
- Privilegierte Live-/Hostprüfungen, Releasefreigabe und echte Projektmigration
  sind nicht Bestandteil dieses Auftrags und wurden nicht ausgeführt. Die
  Dokumentations-/Fixtureprüfung ist kein Laufzeit- oder Veröffentlichungsnachweis.
- Autoritative OpenSpec-Artefakte einschließlich ihrer Checkboxen bleiben wie
  beauftragt unverändert. Die Umsetzung wird hier zugeordnet; kein Archivieren
  oder Umdeuten der Anforderungen.

Nächster Schritt: Runner-Pflichtcheck und unabhängiger Review des Implementierungsdiffs.

## Reviewkorrektur TU-001 / TU-002

Untersuchter `base_snapshot` dieser Korrektur:
`99a438e50c377a40ef8e2204c5372fa6681c53063ab37574721e42e2d69a3645`.
Die vorhergehenden Abschnitte dokumentieren den ursprünglichen Implementierungsstand;
die folgenden Ergebnisse gelten für den darauf aufbauenden Korrekturdiff.

- **TU-001 behoben:** Eine alleinstehende Gleichheitszeichen-Unterstreichung
  sperrt normale RST-Dokumentation nicht mehr. Öffnende, schließende und
  Diff3-Basismarker bleiben verdächtig, auch ohne vollständigen Konfliktblock.
  Worktree und Index werden unabhängig geprüft. Fachlich geprüfte Literale
  benötigen im externen Protokoll einen Beleg mit exaktem Pfad, SHA-256 des
  vollständigen Inhalts und Begründung. Andere Inhalte/Pfade und veraltete oder
  ungenutzte Belege gelten nicht. Weder Indexkonflikte noch `.rej` lassen sich
  damit freigeben. `git diff --check` läuft weiterhin für Worktree und Index;
  ausschließlich seine separat überprüften Markerdiagnosen werden eingeordnet.
  Whitespacefehler und unbekannte Git-Fehler bleiben Sperren.
- **TU-002 behoben:** Vor dem Branchwechsel wird der geprüfte Projektcommit
  als `integration_commit` protokolliert. Nach Fast-forward akzeptieren derselbe
  `inspect`-/`review`-Einstieg den Hauptbranch und den bereits wiederhergestellten
  Originalbranch. Der Hauptbranch muss exakt auf diesem Commit stehen, vom
  Ausgangscommit abstammen und die Zielmetadaten tragen; der Status muss sauber
  sein. Ein separater Originalbranch bleibt unverändert. Ein vorhandener
  Updatebranch muss denselben Commit bezeichnen, ein bereits gelöschter ist
  zulässig. Geprüft wird der integrierte Baum, nicht der alte Featurebaum.
  Fehlender Integrationsbeleg, weiterbewegte Branches und zusätzliche ungeprüfte
  Hauptbranchcommits blockieren. Es wird weder gerendert noch ein Branch angelegt.

Regressionen in `tests/test_template_update.py` decken die unveränderte Datei
`manual.rst` mit `Heading`, sieben Gleichheitszeichen und
`Ordinary project documentation.` bis zur erfolgreichen Integration ab. Auch neue
gestagte RST-Dokumentation, echte Marker, gültige/ungültige Literalbelege,
verdeckte Indexmarker, nicht freigebbare `.rej`/Indexkonflikte und erhaltene
Whitespaceprüfungen sind geprüft. Die Abschluss-Fixture prüft Hauptbranch und
unabhängigen Originalbranch, jeweils vor und nach Branchbereinigung, sowie beide
CLI-Kommandos über den Root-Adapter. Fehlende Belege, Dirty Worktree, veränderte
Update-/Originalbranches und zusätzliche Hauptbranchcommits stoppen unverändert.

Ausgeführter Bereichslauf nach den Code- und Testkorrekturen:

```sh
PYTHONPATH=/tmp/copier-check-env/lib/python3.13/site-packages:tests \
  python3 -m unittest test_template_update test_copier_releases \
  test_template_boundary test_skill_adapters -v
```

Ergebnis: **50 Tests erfolgreich**, davon 21 Update-/Migrationsfälle einschließlich
fünf zusätzlicher Regressionstests. Nachweis:
[Review-Bereichsprotokoll](template-update-review-targeted.log).
Die früheren Lebenszyklusnachweise einschließlich expliziter Migration und
anschließendem Update wurden in diesem Lauf erneut geprüft.
Skill-Validierung, Python-Syntax, Diff, unveränderte OpenSpec-/Steuerungsdateien
und fehlende neue Symlinks sind im
[Review-Statikprotokoll](template-update-review-static.log) festgehalten.

**Gesamtnachweis partial:** Der Runner-Pflichtcheck `unittest` für den korrigierten
Diff ist noch offen und wird vom Supervisor/Runner ausgeführt. Der Bereichslauf
ersetzt ihn nicht. Kein vollständiger Release-Gate, keine Live-/Hostprüfung,
keine Commits oder Tags im Projektrepository; nur temporäre Fixture-Repositories.
Die im Auftrag genannten 22 Workerfehler durch die Rekursionssperre wurden nicht
erneut erhoben oder verändert. Keine bekannten offenen Fehler in diesem Bereich.

Nächster Schritt: Runner-Pflichtcheck und unabhängige Prüfung der beiden Korrekturen.
