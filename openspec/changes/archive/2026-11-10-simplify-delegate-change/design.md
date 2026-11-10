# Design

## Context

Siehe proposal.md. Der bisherige Runner kombiniert 18 Module, Providersteuerung, Budgets und persistente Ausführungsnachweise. Die vorhandene Telegram-Anbindung unterstützt freie Nachrichten, ist jedoch eng mit Runner-Konfiguration und Frageübergaben gekoppelt. Der neue Ablauf behält nur sitzungsbasierte Agentenkoordination und einen eigenständigen Nachrichtentransport.

## Goals / Non-Goals

**Goals:** Implementieren → commit → review-agent → Reparieren → commit → review-agent, bis keine offenen Findings verbleiben; Aufwandsgerechte Modelle und freie Telegram-Steuerung.

**Non-Goals:** Neuer Workflowrunner, Ressourcenregister, Modellpreisverwaltung, separate Abschlussrolle, neue Sandbox, automatische Archivierung oder Push. Keine Ausführungs- oder Rundengrenzen.

## Decisions

1. Der Supervisor bleibt die aufrufende Sitzung; GPT-6.1 Sol High ist die Empfehlung. Kein vorgetäuschter Modellwechsel: wenn die Plattform keinen Sitzungswechsel anbietet, tatsächliches Modell transparent lassen. Implementierer pro Runde nach AGENTS-Kriterien aus gpt-6.1-terra oder gpt-6.1-sol mit low/medium/high wählen. Erstes Review gpt-6-astra/high; danach gpt-6-astra/low, medium oder high begründet nach Umfang. Keine stillen Modellsubstitutionen bei fehlender Verfügbarkeit.
2. Native Agentenwerkzeuge; genau ein Schreiber, frischer Reviewer je Review. review-agent und commit über Skillauflösung finden, keine absoluten Home-Pfade. Reviewer erhalten Ausgangscommit, gesamten Change, letzten Rundencommit, Originalauftrag und offene Findings. Unvollständige Reviews zählen nicht als Freigabe. Bei wiederkehrenden Fehlern Diagnose und Modellwahl anpassen; keine automatische Abbruchzahl.
3. Der Nutzer autorisiert gezieltes Staging der eigenen Rundenänderungen durch den Implementierer vor Aufruf von commit. commit selbst verändert den Index nicht. Bei fremden gestagten Änderungen, nicht trennbaren Nutzeränderungen oder Konflikten vor dem Commit anhalten; kein Reset, Stash oder fremder Commit. Kein leerer Commit für eine reine begründete Befundklärung. Erfolgreiche Commit-ID dokumentieren; Hooks nicht umgehen. Review erst nach erfolgreichem Rundencommit; Push und Amend nicht autorisiert.
4. Schlanke Telegram-Brücke als eigenständiges Python-Programm, ohne Delivery-Importe oder neue Pakete. Private dauerhafte Inbox/Outbox, atomare Speicherung und Dateisperre; ein Empfänger je Bot/Projekt. Explizite lokale Bindung an Projekt, Supervisor-Thread und autorisierten privaten Chat/Benutzer. Token ausschließlich Umgebung. Freier Text wird als Daten gespeichert, nie als Shellbefehl ausgeführt. Nachrichten verschiedener Sitzungen nicht automatisch übernehmen.
5. Die Brücke kann über den lokal verfügbaren Codex-Queue-Befehl dieselbe gebundene Unterhaltung benachrichtigen, auch bei freiem Text. Nur ein Hinweis mit Nachrichten-ID geht in die Plattformqueue; der Supervisor liest den gespeicherten Inhalt und bestätigt nach Bearbeitung. Ein Queue-Erfolg ist keine Erledigung. Bei Transportfehlern bleibt die Nachricht offen und erneut zustellbar; unklare Übernahmen werden sichtbar statt blind wiederholt. Vor/nach jedem Arbeitsschritt und während Wartephasen auf Nachrichten prüfen. Pause/Abbruch wirken an der nächsten sicheren Werkzeuggrenze; keine garantierte sofortige Unterbrechung laufender Werkzeuge. Plattformfreigaben bleiben erforderlich.
6. Keine Worker-, Run-, Review- oder Warte-Deadlines. Kurze Netzwerk-Timeouts und Pollingintervalle begrenzen nur einzelne Transportversuche; sie beenden weder Auftrag noch Nachrichtenhaltung. Ohne Token/Botbindung keine Zustellung behaupten; lokale Implementierung und Tests bleiben möglich. Einrichtung ist dokumentiert, kein Token in Logs.
7. Kanonischer Skill im Template, dünne Root-/Provider-Verweise. Alten Runner, seine Schemata, Prompts, CLI und ausschließlich zugehörige Tests entfernen. Telegram erhält einen eigenen Einstieg; Compose-Tokenzuführung bleibt. Docker-COPY/Symlink und Smokeprüfungen auf den neuen Helfer umstellen. Allgemeine Harnesses und Container-Schutzmechanismen erhalten.

## Risks / Trade-offs

- Native Sitzungen garantieren keine unbegrenzte Lebensdauer → keine künstlichen Limits; Unterbrechungen und Wiederaufnahmegrenzen ehrlich melden.
- Netzwerkabbruch nach Telegram-Versand → Statusmeldungen können doppelt zugestellt werden; Inbox anhand Update-ID deduplizieren.
- Fehlende Queue-/Daemon-Unterstützung → Meldungen dauerhaft erhalten, Fehler sichtbar und manuelle Übernahme ermöglichen; keine neue Supervisorinstanz starten.
- Unbegrenzte Runden verursachen unbestimmten Aufwand → Nutzer kann über Telegram stoppen; keine erfundenen Budgets.
- review-agent fehlt in neuen Umgebungen → vor Implementierung als Voraussetzung melden, keinen Ersatzprompt erfinden.

## Migration Plan

Aktive alte Prozesse vor Umstellung lesend prüfen; nicht ungefragt beenden. Private alte Laufdaten und Credentials unverändert lassen; neue Brücke nutzt eigenen privaten Zustand. Alte Konfiguration wird nicht als Freigabe übernommen. Bestehende Images benötigen separat beauftragten Neubau. Kein automatisches Deploy, Archivieren oder Umschreiben der Git-Historie. Historische Spezifikationen bleiben erhalten; Deltas ersetzen die geltenden Runner-Verträge bei späterer Synchronisierung.
