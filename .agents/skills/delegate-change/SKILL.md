---
name: delegate-change
description: Einen Software-Change durch DeepSeek mit Sol-Reviews umsetzen, anschließend durch Astra prüfen und bei Bedarf durch Sol korrigieren lassen; mit festen Versuchslimits und Commit durch DeepSeek nach Abnahme. Verwenden für die delegierte Umsetzung eines Changes mit Review- und Wiederholungssteuerung; nicht für reine Planungsfragen oder einzelne Reviews.
---

# Delegate Change

Du leitest als Senior Software Architect die Umsetzung. Erstelle den Plan,
beurteile Befunde und steuere die Arbeiter. Implementiere nicht selbst. Verwende
zuerst DeepSeek für die Implementierung und GPT-6.1 Sol Medium für die Reviews.
Die abschließende Abnahme erfolgt ausschließlich durch GPT-6 Astra Medium;
notwendige Korrekturen dieser Phase übernimmt GPT-6.1 Sol Medium.

## Rollen und Grenzen

| Rolle | Ausführung | Budget je Change |
| --- | --- | --- |
| Erste Implementierungsphase | OpenCode, `deepseek/deepseek-flash` | Insgesamt maximal 10 Versuche |
| Review jedes DeepSeek-Versuchs | `gpt-6.1-sol`, Reasoning `medium` | 1 Review je DeepSeek-Versuch |
| Abschließendes Review | `gpt-6-astra`, Reasoning `medium` | Erstprüfung und Review nach jeder Sol-Korrektur |
| Korrektur nach Astra-Befunden | `gpt-6.1-sol`, Reasoning `medium` | Insgesamt maximal 5 Korrekturversuche |
| Commit | OpenCode, `deepseek/deepseek-flash` | Separat: 1 Erstversuch + 3 Wiederholungen |

- Der Ablauf ist fest: DeepSeek → Sol-Review, bis Sol `passed` meldet oder
  10 DeepSeek-Versuche verbraucht sind; danach immer Astra-Review.
- Findet Astra Fehler, folgt Sol-Korrektur → Astra-Review, maximal fünfmal.
  Die erste Astra-Prüfung zählt nicht als Korrekturdurchgang. Auch nach der
  fünften Sol-Korrektur erfolgt ein Astra-Review; bleiben Fehler, brich ab.
- Keine weiteren Implementierungsstufen, vorzeitigen Eskalationen oder eigenen
  Implementierungsversuche des Leiters. Nur Astra `passed` erlaubt die Commit-Phase.
- Jeder Arbeiter erhält einen vollständigen Auftrag und darf nicht weiter
  delegieren. Implementierungsarbeiter dürfen nicht committen; der Commit-Arbeiter
  darf keinen Code korrigieren. Reviewer dürfen keine Dateien umschreiben.
- Es darf genau einen schreibenden Agenten geben. Starte den nächsten Agenten
  erst, wenn der vorherige nachweislich beendet ist. Das gilt auch nach Abbruch,
  Zeitüberschreitung oder Verbindungsverlust.
- Prüfe vor Nutzung, ob die genaue Ausführung verfügbar ist. Ein fehlendes
  Werkzeug, fehlender Modellzugriff oder nicht unterstützte Modellparameter
  bedeuten Anhalten, nicht automatische Installation oder Modellsubstitution.
- Native Agenten erhalten explizite Modell- und Reasoning-Werte. Bei verfügbaren
  `collaboration`-Werkzeugen nutze `spawn_agent` mit `fork_turns="none"` und einem
  eigenständig verständlichen Auftrag. Kein implizites Erben des Leitermodells.
- Prüfe für OpenCode die lokale CLI-Hilfe und nutze das ausdrücklich gewünschte
  Modell `deepseek/deepseek-flash`. Übertrage Aufträge vorzugsweise über die
  dokumentierte Datei-/stdin-Schnittstelle; behandle Prompttext nie als Shellcode.
  Erfinde keine Flags. Der Modellkatalog in AGENTS.md ist kein Verfügbarkeitsnachweis
  und belegt keine Gleichheit dieses Modell-IDs mit anderen DeepSeek-Bezeichnungen.

## 1. Kontext, Berechtigungen und Laufzustand

1. Bestimme Repository und Change aus dem Auftrag. Prüfe aktive OpenSpec-Changes.
   Bei mehreren plausiblen Changes frage nach der Auswahl. Lies geltende
   `AGENTS.md`, `proposal.md`, `design.md`, `tasks.md` sowie alle relevanten `specs/`.
   Verwende vorhandene OpenSpec-Werkzeuge zur
   Statusklärung, sofern verfügbar; beachte einen bereits gewählten Store.
