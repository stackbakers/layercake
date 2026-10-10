# Aufträge und Laufprotokoll

Diese Vorlagen werden bei Planung, Übergaben und Fortsetzung verwendet. Fülle nur
relevante Felder aus; kennzeichne ausdrücklich, wenn ein Punkt nicht zutrifft.
Arbeitsverzeichnisse und Artefaktpfade müssen für den Empfänger zugänglich sein.
Gib Agenten ohne geerbte Historie alle notwendigen Informationen ausdrücklich mit.

## Laufjournal

Halte im privaten Laufverzeichnis `journal.md` und die zugehörigen Plan-, Auftrags-
und Berichtdateien. Aktualisiere das Journal vor jedem Aufruf und nach jedem
Ergebnis. Verwende relative Verweise innerhalb dieses Verzeichnisses.

```text
Identität: Lauf-ID, Repository, Change/Store, Branch, Start-HEAD
Status: planning | implementing | reviewing | committing | blocked | failed | completed
Ausgangszustand: Arbeitsbaum, Index, unversionierte Dateien und Vergleichsbelege
Autorisierung: Nutzerauftrag und vorhandene Commit-Autorisierung
Plan: aktuelle Version und Pfad
Phase: deepseek_sol_review | astra_sol_correction | committing
Verbrauchte Implementierungsversuche: deepseek 0..10, sol 0..5
Verbrauchte Commit-Versuche: 0..4, unabhängig von Implementierung
Laufende Arbeit: Rolle, Modell, Reasoning, Agent-/Prozess-/Sitzungs-ID, Startzeit
Letztes Ergebnis: Bericht, Diff-Beleg, Prüfkommandos und Exitcodes
Review: Phase, Versuch, Modell, Reviewer-ID, Urteil, offene Befunde und Freigabeumfang
Entscheidung: deepseek_wiederholen | astra_review | sol_korrektur | committen | anhalten | abbrechen | abgeschlossen
Begründung: Befunde, Phasenübergang, verbleibende Budgets
Commit: erwarteter Parent, freigegebener Inhalt, Ergebnis-ID, Verifikationsbelege
Fortsetzung: nächster Schritt, offener Blocker oder erforderliche Entscheidung
```

Speichere nur notwendige lokale Vergleichsbelege; keine Geheimnisse in Aufträge oder
Logs kopieren. Bewahre vorbestehende Inhalte so, dass Unterschiede und fremde
Indexeinträge später verlässlich geprüft werden können. Die Existenz einer
Journalzeile allein ist kein Nachweis einer erfolgreichen Prüfung.

## Implementierungsplan

```text
Change und Ziel:
Erfolgskriterien und relevante OpenSpec-Artefakte:
Erlaubter Umfang und ausdrücklich ausgeschlossene Änderungen:
Ausgangszustand und vorbestehende Nutzeränderungen:
Architekturentscheidungen und Begründung:
Schnittstellen, Datenfluss und Kompatibilität:
Sequenzielle Aufgaben mit Abhängigkeiten:
  Je Aufgabe: Änderung, betroffene Komponenten, erwartetes Verhalten,
  passende GIVEN/WHEN/THEN-Szenarien und konkrete Abnahme.
Fehlerszenarien und erwartete Behandlung:
Prüfkommandos mit Arbeitsverzeichnis und erforderlicher Testumgebung:
Erforderliches Release-Gate:
Betroffene kanonische Dokumentation:
Annahmen und vor Beginn zu klärende Entscheidungen:
```

## Implementierungsauftrag

```text
Rolle: Implementierer; keine Delegation, kein Commit, kein Push.
Repository und Arbeitsverzeichnis:
Change/Store und Planversion:
Aktuelle Phase, Versuch DeepSeek n/10 oder Sol n/5, verbrauchte Budgets:
Vollständiger Plan bzw. zugänglicher Planpfad:
Geltende Anweisungen und zwingend zu lesende Artefakte:
Erlaubter Umfang und Schutz vorbestehender Änderungen:
Vorherige Review-Befunde und aktueller Korrekturplan:
Auszuführende Aufgaben und Prüfungen:
Nutze nur die vorgesehene isolierte Testumgebung; verändere keine Live-Dienste.
Melde echte Blocker mit Belegen. Erweitere niemals stillschweigend den Umfang.
Beende vor Rückgabe alle eigenen schreibenden Prozesse.
Liefere den unten definierten Ergebnisbericht.
```

Ergebnisbericht des Implementierers:

