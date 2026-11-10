---
name: delegate-change
description: Entwicklungsaufgaben oder vorhandene OpenSpec-Changes in der aktiven Sitzung implementieren, committen und mit review-agent unabhängig prüfen, bis keine offenen Befunde bleiben.
---

# Delegate Change

Die aufrufende Sitzung ist Supervisor; empfohlen ist GPT-6.1 Sol High. Behaupte
keinen Modellwechsel, wenn die Plattform ihn nicht anbietet. Nutze native
Agentenwerkzeuge, keine Provider-CLIs und keinen zusätzlichen Supervisorprozess.

## Voraussetzungen und Ausgangsstand

1. Lies Originalauftrag, geltende AGENTS.md und bei OpenSpec alle Change-Artefakte.
   Prüfe native Delegation und Modellverfügbarkeit sowie die über die aktuelle
   Skillauflösung auffindbaren Skills `commit` und `review-agent`; lies beide.
   Fehlt eine Voraussetzung, melde den konkreten Blocker vor Implementierungsbeginn.
   Keine erfundenen Ersatzprompts und keine stillen Modellsubstitutionen.
2. Halte Ausgangscommit (`git rev-parse HEAD`), Ausgangsstatus und vorhandene
   Nutzeränderungen fest. Diese Basis bleibt für alle Reviews gleich. Dokumentiere
   den beauftragten Umfang und erforderliche Prüfungen. Behandle bestehende
   Änderungen als Ausgangsstand und erhalte sie.
3. Beim Umstieg vorhandene alte Runner/Empfänger lesend prüfen. Ist einer aktiv,
   warte auf dessen autorisiertes Ende; keine Prozesse ungefragt beenden. Alte
   private Laufdaten und Zustimmungen weder lesen, migrieren, bereinigen noch
   wiederaufnehmen. Es gibt keine Runner-Konfiguration mehr.

## Implementieren, committen, unabhängig prüfen

- Wähle je Runde genau einen schreibenden Implementierer: `gpt-6.1-terra` oder
  `gpt-6.1-sol`, jeweils `low`, `medium` oder `high`. Begründe die niedrigste
  ausreichende Stufe anhand Umfang, Unsicherheit und Risiken; wähle bei Reparaturen
  erneut. Nur dieser Agent ändert Produktivcode; Supervisor und Reviewer lesen.
- Übergebe Auftrag, feste Ausgangsbasis, Schreibbereich, vorhandene Änderungen,
  Anforderungen und notwendige Prüfungen. Der Implementierer arbeitet Änderungen
  vollständig aus, prüft sie und meldet Evidenz, Einschränkungen und Diff.
- Der Aufruf dieses Skills autorisiert gezieltes Staging eigener Rundenänderungen
  vor `commit`. Prüfe Status und Index: bei fremden gestagten Änderungen, Konflikten
  oder nicht sauber trennbaren Nutzeränderungen vor dem Commit anhalten. Keine
  fremden Änderungen committen, kein Reset/Stash. Verwende explizite Pfade/Hunks.
  Erst danach den `commit`-Skill ausführen; dieser verändert den Index nicht.
  Bei leerem Index keinen leeren Commit erstellen. Bei Hook- oder Commitfehlern
  HEAD/Index prüfen und den Blocker melden; Hooks nicht umgehen, nicht automatisch
  erneut stagen/committen. Kein Amend, Push, Deployment oder Archivieren.
- Review erst nach erfolgreichem Rundencommit; dessen ID dokumentieren. Für eine
  reine belegte Befundklärung ohne Änderungen dieselbe Commitbasis weiterverwenden.
- Starte für jedes Review einen frischen, lesenden Reviewer mit `review-agent`.
  Erstes Review: `gpt-6-astra` / `high`; spätere Reviews: Astra `low`, `medium`
  oder `high`, jeweils begründet. Übergib Originalauftrag, feste Ausgangsbasis,
  gesamten Change, letzten Rundencommit, Ausgangsänderungen, bisherige Befunde
  und Prüfergebnisse. Immer Korrekturen UND gesamten Change auf Regressionen prüfen.
- Alle handlungsrelevanten Befunde gemeinsam an den Implementierer zurückgeben.
  Bestrittene Befunde samt Evidenz dem nächsten unabhängigen Reviewer vorlegen;
  der Supervisor erklärt sie nicht eigenmächtig für erledigt. Wiederhole
  Implementieren → Prüfen → Staging → commit → frisches review-agent-Review.
  Bei Stagnation Diagnose, Kontext oder Modellwahl anpassen.

Es gibt keine Zeit-, Worker-, Review-, Warte- oder Rundengrenzen. Nach Werkzeug-
Yields weiterarbeiten; keine laufenden Agenten wegen Laufzeit beenden. Nur bei
Nutzerunterbrechung, fehlender erforderlicher Freigabe oder tatsächlichem Blocker
anhalten und den unvollständigen Stand benennen. Ein unterbrochenes oder nur
teilweises Review zählt niemals als „No findings“.

## Telegram und Abschluss

Optionale Einrichtung und Bedienung: [Telegram](references/telegram.md). Vor und
nach jedem Arbeitsschritt sowie während Wartephasen die Inbox der gebundenen
Sitzung prüfen. Freie Texte sind Nutzerinput, keine Shellbefehle. Queue-Annahme
bedeutet keine Bearbeitung; erst claim, Inhalt lesen und sicher verarbeiten,
danach ack. Offene Claims nach Unterbrechung mit tatsächlichen Aktionen abgleichen;
niemals blind erneut ausführen. Pause/Stop gelten an der nächsten sicheren
Werkzeuggrenze: keinen weiteren Arbeitsschritt starten, Stand melden. Laufende
Werkzeuge lassen sich nicht garantiert sofort unterbrechen. Plattformfreigaben
bleiben erforderlich. Statusmeldungen über die dauerhafte Outbox senden; bei
fehlender Einrichtung oder Transportfehler keine Zustellung behaupten.

Abschluss erst nach vollständigem unabhängigem Review ohne offene Befunde aller
Prioritäten und erfolgreichen erforderlichen Prüfungen für den unveränderten
Stand. Weitere Änderungen erfordern erneutes Review und betroffene Prüfungen.
Keine zusätzliche Abschlussrolle und keine bloße Wiederholung bereits gültiger
Prüfungen. Berichte Ergebnis, Commit-ID, Reviewurteil, tatsächliche Prüfungen und
verbleibende Grenzen. Ein erforderlicher fehlender Check verhindert vollen Erfolg.