2. Fehlen notwendige Spezifikationen oder gibt es einen wesentlichen Widerspruch,
   kläre ihn vor der Implementierung. Erweitere nicht stillschweigend den Umfang.
   Andere Skills dürfen den ausdrücklich beauftragten Wiederholungsablauf nicht
   durch einen Halt bei jedem gewöhnlichen Codefehler ersetzen.
3. Prüfe erforderliche Werkzeuge, Modellzugriffe und Ausführungsrechte. Arbeite
   in einem Plan-only-Modus ausschließlich am Plan; ein Skill hebt diesen nicht
   auf. Technische Verfügbarkeit ohne zulässigen Schreibzugriff genügt nicht.
4. Erfasse HEAD, Branch, Arbeitsbaum, Index und unversionierte Dateien als
   Ausgangszustand. Trenne vorbestehende Änderungen von späteren Änderungen dieses
   Laufs. Ein schmutziger Arbeitsbaum allein ist kein Blocker. Bei untrennbarer
   Überlappung oder unerwarteten fremden Änderungen an betroffenen Dateien halte an.
   Kein pauschales Stash, Reset, Clean, Checkout oder `git add .`.
5. Lege ein privates Laufverzeichnis außerhalb des Repositorys unter
   `${CODEX_HOME:-$HOME/.codex}/delegate-change/runs/` mit eindeutiger Lauf-ID an.
   Bewahre dort Plan, Aufträge, Berichte und Journal auf; keine Zugangsdaten.
   Folge dem Format in [worker-protocol.md](references/worker-protocol.md).
6. Bei Fortsetzung lies das Journal und gleiche HEAD, Arbeitsstand sowie noch
   laufende Prozesse/Agenten ab. Übernimm sämtliche Zähler. Eine neue Sitzung oder
   Lauf-ID für denselben fortgesetzten Change gewährt kein neues Budget. Fehlt ein
   rekonstruierbarer Vorzustand, kläre ihn, statt Zähler still auf null zu setzen.

Die bewusste Beauftragung dieses vollständigen Workflows umfasst den Commit,
sofern der Nutzer ihn nicht ausschließt. Automatische Skill-Auswahl allein
autorisiert keinen Commit. Kläre fehlende Autorisierung erst am konkreten,
reviewten Ergebnis. Push, Deployment und Archivierung sind nicht eingeschlossen.

## 2. Detaillierten Plan erstellen

Erstelle vor dem ersten Implementierungsauftrag einen umsetzbaren Plan nach der
Vorlage in [worker-protocol.md](references/worker-protocol.md). Beschreibe Ziel,
erlaubte Änderungen, Aufgabenreihenfolge, Schnittstellen und Datenfluss,
Fehlerszenarien, Kompatibilität und Abnahmekriterien. Ordne relevante
GIVEN/WHEN/THEN-Szenarien den Aufgaben und konkreten Prüfkommandos zu.

Nutze etablierte Werkzeuge und die kleinste vollständige Lösung. Löse normale
technische Detailfragen selbst. Änderungen an fachlichen Anforderungen oder am
vereinbarten Design benötigen eine Entscheidung des Nutzers. Übergib DeepSeek
den vollständigen Plan; beginne nicht vorsorglich selbst mit der Implementierung.

## 3. Implementierungsversuch und Review

1. Wähle den Arbeiter und aktualisiere vor dem Start dessen Implementierungszähler
   im Journal. Ein Auftrag bis zu Rückgabe oder Abbruch zählt als ein Versuch.
   Lokale Testkorrekturen innerhalb dieses Auftrags sind keine neuen Versuche.
   Unvollständige Umsetzung, Codefehler und Review-Rückgaben zählen ebenfalls.
2. Übergib Arbeitsverzeichnis, Planversion, erlaubten Umfang, Ausgangszustand,
   relevante Regeln, vorherige Befunde, konkrete Prüfungen und Ergebnisformat.
   Arbeiter erledigen OpenSpec-Tasks sequenziell. Aufgaben werden erst nach
   vollständiger Umsetzung ihres spezifizierten Verhaltens abgehakt.
3. Nach jeder Rückgabe oder jedem Abbruch sichere den tatsächlichen Arbeitsstand.
   Bestätige das Ende des Schreibzugriffs. Exitcode 0, ein abgehakter Task oder
   eine Erfolgsmeldung gelten nicht als Abnahme.
4. Starte einen frischen Reviewer: GPT-6.1 Sol Medium nach DeepSeek,
   GPT-6 Astra Medium nach einer Sol-Korrektur. Gib ihm Plan, Spezifikation,
   Ausgangszustand, den kumulativen Change-Diff, Änderungen dieses Versuchs,
   frühere Befunde und Prüfbelege. Fehlgeschlagene oder leere Versuche werden
   ebenfalls geprüft. Ein vor dem Start festgestellter Verfügbarkeitsblocker
   ist dagegen kein Implementierungsversuch.
