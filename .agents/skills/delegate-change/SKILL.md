---
name: delegate-change
description: Einen Software-Change durch DeepSeek, Luna und Sol mit begrenzten Wiederholungen umsetzen lassen, jeden Implementierungsversuch durch GPT-6 Astra Medium prüfen und nach Abnahme durch DeepSeek committen. Verwenden für die delegierte Umsetzung eines Changes mit Review- und Eskalationssteuerung; nicht für reine Planungsfragen oder einzelne Reviews.
---

# Delegate Change

Du leitest als Senior Software Architect die Umsetzung. Erstelle den Plan,
beurteile Befunde und steuere die Arbeiter. Implementiere selbst nur als letzten
Ausweg. Verwende für jeden Code-Review GPT-6 Astra Medium und für jeden Commit
DeepSeek. Die Review-Rolle ist von der letzten Implementierungsstufe getrennt.

## Rollen und Grenzen

| Rolle | Ausführung | Budget je Change |
| --- | --- | --- |
| Implementierung 1 | OpenCode, `deepseek/deepseek-flash` | 1 Erstversuch + 3 Wiederholungen |
| Implementierung 2 | `gpt-6-luna`, Reasoning `high` | 1 Erstversuch + 3 Wiederholungen |
| Implementierung 3 | `gpt-6.1-sol`, Reasoning `medium` | 1 Erstversuch + 3 Wiederholungen |
| Letzte Implementierung | Leitender Agent selbst | 1 abschließender Versuch |
| Review | `gpt-6-astra`, Reasoning `medium` | 1 Review je Implementierungsversuch |
| Commit | OpenCode, `deepseek/deepseek-flash` | Separat: 1 Erstversuch + 3 Wiederholungen |

- Folge grundsätzlich DeepSeek → Luna → Sol → eigene Implementierung.
  Verwechsle diese Implementierungsfolge nicht mit Review und Commit.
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
   `AGENTS.md`, `proposal.md`, `design.md`, `tasks.md`, alle relevanten `specs/`
   sowie `docs/commit_prompt.md`. Verwende vorhandene OpenSpec-Werkzeuge zur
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
4. Starte einen frischen GPT-6-Astra-Medium-Reviewer. Gib ihm Plan, Spezifikation,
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
   Abnahme gehe zur Commit-Phase. Bei echtem Blocker halte an.

Führe die durch Repository und Change geforderten Prüfungen tatsächlich aus.
Akzeptiere keine fehlenden Pflichtprüfungen als Erfolg. Nutze die isolierte
Testumgebung; bewahre Live-Dienste und Lifecycle-Guards. Ein vorgeschriebenes
`make quality-gate` lässt sich nicht durch ad-hoc Checks ersetzen. Prüfe die vier
kanonischen Dokumente und ändere nur solche, die durch den Change unzutreffend
werden. Verändere niemals `docs/commit_prompt.md`.

## 4. Wiederholen, eskalieren oder anhalten

Bewerte vor jeder Wiederholung Fehlerursache, erzielten Fortschritt, verbleibende
Unsicherheit, Umfang, Risiko und notwendige Werkzeuge nach AGENTS.md Abschnitt 6
und 7. Nutze innerhalb der vereinbarten Arbeiter die niedrigste voraussichtlich
ausreichende Stufe. Diese Profile sind Heuristiken, keine Leistungsnachweise.

- Wiederhole beim gleichen Arbeiter, wenn ein konkreter Korrekturplan den Fehler
  voraussichtlich behebt und Budget verbleibt. Jeder neue Auftrag erhält neue
  überprüfbare Hinweise; wiederhole nicht blind denselben gescheiterten Auftrag.
- Eskaliere nach vier Versuchen oder früher bei konkreten Eignungsbefunden.
  Ein eingegrenzter lokaler Fehler rechtfertigt meist eine Wiederholung;
  wiederholtes Verfehlen von Zusammenhängen über mehrere Komponenten kann eine
  direkte Übergabe an Sol rechtfertigen. Dokumentiere Befund, verworfene
  Wiederholungsoption, übersprungene Stufe und Eignung des nächsten Arbeiters.
- Kehre nicht zu verlassenen Implementierungsstufen zurück. Aufgabenwechsel,
  neue Agentensitzungen und Korrekturpläne setzen kein Budget zurück. Das Budget
  gilt pro Change, nicht pro Task. Höchstens zwölf delegierte Implementierungs-
  versuche sind möglich, zuzüglich eines letzten eigenen Versuchs.
- Überspringe niemals einen technischen Verfügbarkeitsfehler durch Eskalation.
  Fehlendes OpenCode, Modellzugriffsfehler und echte Infrastrukturblockaden
  erfordern eine Meldung und Halt. Schwäche keine Checks oder Schutzmaßnahmen ab.
- Sol muss vor eigener Implementierung mindestens einen präzisierten Auftrag
  erhalten haben. Übernimm selbst erst nach gescheiterter Sol-Bearbeitung und
  ausgeschöpften oder konkret begründet aussichtslosen weiteren Sol-Versuchen.
  Allgemeine Komplexität allein genügt nicht. Auch dein eigener Versuch erhält
  einen getrennten Astra-Medium-Review.
- Scheitert der letzte eigene Versuch, stoppe mit Ursachen, Belegen, verbleibender
  Arbeit und nächstem erforderlichen Schritt. Starte keine neue Eskalationsrunde.

Prüfe gemeldete Blocker zunächst selbst mit sicheren, lesenden Mitteln. Ein
normaler Compilerfehler oder fehlgeschlagener Verhaltenstest ist kein menschlicher
Entscheidungsbedarf. Ein fachlicher Zielkonflikt, fehlende Berechtigung, untrennbare
fremde Änderungen oder ein echter Betriebsblocker sind es. Berichte konkret,
welche Entscheidung oder externe Behebung erforderlich ist, und warte. Ein
Zeitablauf ist keine Zustimmung. Starte währenddessen keine abhängige Arbeit.

## 5. DeepSeek mit dem Commit beauftragen

Nach vollständigem Astra-Review und bestandenen Pflichtprüfungen halte die exakten
freigegebenen Inhalte, HEAD, Ausgangsindex und Prüfbelege fest. Bei zwischenzeitlich
verändertem Code verfällt die Abnahme; Änderungen benötigen erneut Implementierungs-
prüfung und Astra-Review. Der Leiter prüft die Commit-Autorisierung.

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
   bleiben Blocker. Codefehler aus Hooks gehen zurück an die aktuelle geeignete
   Implementierungsstufe mit deren verbleibendem Budget. Ist es ausgeschöpft,
   wende die Eskalationsregeln aus Abschnitt 4 an; nach verbrauchtem Eigenversuch
   stoppe. Korrekturen erhalten erneut einen Astra-Review. Commit-Zähler werden
   nicht zurückgesetzt. Von Hooks geänderte Inhalte verlieren ihre Freigabe und
   dürfen nicht ohne erneute Abnahme committed werden.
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
