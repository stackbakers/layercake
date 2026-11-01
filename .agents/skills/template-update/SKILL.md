---
name: template-update
description: Übernimm Updates des devenv-Templates per Git Fetch und Merge in ein abgeleitetes Projekt, etwa mit $template-update. Nutze den Skill für Template-Synchronisierung, nicht für reine Image- oder Paket-Updates.
---

# Template aktualisieren

Führe den Update-Pfad aus [README.md](../../../README.md#template-updates) aus.
Ein Auftrag zur Durchführung umfasst die nötigen lokalen Merge-Commits und deren
Übernahme in den Projekt-Hauptbranch. Bei einer reinen Analyse nur lesen.
Push, Deployment und Container-Neustart sind separate Aufträge.

## Ausgangslage prüfen

- Lies die geltenden `AGENTS.md`-Dateien. Prüfe Arbeitsverzeichnis und Index mit
  `git status --porcelain=v1 --untracked-files=all` sowie laufende Merge-, Rebase-
  oder Cherry-pick-Vorgänge. Einen zuvor begonnenen Template-Merge zuerst gemäß
  „Unterbrochenen Merge fortsetzen“ zuordnen. Nur für diesen Fall sind dessen
  Merge-Zustand und lokale Konfliktlösungen zulässig. Bei anderen lokalen Änderungen,
  laufenden Vorgängen oder detached HEAD anhalten; weder automatisch stashen noch
  Änderungen verwerfen.
- Nutze den Remote `template`, sofern der Nutzer keinen anderen angibt. Fehlt er,
  melde die erforderliche Einrichtung gemäß README; lege keinen Remote auf Verdacht
  an. Prüfe dessen URL und verhindere Updates des Template-Repositorys aus sich selbst.
- Ermittle den Projekt-Hauptbranch aus `origin/HEAD`, ersatzweise aus einem eindeutig
  vorhandenen `main` oder `master`. Nutze als Template-Branch standardmäßig `main`.
  Bei mehrdeutiger Branch-Auswahl nachfragen. Merke den ursprünglichen Branch und
  den Commit des Projekt-Hauptbranches; übernimm keine anderen Feature-Branches.

## Unterbrochenen Merge fortsetzen

Bei einem laufenden Merge prüfe anhand des bisherigen Auftrags beziehungsweise
des letzten Zwischenstands den Update-Branch, Zielbranch, ursprünglichen Branch,
Projekt-Ausgangscommit und Template-Commit. Fehlen diese Angaben, frage gezielt
danach; ein Branchname allein belegt keinen eigenen Template-Merge.

- Der aktuelle Branch muss der zuvor angelegte Update-Branch sein. `MERGE_HEAD`
  muss genau den gemerkten Template-Commit enthalten; `HEAD` und der Zielbranch
  müssen noch auf dem Projekt-Ausgangscommit stehen. Bei Abweichungen anhalten.
- Prüfe Index, Arbeitsverzeichnis und ungetrackte Dateien. Erhalte vorhandene
  Konfliktlösungen; übernimm keine unabhängigen Änderungen. Bei unklarer Zuordnung
  nachfragen. Laufende Rebase- oder Cherry-pick-Vorgänge bleiben ein Abbruchgrund.
- Setze mit Schritt 4 fort, wenn `git ls-files -u` noch Konflikte zeigt, sonst mit
  Schritt 5. Verwende die ursprünglichen Commits; weder erneut fetchen noch einen
  weiteren Branch oder Merge anlegen.

## Update integrieren

1. Führe `git fetch template` aus (bei abweichendem Remote entsprechend anpassen).
   Bei Fehlern anhalten und keine veralteten Remote-Tracking-Refs verwenden.
   Ermittle den Commit des Template-Branches und prüfe mit `git merge-base`, dass
   eine gemeinsame Historie mit dem Projekt-Hauptbranch existiert. Ohne gemeinsame
   Basis eine separate Migration melden; kein `--allow-unrelated-histories` nutzen.
2. Ist der Template-Commit bereits Vorfahr des Projekt-Hauptbranches, melde
   „bereits aktuell“ und beende ohne neuen Branch oder Commit.
3. Wechsle auf den Projekt-Hauptbranch und erstelle `chore/template-update`;
   bei Namenskollision einen freien Suffix wählen, keinen vorhandenen Branch ersetzen.
   Merge den ermittelten Template-Commit mit `git merge --no-ff --no-commit <Commit>`.
   Verwende weder Rebase noch Squash, damit Git den integrierten Stand behält.
4. Löse eindeutige Konflikte anhand beider Änderungen und erhalte projektspezifische
   Konfiguration. Keine pauschalen `ours`-/`theirs`-Strategien. Bei fachlich unklaren
   Konflikten gezielt nachfragen und den Update-Branch samt Merge-Zustand erhalten;
   nicht automatisch abbrechen oder eine zweite Integration starten. Bei jeder
   Unterbrechung Update-Branch, Zielbranch, ursprünglichen Branch sowie Projekt-
   und Template-Commit für die Wiederaufnahme nennen.
5. Prüfe den gesamten Merge-Diff gegen den gemerkten Projektstand. Markiere nur
   betroffene, geprüfte Dateien mit `git add`. Führe `git diff --check` und
   `git diff --cached --check` sowie die für die Änderungen relevanten vorhandenen
   Prüfungen aus der README aus. Privilegierte Hostprüfungen benötigen die dort
   geltende Freigabe. Bei fehlgeschlagenen Prüfungen nicht in den Hauptbranch mergen;
   unabhängige Fehler und nicht ausführbare Prüfungen ausdrücklich melden.
6. Prüfe, dass keine Konflikte oder ungeprüften Änderungen verbleiben. Schließe
   den vorbereiteten Merge mit `git commit` und einer englischen Conventional-Commit-
   Nachricht wie `chore(template): merge template updates` ab. Hooks nicht umgehen;
   bei Hook-Änderungen oder Commit-Fehlern den Zustand prüfen und anhalten.
7. Stelle sicher, dass der Projekt-Hauptbranch noch auf dem gemerkten Commit steht.
   Bei zwischenzeitlichen Änderungen anhalten. Andernfalls dorthin wechseln und
   `git merge --no-ff <Update-Branch>` ausführen. Bei Erfolg den selbst angelegten
   Update-Branch mit `git branch -d` löschen. Scheitert die Integration, erhalten.

## Ergebnis prüfen

Verifiziere mit `git merge-base --is-ancestor <Template-Commit> <Projekt-Hauptbranch>`,
dass das Update enthalten ist, und prüfe den finalen Git-Status. Kehre bei sauberem
Zustand auf den ursprünglichen Branch zurück, falls dieser vom Hauptbranch abweicht;
integriere ihn nicht automatisch. Berichte Template-Stand, Zielbranch, Merge-Commit,
Prüfergebnisse und gegebenenfalls verbliebene Konflikte oder nötige Hostschritte.