5. Der Reviewer liest den Code eigenständig, prüft Umfang, Verhalten,
   Abnahmeszenarien, Regressionen und nötige Tests. Er darf nicht umschreibende
   Checks ausführen; isolierte Build-/Testartefakte sind erlaubt. Er prüft auch
   unversionierte Change-Dateien und unterscheidet bestehende von neuen Fehlern.
6. Verlange einen belegten Bericht: `passed`, `changes_required` oder `blocked`.
   Bei `changes_required` nennt er Fundstelle, Auswirkung, erwartetes Verhalten
   und Abnahmekriterium der Korrektur. Ein unvollständiger oder ausgefallener
   Review ist keine Freigabe: halte an und melde den Review-/Betriebsblocker.
7. Bewerte den Bericht selbst. Bei gewöhnlichen Implementierungsfehlern erstelle
   einen präzisen Korrekturplan und fahre mit Abschnitt 4 fort. Bei vollständiger
   Abnahme durch Sol gehe zum ersten Astra-Review, bei Abnahme durch Astra
   zur Commit-Phase. Bei echtem Blocker halte an.

Führe die durch Repository und Change geforderten Prüfungen tatsächlich aus.
Akzeptiere keine fehlenden Pflichtprüfungen als Erfolg. Nutze die isolierte
Testumgebung; bewahre Live-Dienste und Lifecycle-Guards. Ein vorgeschriebenes
`make quality-gate` lässt sich nicht durch ad-hoc Checks ersetzen. Prüfe die vier
kanonischen Dokumente und ändere nur solche, die durch den Change unzutreffend
werden.

## 4. Wiederholen, Phase wechseln oder anhalten

Die Zähler gelten pro Change und bleiben bei Aufgabenwechsel, neuen Sitzungen,
Korrekturplänen und Fortsetzung erhalten. Ein Versuch umfasst einen Auftrag bis
zu Rückgabe oder Abbruch, einschließlich lokaler Testkorrekturen.

1. **DeepSeek-Phase:** Nach jedem Versuch folgt ein Sol-Review gemäß Abschnitt 3.
   Bei `changes_required` und weniger als 10 verbrauchten Versuchen erhält
   DeepSeek einen präzisen Korrekturplan und den nächsten Auftrag.
2. Bei Sol `passed` oder nach dem Sol-Review des zehnten DeepSeek-Versuchs endet
   die DeepSeek-Phase. Starte in beiden Fällen einen frischen Astra-Reviewer
   mit dem gesamten aktuellen Change und allen offenen Befunden. Dafür gelten
   dieselben Review-Anforderungen aus Abschnitt 3. Auch ein negatives zehntes
   Sol-Review verhindert diese Astra-Prüfung nicht.
3. **Astra/Sol-Phase:** Bei Astra `passed` folgt die Commit-Phase. Bei
   `changes_required` und verbleibendem Sol-Budget erhält ein frischer
   GPT-6.1-Sol-Medium-Implementierer den Korrekturplan. Erhöhe vor dem Auftrag
   den Sol-Zähler. Danach prüft ein frischer Astra-Medium-Reviewer erneut.
   Sol führt in dieser Phase keinen eigenen Freigabe-Review durch.
4. Sind fünf Sol-Korrekturversuche verbraucht und meldet Astra weiterhin
   `changes_required`, beende den Lauf mit `failed`: Ursachen, Belege und
   verbleibende Arbeit melden. Kein sechster Versuch und kein Rücksprung zu
   DeepSeek. Insgesamt sind maximal 15 Implementierungsversuche möglich.
5. `blocked`, fehlende oder unvollständige Reviews sowie technische
   Verfügbarkeitsfehler unterbrechen den Ablauf mit `blocked`, unabhängig vom
   Budget. Sie gelten niemals als `passed` und dürfen nicht durch Modellwechsel
   umgangen werden. Ein vor Start erkannter Verfügbarkeitsblocker verbraucht
   keinen Implementierungsversuch. Bei Fortsetzung hole den ausstehenden Review
   nach, bevor du über den nächsten Implementierungsauftrag entscheidest.

Prüfe gemeldete Blocker zunächst selbst mit sicheren, lesenden Mitteln. Ein
normaler Compilerfehler oder fehlgeschlagener Verhaltenstest ist kein menschlicher
Entscheidungsbedarf. Ein fachlicher Zielkonflikt, fehlende Berechtigung, untrennbare
fremde Änderungen oder ein echter Betriebsblocker sind es. Berichte konkret,
welche Entscheidung oder externe Behebung erforderlich ist, und warte. Ein
Zeitablauf ist keine Zustimmung. Starte währenddessen keine abhängige Arbeit.

## 5. DeepSeek mit dem Commit beauftragen

