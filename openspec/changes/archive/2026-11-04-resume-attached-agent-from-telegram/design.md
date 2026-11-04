# Design

## Context

Motivation siehe [proposal.md](proposal.md). Die Untersuchung ergab eine gespeicherte Telegram-Antwort, aber keinen laufenden Agententurn zur Übernahme. `dialog.wait` wartet bereits ohne fachliches Zeitlimit; ein weiterlaufender Werkzeugprozess hält den Modellturn jedoch nicht automatisch offen. Supervisorprompt und Skill müssen diese Unterscheidung eindeutig erklären.

`delivery/dialog.py` besitzt bereits eine private Mailbox mit Dateisperre, atomarem Schreiben, Fragen, Sitzungen und einem unabhängig laufenden Telegram-Empfänger mit exklusiver Empfängersperre. `answer` und der Telegram-Eingang verwenden dieselbe Antwortannahme. Dies sind die Integrationspunkte; eine weitere Datenbank ist nicht erforderlich.

Die lokal untersuchte Codex CLI 0.166.0 bietet `codex queue --thread <UUID> --message <text> --resume`. Laut [Codex-Queue-Dokumentation](https://learn.chatgpt.com/docs/developer-commands#codex-queue) benötigt Resume einen erreichbaren Daemon beziehungsweise Server; fehlgeschlagenes Resume kann trotz erfolgreichem Exit nur eine Warnung ausgeben. Die reine Queue-Rückgabe beweist daher keine Agentenübernahme. Ein echter Wiederaufnahmetest wurde bei der Untersuchung noch nicht durchgeführt und ist Abnahmekriterium dieses Changes.

## Goals / Non-Goals

**Goals:** Dieselbe Unterhaltung nach einer beantworteten strukturierten Frage fortsetzen, mit dauerhafter Antwort als Datenquelle und nachvollziehbarer Übernahme. Den vorhandenen Wartepfad und die Wiederaufnahme gegen gleichzeitige Verarbeitung absichern.

**Non-Goals:** Freie Telegram-Nachrichten automatisch als neue Agentenaufträge starten; weitere Harness-Adapter, Remote-Server-Konfiguration, eigene Daemons oder einen eigenen App-Server implementieren; Worker automatisch starten; Budgets oder Freigaben erweitern. Die Template-Trennung bleibt ein eigener Change.

## Decisions

### 1. Optionaler lokaler Queue-Adapter für eine feste Thread-UUID

`dialog open --codex-thread <UUID>` registriert die ausdrücklich gewählte Bindung zusammen mit der bestehenden Dialogsitzungs-ID und dem kanonischen Projektpfad. Die UUID stammt aus dem lokalen CLI-Kontext oder einer ausdrücklichen lokalen Eingabe, niemals aus Telegram. Format und Konsistenz mit dem verfügbaren lokalen Kontext werden geprüft; ein Widerspruch wird zurückgewiesen. Eine neue oder geschlossene Dialogsitzung widerruft die alte Bindung. Fragen speichern ihre ursprüngliche Sitzungs-ID, damit sie nicht nachträglich an einen anderen Thread geraten.

Ohne Option bleibt der bisherige manuelle Betrieb erhalten. Alte Mailboxen bekommen keine automatische Bindung. Der Adapter verwendet Argumentlisten ohne Shell, eine feste Nachricht mit Frage-/Sitzungskennung und einen begrenzten Prozess-Timeout. Der Antworttext wird aus der privaten Mailbox gelesen und nicht in Prozessargumenten kopiert. Die Queue-Nachricht fordert ausschließlich die Übernahme dieser Antwort an; sie ist keine zusätzliche Nutzerfreigabe.

Alternative: Ein eigener [App-Server-Client](https://learn.chatgpt.com/docs/app-server) könnte `thread/resume` und `turn/start` koordinieren, bringt aber einen zusätzlichen dauerhaften Protokollclient. Die vorhandene Queue ist der kleinere Integrationspunkt. Ein neuer `codex exec`-Supervisor oder automatische Auswahl des letzten Threads scheidet wegen konkurrierender Zuständigkeit beziehungsweise unklarem Ziel aus.

### 2. Bestehende Mailbox um einen Übergabedatensatz pro Antwort erweitern

Am gemeinsamen Annahmepunkt werden Antwort und Übergabedatensatz unter derselben vorhandenen Sperre atomar gespeichert. Der Telegram-Cursor wird weiterhin mit dem Eingangszustand persistiert. Der eindeutige Schlüssel besteht aus Sitzung und Frage; bereits beantwortete Fragen erzeugen keinen weiteren Auftrag. Ungebundene Fragen behalten ihren bisherigen Ablauf.

Der Datensatz enthält Bindung, Zustand, Versuchszähler und letzte Fehlermeldung. Zustände sind `pending`, `requested`, `claimed`, `acknowledged` sowie `needs-reconciliation`. Antwortspeicherung bleibt davon unabhängig sichtbar. Externe Queue-Aufrufe erfolgen außerhalb der Mailboxsperre. Der Empfänger prüft vor dem Aufruf die noch gültige Bindung; ein bereits unterwegs befindlicher Queue-Hinweis wird zusätzlich bei Übernahme gegen die aktuelle Sitzung geprüft und nach Schließen verworfen.

Der existierende Empfänger bearbeitet offene Übergaben auch nach Neustart. Pro Übergabe gibt es höchstens drei automatische Queue-Versuche mit mindestens 30 Sekunden Abstand. Warnungen, Fehler oder ausbleibende Übernahme bleiben sichtbar. Danach erfolgt weitere Zustellung nur durch ausdrücklichen lokalen Retry. Eine bestätigte oder bereits beanspruchte Antwort wird nicht erneut eingereiht. Ein Absturz zwischen Queue-Aufruf und Speicherung kann einen Hinweis duplizieren; der gemeinsame Übernahmepfad macht dies unschädlich. Versuchsbeginn und Zähler werden vor dem externen Aufruf gespeichert, damit Neustarts keine unbegrenzten Versuche verursachen.

Alternative: Nur nach Speicherung einen Prozess starten wäre kürzer, verliert jedoch die Wiederaufnahme beim Absturz dazwischen. Eine zusätzliche Outbox-Datenbank oder generische Jobverwaltung ist angesichts der vorhandenen atomaren Mailbox unnötig.

### 3. Ein gemeinsamer Claim-/Ack-Pfad für gebundene Antworten

Der wartende Aufruf und ein reaktivierter Turn beanspruchen dieselbe Antwort atomar. Nur der Gewinner erhält eine Verarbeitungserlaubnis mit Claim-Kennung. `dialog claim` und `dialog ack` unterstützen den reaktivierten Turn; der gebundene Wartepfad benutzt intern denselben Claim. Bestehende freie Dialognachrichten und ungebundene Fragen behalten ihre Schnittstellen. Ein fremder oder veralteter Claim darf keine Bestätigung schreiben.

Der Supervisor liest die gespeicherte Antwort, gleicht den Laufzustand ab, wendet die bestehenden Freigabe- und Budgetprüfungen an und bestätigt anschließend die Übernahme. Eine Wiederaufnahme während des noch aktiven Wartepfads ist erlaubt: Sie führt bei bereits beanspruchter oder bestätigter Antwort zu keiner erneuten Entscheidung. Das vermeidet eine unzuverlässige Erkennung, ob der Modellturn gerade lebt.

Ein verlorener Claim wird nicht allein nach Zeitablauf freigegeben. Der Status bleibt ungeklärt; ein expliziter Recovery-Schritt markiert `needs-reconciliation` und erlaubt erst nach Prüfung des Laufzustands eine erneute Übernahme. Es gibt keine Zusage exakt einmal ausgeführter externer Seiteneffekte über Prozessabstürze hinweg. Die Zusage umfasst exklusive Antwortübernahme und keine blinde Wiederholung einer möglicherweise bereits ausgeführten Aktion.

Alternative: Nur die Queue deduplizieren schützt nicht gegen den Wettlauf mit `wait`. Automatische Claim-Leases könnten laufende Aktionen nach einem langen Toolaufruf doppelt auslösen.

### 4. Unabhängiger Empfänger und klare Statusanzeige

Der bereits vorhandene `dialog serve` läuft in einem unabhängigen Terminal oder vorhandenen lokalen Prozessmanager. Seine bestehende Sperre verhindert zwei Empfänger. Dieser Change installiert keinen Dienst und startet keinen Codex-Daemon automatisch. Die Dokumentation beschreibt Start, Statusprüfung und manuelle Wiederaufnahme mit einer bereits gespeicherten Antwort.

Ein lokaler Dialogstatus zeigt Bindung, letzte Empfängeraktivität sowie Antwort- und Übergabestatus einschließlich Fehler, Retry und Recovery an. Fehlende oder veraltete Empfängeraktivität wird als unbekannt beziehungsweise möglicherweise ausgefallen bezeichnet; sie beweist keinen Prozesszustand. Telegram-Empfangsbestätigungen unterscheiden Speicherung von Agentenübernahme und versprechen bei Queue-Erfolg keine bereits laufende Verarbeitung.

Skill und Supervisorprompt behandeln ein Werkzeug-Yield als Anlass, denselben Wartevorgang weiter zu verfolgen. Eine offene Frage allein ist kein Grund für eine abschließende Antwort. Das verbessert den normalen Ablauf; Prozessende, Verbindungsverlust oder Plattformlimits lassen sich damit nicht ausschließen. Dafür dient die optionale Wiederaufnahme.

## Risks / Trade-offs

- [Codex-Queue und aktiver CLI-Thread verhalten sich versionsabhängig] → CLI-Fähigkeit prüfen und den echten lokalen Daemon mit beendeter sowie aktiver Unterhaltung testen; ohne Nachweis keine automatische Wiederaufnahme als abgenommen melden.
- [Daemon oder Empfänger fehlt] → Antwort dauerhaft erhalten, Fehler/fehlende Aktivität sichtbar machen, gespeicherte Antwort manuell übernehmen oder Retry auslösen.
- [Absturz nach fachlicher Aktion vor Ack] → ungeklärten Claim sichtbar lassen und Zustand abgleichen; keine automatische Wiederholung der Aktion.
- [Veraltete Bindung oder doppelte Queue-Nachricht] → Sitzungsprüfung beim Versand und bei Übernahme sowie gemeinsamer Claim.
- [Ungeprüfte externe Inhalte] → bestehende Telegram-Autorisierung vor Antwortannahme erhalten; keine Zielwahl oder Shell-Auswertung durch Nachrichtentext.

## Migration Plan

1. Mailbox-Erweiterungen rückwärtskompatibel lesen; bei alten Fragen ohne Sitzung keine Bindung erraten. Status und manuellen Ablauf zuerst erhalten.
2. Adapter, Claim/Ack, begrenzte Wiederholung und Supervisoranleitung gemeinsam ausliefern. Codex-Bindung bleibt ausdrücklich optional.
3. Automatisierte Ausfall- und Konkurrenztests sowie einen echten Same-Thread-Wiederaufnahmetest durchführen. Ergebnisse und getestete CLI-Version dokumentieren.
4. Zur Deaktivierung Bindung schließen und manuellen Ablauf verwenden; Antworten bleiben erhalten. Vor einem Downgrade ungeklärte Claims abgleichen und aktive Waiter beenden, damit alter Code keine bereits verarbeitete Antwort erneut übernimmt. Keine Mailbox löschen.