```text
Status: ready_for_review | incomplete | error | blocked
Versuch und Planversion:
Umgesetzte Aufgaben und geänderte Dateien:
Relevante Verhaltensänderungen:
Prüfungen: Kommando, Arbeitsverzeichnis, Exitcode, Ergebnis/Logpfad
Nicht ausgeführte oder fehlgeschlagene Prüfungen und deren Auswirkungen:
Verbleibende Aufgaben, Unsicherheiten und Fehler:
Blocker: konkreter Befund und benötigte Entscheidung/externe Behebung
Eigene Prozesse: beendet oder genaue IDs noch laufender Prozesse
```

## Review-Auftrag für Sol oder Astra

```text
Rolle: Unabhängiger Code-Reviewer.
Modell: GPT-6.1 Sol Medium nach DeepSeek; GPT-6 Astra Medium für die
Erstprüfung nach Ende der DeepSeek-Phase und nach jeder Sol-Korrektur.
Nicht implementieren, nicht delegieren, nicht committen und keine Dateien
umschreiben. Nicht umschreibende Checks mit isolierten Testartefakten sind erlaubt.
Repository, Change, Versuch und Planversion:
Geltende Regeln, Spezifikation und Abnahmeszenarien:
Ausgangszustand und vorbestehende Änderungen:
Kumulativer Change-Diff einschließlich unversionierter Dateien:
Änderungen seit dem letzten Review und vorherige Befunde:
Implementiererbericht und Prüfbelege:
Prüfe eigenständig tatsächlichen Code, Verhalten, Umfang und Pflichtprüfungen.
Verifiziere behobene Befunde und prüfe Regressionen. Vertraue nicht allein den
Selbstauskünften des Implementierers. Arbeite keine unbeteiligten Altprobleme ab.
Liefere Urteil und Belege im folgenden Format.
```

```text
Urteil: passed | changes_required | blocked
Geprüfter Arbeitsstand: HEAD, Planversion, genauer Diff-/Inhaltsbeleg
Abdeckung: Anforderungen, Szenarien, erledigte und offene Tasks
Befunde: ID, Schwere, Datei/Stelle, Auswirkung, erwartetes Verhalten,
         Korrektur-Abnahmekriterium; bestehend oder durch Change verursacht
Prüfungen: selbst ausgeführt oder anhand konkreter Belege geprüft, Ergebnis
Ausgelassene Pflichtprüfungen und Einschränkungen:
Bei blocked: konkreter Blocker und erforderliche Entscheidung/externe Behebung
Bei passed: vollständiger freigegebener Umfang ohne offene Pflichtanforderungen
```

## Korrekturplan und Arbeiterwahl

```text
Bezug: Versuch und Review-Befund-IDs
Fehlerursache und Belege:
Konkrete Korrekturen innerhalb des bisherigen Umfangs:
Reihenfolge und zu erhaltende bereits korrekte Teile:
Erforderliche Tests und überprüfbare Abschlusskriterien:
Gewählter Arbeiter, nächste Versuchsnummer, verbleibendes Budget:
Begründung des nächsten Schritts nach dem festen Ablauf:
Sol passed oder DeepSeek-Limit → Astra; Astra-Befunde → Sol, falls Budget frei;
Astra passed → Commit; Astra-Befunde nach fünf Sol-Versuchen → failed.
```

## DeepSeek-Commit-Auftrag

```text
Rolle: Ausschließlich Commit-Arbeiter, DeepSeek via OpenCode.
Keine Codekorrekturen, Delegation, Pushes, Amendments oder Hook-Umgehungen.
Repository und erwarteter Parent-HEAD:
Commit-Versuch n/4; separates Budget, bisheriger Verlauf:
Nachweis der Commit-Autorisierung:
Astra-Freigabe und bestandene Pflichtprüfungen:
Exakte freigegebene Änderungen und Vergleichsbelege:
Ausgangszustand, fremde Indexeinträge und zu erhaltende Arbeitsbaumänderungen:
Lies und befolge den commit-Skill unverändert.
Prüfe vor dem Commit die tatsächlichen vorgesehenen Inhalte gegen die Freigabe.
Committe ausschließlich bereits gestagte, freigegebene Inhalte; nichts stagen.
Bei leerem Index oder fremden/nicht freigegebenen Indexeinträgen anhalten.
Den Index nicht umschreiben und fremde Änderungen erhalten.
Bei einem früheren unklaren Commit-Ausgang prüfe zuerst, ob er bereits existiert.
Melde Codefehler oder von Hooks veränderte Inhalte zurück; korrigiere sie nicht.
Melde einen Blocker bei untrennbaren Änderungen oder fehlender Berechtigung.
Berichte Commit-ID, Parent, Nachricht, enthaltene Änderungen, Hook-/Prüfergebnisse
und verbleibenden Arbeitsbaum/Index; bei Fehlern den exakten Befund.
```

Der Leiter gleicht den Bericht mit Git selbst ab. Nach einem bereits erfolgreichen
Commit ist allein die Verifikation fortzusetzen, nicht ein neuer Commit-Versuch.