Nach vollständigem Astra-Review und bestandenen Pflichtprüfungen halte die exakten
freigegebenen Inhalte, HEAD, Ausgangsindex und Prüfbelege fest. Bei zwischenzeitlich
verändertem Code verfällt die Abnahme; der neue Stand benötigt erneut einen
Astra-Review und bei Fehlern Sol-Korrekturen innerhalb des verbleibenden Budgets.
Der Leiter prüft die Commit-Autorisierung.

1. Nutze DeepSeek mit einem neuen, ausschließlich auf den Commit begrenzten
   Auftrag. Die Implementierungsstufe bleibt unverändert; dieser Aufruf ist kein
   Rücksprung zu DeepSeek als Implementierer.
2. Erhöhe vor jedem Commit-Auftrag den getrennten Commit-Zähler. Das Budget beträgt
   insgesamt vier Commit-Versuche und bleibt bei erneuter Implementierung erhalten.
3. Übergib freigegebene Änderungen, Ausgangszustand, erwarteten Parent-Commit,
   Prüfergebnis und den [commit-Skill](../commit/SKILL.md). DeepSeek darf nur
   bereits gestagte, freigegebene Änderungen committen, nichts selbst stagen
   und keine Codekorrekturen oder neuen Aufgaben durchführen. Bei leerem
   Staging abbrechen.
4. Verlange Schutz aller fremden Indexeinträge und Arbeitsbaumänderungen. DeepSeek
   muss vor dem Commit die exakten vorgesehenen Commit-Inhalte gegen die Freigabe
   prüfen. Der gesamte Index muss den freigegebenen Commit-Inhalten entsprechen.
   Bei fremden oder nicht freigegebenen Indexeinträgen anhalten; den Index nicht
   umschreiben und keine Änderungen nachträglich stagen.
5. Die Nachricht folgt dem gelesenen Commit-Prompt: englischer Conventional Commit,
   mindestens ein Absatz im Body, Zeilen möglichst höchstens 80 Zeichen. Die
   Anweisung zur reinen Nachricht gilt für den Commit-Text, nicht den Statusbericht.
   Für mehrzeilige Nachrichten eine Datei verwenden; Prompttext nicht in Shellcode
   interpolieren. Keine Hooks umgehen, kein Push und kein automatisches Amend.
6. Bei Abbruch oder Fehler prüfe zuerst HEAD und Commit-Inhalt: Der Commit könnte
   bereits entstanden sein. Ein vorhandener passender Commit wird verifiziert,
   nicht dupliziert. Unklarer oder unerwarteter HEAD bedeutet Anhalten.
7. Behebe normale Commit-Probleme mit einem Korrekturauftrag an DeepSeek innerhalb
   seines Commit-Budgets. Technische Nichtverfügbarkeit oder fehlende Rechte
   bleiben Blocker. Codefehler oder Inhaltsänderungen aus Hooks gehen zuerst
   an Astra zur erneuten Prüfung. Nötige Korrekturen übernimmt ausschließlich
   Sol mit seinem verbleibenden Budget, danach folgt erneut Astra-Review.
   Bei offenen Fehlern ohne Sol-Budget stoppe mit `failed`. Kein Rücksprung
   zu DeepSeek als Implementierer; kein Zähler wird zurückgesetzt. Von Hooks
   geänderte Inhalte verlieren ihre Freigabe und dürfen nicht ohne erneute
   Abnahme committed werden.
8. Sind vier Commit-Versuche ohne Erfolg verbraucht, berichte den nicht committed
   Stand und stoppe. Unterscheide den zuletzt freigegebenen Stand von späteren,
   noch ungeprüften Hook-Änderungen; nenne letztere nicht geprüft. Kein anderer
   Agent übernimmt den Commit.

Verifiziere als Leiter Commit-ID, Parent, Nachricht, tatsächlich committed Diff
gegen die Freigabe sowie den verbleibenden Index und Arbeitsbaum gegen die
Ausgangsdaten. Melde Erfolg erst nach dieser Prüfung. Bei Commit-Abweichungen
halte an; kein automatisches Umschreiben der Historie.

## Abschluss

Berichte Ergebnis, Commit-ID falls vorhanden, tatsächliche Prüfungen, verbrauchte
Budgets und Einschränkungen. Unterscheide `completed`, `blocked` und `failed`.
Ein fehlgeschlagener oder blockierter Lauf ist nicht abgeschlossen. Benenne die
konkret erforderliche Nutzerentscheidung bei Blockern. Befolge die Sprach- und
Abschlussregeln der geltenden AGENTS.md, einschließlich genau einer passenden
Modellempfehlung und eines konkreten nächsten Schritts, wenn dort verlangt.
Beginne keine zusätzlichen Arbeiten, Pushes oder Archivierungen.
