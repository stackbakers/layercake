---
name: template-update
description: Aktualisiere ein abgeleitetes Projekt anhand seiner Copier-Metadaten auf ein geprüftes Template-Release, etwa mit $template-update. Unterstützt Wiederaufnahme und gesondert beauftragte Altprojektmigration; nicht für reine Image- oder Paketupdates.
---

# Template aktualisieren

Lies die Projektregeln und [Projektanleitung](../../../README.md#updates-und-gemeinsames-release).
Copier-Metadaten sind die Updatebasis; ein Remote `template` oder gemeinsame
Git-Abstammung ersetzen sie nicht. Kein Git-Merge des Entwicklungsrepositorys,
kein `--allow-unrelated-histories` und kein automatischer Legacy-Fallback.

Ein **Updateauftrag** umfasst die nötigen lokalen Commits und die lokale
Integration in den Projekt-Hauptbranch. Bei einer Analyse nur lesen. Engere
Auftragsgrenzen gehen vor. Push, Veröffentlichung, Deployment, Hoständerungen und
Containerneustart benötigen gesonderte Aufträge/Freigaben. Lokale Zustimmungen,
`.env`, `openspec/` und `.agent-delivery/` nicht durch Templatevorgaben ersetzen.
Nicht automatisch stashen, resetten, rebasen oder fremde Änderungen verwerfen;
keine pauschale `ours`-/`theirs`-Auflösung.

## 1. Beginn und Releasewahl

1. Prüfe zuerst, ob bereits ein Update unterbrochen wurde. Dann ausschließlich
   [Wiederaufnahme](#wiederaufnahme) verwenden. Ohne belegbare Zuordnung anhalten.
2. Verwende Python >=3.11, Git >=2.27 und **Copier exakt 9.19.1**, auch bei Updates.
   Installation gemäß Projektanleitung; weder `--trust` noch automatische
   Tasks/Migrationen/Jinja-Erweiterungen freigeben. Keine Installation mit sudo.
   `COPIER_PYTHON` bezeichnet den Interpreter mit Copier und dessen Abhängigkeiten.
   Bei pipx den Pythoninterpreter seiner Copier-Umgebung verwenden; ein auf PATH
   sichtbares `copier` macht das Modul nicht im System-Python importierbar.
3. Das lesende [Prüfwerkzeug](scripts/check-update.py) prüft Worktree **und Index**
   einschließlich ungetrackter Dateien, detached HEAD, laufende Merge-, Rebase-,
   Cherry-pick-, Revert-, Sequencer- und Bisect-Vorgänge. Dabei anhalten. Es
   verändert keine Projektdateien oder Git-Refs und klont die Quelle temporär
   außerhalb des Projekts.
4. `.copier-answers.yml` muss versioniert und gültig sein: `_src_path`, stabiles
   `_commit`-Tag, vollständiger `_source_commit` und `project_name`. Kontrolliere
   die Quelladresse gegen den Auftrag, ohne Zugangsdaten auszugeben. Keine
   Selbstaktualisierung des Entwicklungsrepositorys. Das alte Tag muss noch auf
   genau den gespeicherten Commit zeigen. Fehlende, gefälschte, verschobene oder
   nicht erreichbare Basis: **ohne Änderung stoppen**, gesonderte
   [Migration](references/migration.md) anbieten, nicht Metadaten erfinden.
5. Zielbranch aus `origin/HEAD`, sonst eindeutig `main` oder `master` bestimmen;
   bei Mehrdeutigkeit klären. Explizite Vorgaben prüfen. Originalbranch merken;
   Featurebranch-Inhalte nicht übernehmen. Seine Metadaten müssen denen des
   Hauptbranches entsprechen.
6. Ohne Zielvorgabe wählt das Werkzeug das numerisch neueste stabile
   `vMAJOR.MINOR.PATCH` auch über Major-Grenzen hinweg. Quelle, Basis und
   Ziel mit vollständigen Commits vor dem Schreiben berichten. Bei gleichem
   Quellcommit „bereits aktuell“ melden. Vergleiche bei einem Vertragswechsel
   `source_interface` und `target_interface` und lies die passende Migration.

Beispiel (Werkzeugpfad relativ zu diesem Skill auflösen):

```sh
COPIER_PYTHON=/pfad/zur/copier-umgebung/bin/python
"$COPIER_PYTHON" /pfad/zum/skill/scripts/check-update.py plan \
  --project /pfad/zum/projekt --ref v1.1.0
```

Die JSON-Ausgabe als Zustandsprotokoll **außerhalb des Worktrees** erhalten,
z.B. in der Sitzung oder in einem privaten temporären Verzeichnis. Sie enthält
Projektroot, Original-/Ziel-/Updatebranch, Original- und Projekt-Ausgangscommit, Quelladresse,
alten Quellcommit und Zielref/-commit. Ergänze vor Ausführung die ausgewählten
Checks und nach jedem Schritt Phase, HEAD, geänderte Pfade sowie Ergebnisse und
Blocker. Die Ausgabe ist kein Integrationsnachweis. Keine Secrets oder lokalen
Freigaben übertragen; keine Zustandsdatei ins Projekt committen.

Bewahre vor dem Rendern auch eine Kopie des installierten Prüfscripts
außerhalb des Worktrees auf. Nutze diese für Inspektion, Review und
Wiederaufnahme, bis der neue Stand geprüft ist.

## 2. Genau einmal auf separatem Branch rendern

1. Unmittelbar vor Beginn nochmals sauberen Status, unveränderten Hauptbranch
   und unveränderte Quell-Tags gegen den Plan prüfen (erneuter lesender `plan`
   mit **dem bereits ausgewählten** `--ref`; Felder vergleichen, kein neues Ziel
   auswählen). Nur vor dem ersten Render, niemals als Resume verwenden.
2. `git switch -c <update_branch> <base_commit>` ausführen. Der Plan wählt
   `chore/template-update` oder einen freien Suffix (bei belegtem `chore`-Namensraum
   `chore-template-update[-N]`). Vorhandene Branches nie
   ersetzen. Branch und Phase protokollieren, bevor Copier gestartet wird.
3. Im Projektroot **einmal** ausführen:

   ```sh
   "$COPIER_PYTHON" infra/template-update.py --ref <target_commit>
   ```

   Verwende den aufgelösten vollständigen Zielcommit, keinen beweglichen Branch.
   Copier übernimmt die tatsächliche Generierung und Zusammenführung; keinen
   eigenen Kopieralgorithmus und kein `copier recopy` verwenden. Bei Profilen
   ruft der Updater nach dem Render denselben Team-Resolver wie `make update`
   auf und aktualisiert ausschließlich den gemeinsamen `workspace.lock`.
   Exitcode allein
   beweist keinen Erfolg. Auch bei Fehlern Branch und Teiländerungen erhalten,
   Phase/Exitcode protokollieren, niemals blind erneut rendern.
4. `inspect --state /externer/pfad/update.json` ordnet den Zustand zu. Prüfe
   `.copier-answers.yml` gemeinsam mit dem Diff: Quelle und Antworten unverändert,
   `_source_commit == target_commit` und `_commit == target_ref` oder ein
   geprüftes Alias-Tag derselben Major-Version auf genau demselben Commit. Copier kann bei mehreren
   Tags den von Git bevorzugten Namen speichern. Das Prüfwerkzeug löst bei
   abweichendem Namen beide Tags erneut auf; fehlende oder verschobene Tags
   bleiben gesperrt. Ein Alias über Major-Grenzen hinweg sperrt auch bei gleichem
   Commit die Integration und Wiederaufnahme: Sonst würde das nächste automatische
   Update der falschen Major-Linie folgen. Dafür ist ein Release mit eindeutigem
   Major-Tag auf eigenem Commit erforderlich. Diagnosebranch erhalten, keinen
   zweiten Render starten. Metadaten nicht von Hand umschreiben. Bei anderen Abweichungen
   anhalten. Projektbesessene Erweiterungen und lokale Zustimmungen pfadweise
   kontrollieren; unklare fachliche Konflikte mit dem Nutzer klären.

## 3. Konflikte, Checks und lokale Integration

1. Prüfe `git ls-files --unmerged`, Inline-Konfliktmarker (Worktree **und Index**,
   auch bei bereits im Worktree gelösten, noch gestagten Konflikten)
   und `.rej`-Dateien. `review --state /externer/pfad/update.json` bündelt
   dies mit `git diff --check` und `git diff --cached --check`. Zusätzlich
   ignorierte Konfliktartefakte mit `git status --ignored --short` prüfen: sie
   dürfen nicht durch `.gitignore` verborgen bleiben. Echte Marker auflösen;
   eine alleinstehende `=======`-Zeile (etwa eine RST-Überschrift) ist kein
   Konfliktbeleg. Öffnende, schließende und Diff3-Basismarker bleiben auch in
   unvollständigen Blöcken verdächtig. Literale Marker in Daten vollständig
   fachlich prüfen. Nur für diesen belegten Inhalt im externen Protokoll
   `literal_marker_reviews` ergänzen, etwa:

   ```json
   {"literal_marker_reviews": [{"path": "docs/merge-example.txt", "sha256": "<SHA-256 des vollständigen Dateiinhalts>", "reason": "Fachlich geprüftes Lehrbeispiel mit absichtlichen Markern."}]}
   ```

   `path` ist der exakte relative Git-Pfad, `sha256` der vollständige 64-stellige
   Hexdigest in Kleinbuchstaben (z.B. mit `sha256sum` ermitteln). Der Beleg gilt nur für diesen
   Inhalt; Änderungen verlangen erneute fachliche Prüfung. Unterschiedliche
   Markerfassungen in Index und Worktree bleiben gesperrt. Veraltete, ungenutzte
   oder unbegründete Belege werden abgelehnt. Ein Beleg hebt weder unmerged
   Indexeinträge noch `.rej` oder Whitespacefehler auf. Die ergänzende
   Markerprüfung ersetzt ausschließlich Git-Diagnosen `leftover conflict marker`,
   da Git damit auch neue RST-Unterstreichungen beanstandet; andere
   `diff --check`-Fehler bleiben Sperren.
   Bei Konflikten bleibt der Hauptbranch unverändert; Lösungen und lokale
   Zustimmungen erhalten. Nur geprüfte betroffene Pfade gezielt mit `git add`
   aufnehmen, kein pauschales `git add .`.
2. Gesamtdiff einschließlich gestagter, ungetrackter und gelöschter Dateien gegen
   `base_commit` lesen. Projektspezifische Prüfungen aus README, AGENTS.md,
   `project.mk` und geänderten Komponenten auswählen, **vorher benennen** und
   ausführen. Keine festen Entwicklungstests dieser Vorlage in jedem Projekt
   voraussetzen. Beispielsweise Compose-Konfiguration bei Composeänderungen und
   vorhandene Anwendungstests bei betroffenen Erweiterungen. Privilegierte
   Host-/Laufzeitchecks brauchen passende Freigabe. Fehlende Checks, bestehende
   Fehler und neue Fehler getrennt berichten. Nicht ausführbare erforderliche
   Prüfungen blockieren die Integration; Erfolg nicht behaupten.
3. Bei fehlgeschlagenen Checks auf dem Updatebranch bleiben, Ursache im Umfang
   beheben oder Blocker melden. Nach Änderungen relevante Checks erneut ausführen.
   Ergebnisse an den geprüften Diff/HEAD binden. `review` prüft Git/Metadaten,
   **führt keine Projektchecks aus und erteilt keine Integrationsfreigabe**.
4. Erst nach konfliktfreiem Review und erfolgreichen erforderlichen Checks mit
   englischem Conventional Commit committen, z.B.
   `chore(template): update to v1.1.0`. Hooks nicht umgehen. Bei Hookänderungen
   oder Commitfehlern stoppen, Diff und relevante Checks neu prüfen. Sauberen
   Worktree/Index und Zielmetadaten im Commit verifizieren.
5. Noch auf dem Updatebranch `review` wiederholen und prüfen, dass der Hauptbranch
   unverändert auf `base_commit` steht. Andernfalls gemäß Wiederaufnahme stoppen.
   Den vollständigen **geprüften Projekt-Updatecommit** als `integration_commit`
   im externen Zustandsprotokoll speichern, bevor der Branch gewechselt wird
   (nicht mit `target_commit`, dem Template-Quellcommit, verwechseln).
   Danach `git switch <target_branch>` und `git merge --ff-only <update_branch>`.
   Bei Fehlern Branch erhalten, keinen erzwungenen Reset/Merge versuchen.
6. Auf dem Hauptbranch `inspect` und `review` mit demselben Protokoll ausführen.
   Sie melden `phase: integrated` nur, wenn der Hauptbranch **genau** auf
   `integration_commit` steht, dieser vom Ausgangscommit abstammt, Metadaten dem
   geprüften Ziel entsprechen und Git sauber ist. Ein noch existierender
   Updatebranch muss denselben Commit bezeichnen. Weitere ungeprüfte Commits
   sperren den Abschluss. Nach bestätigtem Erfolg den
   selbst angelegten Updatebranch noch auf dem Hauptbranch mit `git branch -d`
   löschen. Dann zum ursprünglichen Branch zurückkehren, falls abweichend;
   diesen nicht automatisch integrieren. Berichte Release/Quellcommit,
   Zielbranch/Integrationscommit, Checks,
   gegebenenfalls Hostschritte. Kein Push, Neustart oder Deployment.

## Wiederaufnahme

Ein Branchname allein beweist keinen eigenen Updatevorgang. Vor einer Fortsetzung
bisheriges Zustandsprotokoll und Diff lesen; fehlende Zuordnung gezielt klären.
Weder neue Releasewahl, zweiter Branch, erneutes `copier update` noch
unkontrolliertes Rendern. `inspect --state ...` zuerst ausführen und mit
protokollierter Phase/HEAD/Pfaden abgleichen. Fremde Änderungen nicht vereinnahmen.

| Unterbrechung | Zulässige Fortsetzung |
| --- | --- |
| Konflikt, HEAD noch Ausgangscommit | Auf belegtem Updatebranch Lösungen erhalten, übrige Konflikte klären; dann Abschnitt 3. |
| Prüfung fehlgeschlagen, Änderungen noch uncommitted | Dieselben Änderungen reparieren und betroffene Checks wiederholen; nicht neu rendern. |
| Updatecommit vorhanden | Abstammung vom Ausgangscommit, sämtliche Zwischencommits/Diffs und sauberen Status prüfen; Checks an diesen Stand binden, dann Integrationsprüfung. |
| Copier erfolgreich, nur Profilauflösung fehlgeschlagen | Auf dem belegten Updatebranch Zielmetadaten, Exitcode und Ausgabe prüfen. Nach Wiederherstellung der gemeinsamen Quellen `refresh-profile-lock --state …` mit der vor dem Render gesicherten Kopie von `check-update.py` ausführen. Danach Review und Projektchecks fortsetzen. |
| Copier fehlgeschlagen, Metadaten noch Basis oder partieller Render | Zustand und Fehlermeldung prüfen. `review` sperrt fehlende Zielmetadaten. Nur belegbar vollständige Änderungen weiterprüfen; bei Unklarheit stoppen. |
| Hauptbranch inzwischen verändert | Anhalten, Updatebranch/Lösungen behalten. Beide Stände berichten; Integration an den neuen Hauptbranch benötigt einen neu abgestimmten Plan und erneute Checks, keinen automatischen Rebase/Reset oder zweiten Render. |
| Fast-forward bereits gelungen, Abschluss unterbrochen | Derselbe `inspect`-/`review`-Einstieg unterstützt den Zielbranch und den bereits wiederhergestellten Originalbranch. Voraussetzung: zuvor gespeicherter `integration_commit`, Hauptbranch genau auf diesem Commit, Abstammung von `base_commit`, Zielmetadaten, sauberer Status und unveränderter separater Originalbranch. Geprüft wird der integrierte Baum, auch wenn der Originalbranch noch alte Metadaten hat. Ein noch vorhandener Updatebranch muss auf denselben Commit zeigen; ein bereits gelöschter Branch ist zulässig. Bei `phase: integrated` nur noch eigenen Updatebranch auf dem Hauptbranch löschen, sofern vorhanden, Originalbranch wiederherstellen und berichten. Fehlender Beleg, weitere Commits oder Mehrdeutigkeit: stoppen, kein Render und keine neue Branchanlage. |

Der Befehl zur Lock-Wiederaufnahme verwendet den Resolver aus dem
protokollierten Ausgangscommit. Er prüft Updatebranch, Zielmetadaten und
den unveränderten Lock vor dem Schreiben.

```sh
"$COPIER_PYTHON" /pfad/zur/gesicherten/check-update.py refresh-profile-lock \
  --state /pfad/zum/update.json
```

Bei **jeder** Unterbrechung nennen: Updatebranch, Zielbranch, Originalbranch,
Projekt-Ausgangscommit, Quelladresse, ursprünglicher Quellcommit, Zielref und
Zielcommit, aktuelle Phase/HEAD, Konflikte, Checks und konkreter nächster Schritt.
Nicht integrierte Branches zur Diagnose erhalten. Bereits integrierte Änderungen
bei Bedarf nur durch gesondert geprüften Revert rückgängig machen.

## Gesonderte Altprojektmigration

Ohne gültige Copier-Basis keinen Updateversuch starten. Nur bei ausdrücklichem
Migrationsauftrag [Migrationsablauf](references/migration.md) lesen und ausführen.
Ein Updateauftrag allein autorisiert weder Migration noch erfundene Metadaten.

## Projektdateien und Vertragswechsel

`infra/template-update.py` schützt Compose, Dockerfile, Profilmanifest und
Lock sowie eigene/importierte Dateien mit Copier-Excludes. Der Updater löst
Profilreferenzen nach erfolgreichem Copier-Render aus dem Teammanifest auf.
Für reine Profilupdates gelten `make update` und `make update SCOPE=local`.
Schnittstelle 3 setzt ein damit erzeugtes Projekt voraus. Copier aktualisiert unter anderem `.devenv/`,
Makefile, VS-Code-Adapter und die Template-Skills.

Beim Wechsel von Schnittstelle 1 auf 2 nach dem Copier-Render auf dem
Updatebranch [den Laufzeitvertrag übertragen](references/compose-migration.md).
Prüfe anschließend `make config`, den Diff und die Projektkonfiguration.
Verifiziere auch bei einem unveränderten Dockerfile den neuen Laufzeitvertrag
mit `make build` und `make up` im isolierten Testprojekt. Der Hauptbranch
bleibt bis zur erfolgreichen Prüfung auf seinem Ausgangscommit.
