---
name: delegate-change
description: Entwicklungsaufgaben oder vorhandene OpenSpec-Changes in der aktiven Sitzung implementieren, committen und mit review-agent unabhängig prüfen, bis keine offenen Befunde bleiben.
---

# Delegate Change

Die aufrufende Sitzung ist Supervisor; empfohlen ist GPT-6.1 Sol High. Behaupte
keinen Modellwechsel, wenn die Plattform ihn nicht anbietet. Nutze native
Agentenwerkzeuge, keine Provider-CLIs und keinen zusätzlichen Supervisorprozess.

## Voraussetzungen und Ausgangsstand

1. Prüfe die aktuelle native Werkzeugliste und aufgelöste Skillpfade mit
   `python3 <skill>/scripts/check-platform.py --provider codex --evidence /tmp/session-evidence.json`.
   Die Evidenz enthält `capabilities` (spawn_agent, send_message, wait_agent, queue)
   und `skills` (commit/review-agent mit tatsächlich aufgelösten SKILL.md-Pfaden).
   Inventar aus der aktuellen Sitzung verwenden; keine CLI-Namen als Funktionsbeleg.
   Lies Originalauftrag, geltende AGENTS.md und bei OpenSpec alle Change-Artefakte.
   Prüfe native Delegation und Modellverfügbarkeit sowie die über die aktuelle
   Skillauflösung auffindbaren Skills `commit` und `review-agent`; lies beide.
   Fehlt eine Voraussetzung, melde den konkreten Blocker vor Implementierungsbeginn.
   Keine erfundenen Ersatzprompts und keine stillen Modellsubstitutionen.
2. Halte Ausgangscommit (`git rev-parse HEAD`), Ausgangsstatus und vorhandene
   Nutzeränderungen fest. Diese Basis bleibt für alle Reviews gleich. Dokumentiere
   den beauftragten Umfang und erforderliche Prüfungen. Behandle bestehende
   Änderungen als Ausgangsstand und erhalte sie.
3. Vor jeder Implementierung die [Telegram-Startprüfung](references/telegram.md#bei-jedem-aufruf)
   ausführen: vorhandene autorisierte Bindung weiterverwenden oder kontrolliert
   mit `adopt --thread UUID` übernehmen. Kein `bind` als Ersatz für die Übernahme.
   Ohne Token, autorisierte Daten oder funktionierende Bridge ausdrücklich auf
   lokale Fortsetzung hinweisen und lokal weiterarbeiten; keine Zustellung behaupten.
4. Beim Umstieg alte Runner und abzulösende Empfänger lesend prüfen. Ist einer
   aktiv, dessen geordnetes autorisiertes Ende abwarten; keine Prozesse ungefragt
   beenden. Der weiterverwendete Empfänger der eigenen Bindung bleibt aktiv. Alte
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

Verbindliche Prüfung bei jedem Aufruf, Einrichtung und Bedienung: [Telegram](references/telegram.md). Vor und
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

## Versionsabschluss

Nach erfolgreicher Implementierung eines Features, Bugfixes oder Changes eigene
Änderungen gezielt stagen und mit dem `commit`-Skill committen. Dieser Auftrag
autorisiert das Staging eigener Änderungen und den lokalen Versionsabschluss;
der `commit`-Skill selbst bleibt auf den bereits vorhandenen Index beschränkt.
Bei fremden gestagten Änderungen, Konflikten oder nicht sicher trennbaren
Nutzeränderungen anhalten; fremde Änderungen erhalten, kein Reset oder Stash.
Reine Planung, Proposals und Analysen lösen diese Commit-/Tag-Pflicht nicht aus.

Nach allen erforderlichen Prüfungen genau einen annotierten lokalen Tag
`vMAJOR.MINOR.PATCH` auf den Abschlusscommit setzen. Bei Delegation erst nach
vollständigem unabhängigem Review ohne offene Befunde des unveränderten letzten
Commits taggen, niemals einzelne Reparaturrunden. Fehlende Prüfungen oder offene
Befunde blockieren den Versionsabschluss. Weitere Änderungen erfordern erneute
Prüfung und gegebenenfalls erneutes Review vor dem Tag.

Als Basis den numerisch höchsten vorhandenen stabilen Tag im Format
`vMAJOR.MINOR.PATCH` verwenden (keine führenden Nullen außer `0`); Prereleases und
andere Namen ignorieren. Inkompatible Änderungen erhöhen Major und setzen Minor
und Patch auf null; kompatible Features erhöhen Minor und setzen Patch auf null;
übrige Änderungen erhöhen Patch. Der stärkste Änderungstyp gewinnt. Beispiele
ab `v1.2.3`: inkompatibel → `v2.0.0`, Feature mit Fix → `v1.3.0`, Fix → `v1.2.4`.
Ohne stabilen Basistag `v0.1.0` verwenden.

Bei Wiederaufnahme zuerst Tags am Abschlusscommit prüfen: einen bereits passend
annotierten Abschlusstag wiederverwenden und berichten, keinen zweiten anlegen.
Den gewählten Namen unmittelbar vor `git tag -a VERSION COMMIT -m BESCHREIBUNG`
auf Kollision prüfen. Zeigt er auf einen anderen Commit oder ist er kein passender
annotierter Tag, Konflikt melden; niemals Tags überschreiben, löschen oder
verschieben. Anschließend Tagtyp (`git cat-file -t refs/tags/VERSION` muss `tag`
sein), Zielcommit (`git rev-parse VERSION^{commit}`) und Commit-ID prüfen und
berichten. Push, Veröffentlichung und Deployment benötigen gesonderte Aufträge.
