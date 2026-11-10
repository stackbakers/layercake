# Design

## Context

Siehe proposal.md für Motivation und Umfang. Die kanonische Runtime liegt unter template/.agents/skills/delegate-change; der Root lädt sie über Adapter. 18 Runtime-Module, zehn Schemata und zehn Delivery-Testmodule bedienen vier Workerrollen und die Sitzungskoordination. Eigene Reviewer-Prompts ersetzen bisher review-agent; approved akzeptiert offene Warnungen. Die fünf betroffenen Hauptspecs verlangen ausdrücklich Funktionen, die nun entfallen; die Deltas ersetzen diese Verträge bewusst.

## Goals / Non-Goals

**Goals:** Ein verständlicher Skillvertrag, zwei Arbeitsrollen, automatische Korrekturrunden, nachvollziehbarer Abschluss.

**Non-Goals:** Eigener Scheduler, Providerprozesse, Datenbank, Telegram, Kostenabrechnung, persistente Wiederaufnahme, allgemeiner Containerumbau. Keine Garantie unbeaufsichtigter Ausführung nach Ende der Sitzung.

## Decisions

1. Native Agentenwerkzeuge der aktiven Sitzung verwenden. Der Koordinator delegiert die Implementierung und startet für jedes Review einen frischen Agenten; Worker delegieren nicht weiter. Kein neuer Runner und kein Simple-Modus neben der alten Implementierung. Damit entfallen deren parallele Wartungs- und Konfigurationspfade.
2. review-agent als installierte Voraussetzung nutzen. Vor Änderungen den Skill über die verfügbare Skillauflösung finden und lesen; dem Reviewer den aufgelösten Pfad und das Reviewziel explizit übergeben. Keine fest codierten Home-Pfade, kein Kopieren des lokal installierten Systemskills ins Template und keine Ersatzprompts. Fehlende Installation wird als Voraussetzung gemeldet. Das Template dokumentiert diese Abhängigkeit.
3. Ausgangsstand vor Delegation erfassen: Auftrag, Kriterien, betroffene Dateien, Git-Basis und vorhandene Änderungen einschließlich unversionierter Dateien. Ein temporärer Baseline-Snapshot darf für die Reviewabgrenzung verwendet werden; kein automatischer Commit oder Stash. Vorhandene Änderungen erhalten. Bei unerwarteten parallelen Änderungen Konflikt klären, keine automatische Rücksetzung. Jeder Reviewer erhält Gesamtänderung, Originalauftrag, Prüfresultate und bisherige Befunde; Reparaturfeedback ersetzt nicht die ursprünglichen Anforderungen.
4. Nur ein Implementierer schreibt; derselbe Agent kann Korrekturen übernehmen. Erfolg verlangt No findings und gültige Prüfresultate. Wiederholungsgrenze: standardmäßig fünf Reviews insgesamt, im Auftrag überschreibbar. Stagnation: gleicher fachlicher Befund nach zwei Korrekturversuchen ohne belegbaren Fortschritt. Widersprochene Befunde gehen mit Evidenz zurück an den Reviewer. Keine zusätzliche Final-Reviewer-Rolle.
5. Kanonischer Skilltext im Template; Root- und Provider-Einstiege werden kurze Verweise auf diesen Vertrag. Keine duplizierten Prompts oder Schemata. Provider ohne erforderliche Agentenwerkzeuge erhalten eine klare Voraussetzungsbeschreibung statt eines neuen Adapters.
6. Alte Runtime und ihre ausschließlichen Anbindungen entfernen: CLI, Prompts, Schemata, Konfiguration, Telegram-Compose-Einträge, Docker-COPY/Symlink und Delivery-spezifische Smokeprüfungen. Allgemeine Harnessinstallation, Bubblewrap und Container-Schutzprofile nicht pauschal entfernen: sie haben eigenständige Nutzer. Dokumentations- und Testreferenzen gezielt nachführen.
7. Verifikation des instruktionalen Ablaufs durch eine kleine Szenariomatrix und beobachtete Agentendurchläufe; keine nachgebildete Python-Zustandsmaschine nur für Tests. Automatische Strukturtests prüfen kanonische Einstiege, fehlende Altverweise und Template-Auslieferung. Laufzeitbezogene alte Tests entfallen zusammen mit ihrem Produktcode.

## Risks / Trade-offs

- Sitzungsabbruch → Kein dauerhafter Resume-Vertrag; offene Befunde und Stand als Übergabe festhalten, bei Fortsetzung neu prüfen.
- Fehlender review-agent im Zielprojekt → Vorabprüfung und dokumentierte Installation als Voraussetzung; keine heimliche Ersatzimplementierung.
- Instruktionen erzwingen keine OS-Isolation → Bestehende Plattformberechtigungen und AGENTS-Regeln gelten; keine Bypass-Flags oder Privilegienausweitung.
- Entfernung der CLI bricht bestehende Abläufe → Breaking Change dokumentieren; kein permanenter Kompatibilitätsrunner.
- Große Testlöschung kann unabhängige Abdeckung entfernen → Mischtests auf Template-, Container- oder Adapterverhalten prüfen und diese Fälle erhalten.

## Migration Plan

1. Aktive Altprozesse und Integrationsstellen lesend prüfen. Bei aktiven Prozessen vor dem Wechsel anhalten und deren autorisiertes Ende abwarten.
2. Schlanken Skill und Referenzeinstiege umstellen; Runtime und ausschließlich zugehörige Integrationen gemeinsam entfernen.
3. Versionierte Runner-Konfiguration entfernen; private .git/agent-delivery-Daten, lokale Konfiguration, Credentials und Telegram-Dateien unangetastet lassen. Bestehende Ignore-Regeln für private Altdaten erhalten.
4. Bereits gebaute Images enthalten die alte Installation bis zu einem explizit beauftragten Neubau. Dies dokumentieren; weder Neubau noch Neustart automatisch auslösen.
5. Relevante Tests und Szenarien prüfen. Rückkehr bei Bedarf durch Wiederherstellen des alten Quellstands in einem separaten Checkout; private Daten nicht konvertieren oder löschen. Kein automatischer Git-Reset.
