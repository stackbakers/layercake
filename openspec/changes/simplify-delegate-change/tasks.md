# Tasks

## 1. Schlanker Skillvertrag

- [ ] 1.1 Kanonischen delegate-change-Skill auf zwei Rollen, feste Reviewbasis, automatische Korrekturen, fünf Reviewrunden und Stagnationsabbruch umstellen; alle Szenarien aus attached-supervision und delegation-verification gegen den Text prüfen.
- [ ] 1.2 review-agent-Auflösung und Vorabprüfung verfügbarer Agentenwerkzeuge beschreiben; fehlende Voraussetzungen, Modellwunsch, OpenSpec-Auftrag und vorhandene Nutzeränderungen anhand konkreter Beispieldurchläufe prüfen und dokumentieren.
- [ ] 1.3 Root- und Provider-Einstiege auf den kanonischen Vertrag reduzieren; Strukturtests auf gültige Verweise und fehlende Duplikate anpassen und ausführen.

## 2. Runner und Integration entfernen

- [ ] 2.1 Vor Umstellung aktive Runner/Empfänger lesend prüfen; bei aktiven Prozessen Wechsel blockieren. Alten CLI-Einstieg, Runtime, Rollenprompts, Schemata und versionierte Runner-Konfiguration entfernen; per Dateiinventar prüfen, dass private Altdaten unverändert bleiben.
- [ ] 2.2 Ausschließlich Delivery-bezogene Docker-COPY/Symlink-, Smoke- und Telegram-Compose-Anbindungen entfernen; zugehörige Tests anpassen und mit Template-/Container-Strukturtests prüfen, dass allgemeine Harnesses und Sicherheitsprofile erhalten bleiben.
- [ ] 2.3 Alte Delivery-Testmodule und Fixtures entfernen, unabhängige Fälle aus Mischtests erhalten; Test-Discovery und Suche nach aktiven delivery-Imports dürfen keine verwaisten Referenzen ergeben.
- [ ] 2.4 Root-/Template-README und Entwicklungsdokumentation auf den neuen Einstieg umstellen; CLI-Wegfall, unveränderte Altdaten und separat erforderlichen Image-Neubau erklären. Aktive Links und Befehlsbeispiele prüfen; historische Archive unverändert lassen.

## 3. Integrierte Abnahme

- [ ] 3.1 In einem temporären Projekt einen beobachteten Agentendurchlauf mit eingebautem Fehler, Reviewbefund, Korrektur und erneutem review-agent durchführen; Gesamtchange-Prüfung, unabhängige Reviewer und automatische Fortsetzung nachweisen. Fehlende Toolverfügbarkeit ausdrücklich als offene Abnahme melden.
- [ ] 3.2 Szenariomatrix für sauberes Erstreview, niedrige Befundpriorität, unvollständiges Review, Rundengrenze, Stagnation, fehlenden Skill, fehlende Prüfung und Änderungen nach Review auswerten; Ergebnisse und etwaige nicht praktisch geprüfte Fälle knapp dokumentieren, keine künstliche Runner-Neuimplementierung als Test bauen.
- [ ] 3.3 Relevante Template-, Adapter- und Containerprüfungen sowie make check ausführen; neue Fehler beheben und unabhängige bestehende Fehler getrennt dokumentieren. Keine privilegierten Live-Checks ohne passende Freigabe starten.
- [ ] 3.4 Finalen Diff, verbleibende aktive Agent-Delivery-Verweise und OpenSpec-Delta-Konsistenz prüfen; openspec validate simplify-delegate-change --strict muss bestehen. Kein Commit, Image-Neubau oder Archivieren ohne Auftrag.
