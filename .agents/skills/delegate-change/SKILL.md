---
name: delegate-change
description: Entwicklungsaufgaben oder OpenSpec-Changes rollenbasiert delegieren, budgetiert umsetzen und unabhängig prüfen; einschließlich Erstkonfiguration, config, help und Wiederaufnahme über agent-delivery.
---

# Delegate Change

Die aufrufende Sitzung übernimmt die Supervisorrolle. Verwende
`agent-delivery`, lokal alternativ `scripts/agent-delivery` relativ zu diesem Skill.
Rollen sind keine Modellnamen: Nur bestätigte Ressourcen aus dem lokalen Register
wählen. Der Runner erzwingt Aufruf-/Zeitgrenzen, Schreibbereiche und Snapshot-Gates.
Die außerhalb des Runners entstandene Supervisornutzung ist nicht vollständig messbar.

## Supervisor in der aufrufenden Sitzung

Für interaktive Aufträge ist `attached` der bevorzugte Ablauf: Die aufrufende
Sitzung ist selbst Supervisor; starte keinen zusätzlichen Supervisor-Harness.
Empfohlene Sitzungswahl: **GPT-6.1 Sol Medium** für mehrstufige Koordination.
Dies ist eine lokale Einsatzempfehlung, keine Leistungs- oder Preisgarantie.
Der Nutzer wählt das Sitzungsmodell in der Oberfläche; der Skill wechselt es nicht.
Eine abweichende Modellwahl ist kein Grund, einen zweiten Supervisor zu starten.

Lies im Attached-Modus den Supervisorprompt, Originalauftrag und Laufzustand.
Starte `run`/`resume` im Vordergrund; verfolge laufende Werkzeugprozesse über
deren Sitzung mit Warteintervallen unter 60 Sekunden. Bei `NEEDS_SUPERVISOR` lies
Feedback und Evidenz und übermittle selbst eine validierte Entscheidung über
`resume --decision DATEI`. Setze die Schleife im selben Turn fort, ohne ein „go“
für Routineplanung, erlaubte Reparaturen oder Reviews anzufordern. Die Sitzung
koordiniert, Implementierer ändern Code und unabhängige Reviewer prüfen ihn.

Melde Phasenwechsel, Befunde und Prüfergebnisse knapp; bei längerer Arbeit
spätestens ungefähr alle 60 Sekunden mit aktuellem Stand und nächstem Schritt.
Ein Heartbeat ist kein fachlicher Fortschritt. Frage nur bei fehlender Freigabe,
wesentlicher fachlicher Unklarheit oder tatsächlichem Infrastrukturblocker.
Beende den Turn erst bei geprüftem Abschluss, expliziter Unterbrechung oder
notwendigem Nutzereingriff; niemals bloß an einer internen Supervisorübergabe.
Freier Dialog und ungebundene Fragen benötigen eine aktive Sitzung. Eine ausdrücklich
gebundene Antwort kann dieselbe Codex-Unterhaltung gezielt wiederaufnehmen, sofern
Queue und Daemon verfügbar sind.
Die externe Supervisornutzung bleibt außerhalb der vollständigen Runner-Messung.

## Einstieg

- Eingabe `help`: `agent-delivery help`, ohne Setup oder Modellaufruf.
- Eingabe `config`: `agent-delivery config`. Ohne TTY `config show --json` lesen,
  die vier Gruppen mit der Fragemöglichkeit der Sitzung bestätigen lassen und
  die expliziten Werte über `config --file DATEI --accept-defaults` speichern.
  Keine stillschweigende Zustimmung und keine geratenen Modell-IDs.
- Aufgabe: `run --task-file DATEI` nach [Auftragsformat](../delegate-change/contracts/task.schema.json).
- OpenSpec: `run --change ID`; vorhandene Anforderungsdateien vorher lesen.
- Bestehender Lauf: `status RUN`, dann `resume RUN --decision DATEI`.

Bei `CONFIG_REQUIRED` die Einrichtung erledigen und den ursprünglichen Auftrag
fortsetzen. Der lokal gewählte `execution.mode` bestimmt die Ausführung: `direct` startet
Worker und Prüfungen als Prozesse in der Supervisorumgebung, `sandbox` verwendet
Bubblewrap. Bei Ressourcenfehlern niemals automatisch den Modus wechseln. `doctor` ist kostenlos;
`doctor --live --resource ID --accept-cost` benötigt ausdrücklich autorisierte
Providerkosten und umfasst höchstens einen zeitbegrenzten Aufruf.

## Autonomes Profil und Übergabe

`agent-delivery config profile autonomous` setzt größere Budgets für die aktive
Attached-Sitzung. Profilwerte stehen in [Hilfe und Konfiguration](references/help.md).

Nach `PASSED` den privaten `completion.json`-Nachweis lesen und Ergebnis, genaue
Snapshotbindung, Prüfungen, Budgets und Messlücken übergeben. Verbleibende
Spezifikationssynchronisierung/Archivierung ausdrücklich nennen; ohne entsprechenden
Auftrag weder archivieren noch committen. Der Runner verändert hierfür keine Projektdateien.

## Adaptive Steuerung

Lies [Supervisorprompt](prompts/supervisor.md) und bei Übergaben das
[Entscheidungsformat](contracts/decision.schema.json). `NEEDS_SUPERVISOR` ist im Attached-Modus eine
normale Übergabe an die aufrufende Sitzung. Ein angehaltener Attached-Erstlauf erzeugt `plan.proposal.json` im gemeldeten privaten
Run-Verzeichnis unter `<git-common-dir>/agent-delivery/runs/RUN/`. Prüfe den Vorschlag,
zerlege bei Bedarf in zusammenhängende Pakete und bestätige mit `resume --decision`.
Jedes Paket nennt Kriterien, Abhängigkeiten, Kontext, Schreibbereich, Nichtziele,
Prüf-IDs und Minutenlimit. Die Vereinigung muss die ursprünglichen Kriterien erhalten.

1. Günstige geeignete Implementierer bevorzugen. Architekturfragen vor Delegation
   klären; Hinweise auf vorhandene Muster statt einer vorsorglichen Eigenimplementierung.
2. Nach Befunden Kontextlücke, Anforderungsunklarheit, Umgebung, Fehlalarm und
   Implementierungsschwäche unterscheiden. `continue` enthält präzise neue Hinweise;
   `plan` zerlegt neu, `diagnose` beauftragt einen lesenden Spezialisten.
3. Wiederkehrende Fehler durch Diagnose oder neuen Zuschnitt auflösen. Keine blinden
   Wiederholungen. Befunde nur mit konkreter Evidenz über `reject_findings` schlichten;
   der Runner verlangt danach ein erneutes Review.
4. `soft_limits` nur begründet innerhalb harter Grenzen ändern. Alle Zähler gelten
   für den gesamten Run und bleiben bei Neuplanung und Resume erhalten.
5. Teure Implementierung benötigt `resource` plus `exception`: Blocker, versuchte
   Alternativen, begrenztes Ziel, enger Schreibbereich, Minutenlimit und Rückkehr
   zum günstigen Implementierer. Keine großen Refactorings als finale Notfallreparatur.
6. Tests und normale erfolgreiche Übergänge erledigt das CLI ohne weiteren Supervisor.
   Im Direktmodus verwenden Prüfungen die vorhandene Umgebung einschließlich
   Docker-Zugang; ein Broker ist nicht erforderlich. Im Sandboxmodus bleibt der
   optionale Prüf-Broker verfügbar; keine Host-Sockets in Sandboxen durchreichen.
   Finale Reparatur bleibt ein separater schreibender Aufruf, danach unabhängiges
   Review mit frischem Kontext und erneute Verifikation.

Supervisor, Reviewer, Spezialist und Abschlussprüfer ändern keinen Produktivcode.
Arbeitsagenten dürfen keine weiteren Agenten starten. Keine unbeauftragten Commits,
Pushes, Merges oder Deployments; auch Konfigurationsflags erteilen keine Autorisierung.
`PASSED` gilt nur für den gemeldeten Snapshot und die konfigurierten Kriterien.

## Referenzen und Abschluss

[Hilfe und Konfiguration](references/help.md), [Adapter-/Installationsnachweise](references/harnesses.md),
[Workerprotokoll](references/worker-protocol.md), [Ergebnisformat](contracts/report.schema.json).
Die Rollenprompts unter `prompts/` werden vom Runner zugewiesen. Modelle liefern
Berichte, aber nur beobachtete Tests zählen als Runner-Prüfevidenz.
Beobachtungen sind vorläufig, keine Modellrangliste. Keine automatische Änderung
von Skill, Sicherheitsregeln oder harten Budgets aus Logs.

Berichte Ergebnis, Snapshot, echte Prüfungen, verbrauchte Budgets, offene Befunde
und Messlücken. Ein angehaltener oder fehlgeschlagener Run ist nicht abgeschlossen.
Befolge die geltenden Projektregeln für Sprache und Abschluss.

Bei ausdrücklich freigegebenen Grenzerhöhungen die zusammenhängenden Grenzen
im selben Arbeitsauftrag konsistent anpassen. Eine Freigabe für mehr
Abschlussreparaturen umfasst die dafür erforderliche Abschlussreserve
(`1 + 2 * final_repair_max` Aufrufe). `config set review.final_repair_max`
führt diese Reserve automatisch nach oben mit. Das ausdrücklich gesetzte
Gesamtbudget bleibt bindend; reicht es nicht, die konkrete Differenz melden.
Zähler niemals zurücksetzen. Eine technische Schemaobergrenze ist bei einer
explizit beauftragten Erweiterung anzupassen und zu prüfen, kein Anlass für eine
erneute Freigabe derselben Zahl. Nach einem Konfigurationsfehler keine abhängigen
Resume- oder Modellaufrufe starten.

## Optionale Telegram-Kommunikation (nur Attached)

Für Einrichtung, Befehle und Grenzen siehe [Telegram](references/telegram.md).
Bei gesetztem `AGENT_DELIVERY_TELEGRAM_TOKEN` nutze die Dialog-Brücke aus dem
Supervisorprompt für Updates, Tool-Ereignisse und echte Nutzerfragen. Nutze den unabhängig laufenden Empfänger; starte keine zweite Instanz allein wegen des Tokens.
Telegram ersetzt keine Plattformfreigaben.

## Eigenständige Premium-Ausnahmen

Führe eine vollständig begründete Premium-Ausnahme innerhalb der konfigurierten
Ressourcen-, Aufruf-, Zeit-, Schreibbereichs- und Gesamtbudgetgrenzen ohne weitere
Nutzerfrage aus. Übermittle `resource` und `exception` über den bestehenden
Entscheidungsvertrag; dokumentiere Blocker, versuchte Alternativen, begrenztes Ziel,
Schreibbereich, Minutenlimit und Rückkehr zur regulären Ressourcenauswahl.
Die Ausnahme gilt für den vorgesehenen Implementierungsaufruf. Für einen weiteren
Premium-Aufruf ist eine neue gültige Ausnahme im verbleibenden Budget erforderlich.
Erhöhe keine harten Grenzen eigenmächtig. Die konfigurierten Standardgrenzen bleiben
bei einem Premium-Aufruf mit maximal zehn Minuten. Eine Premium-Ausnahme ersetzt
keine gesondert erforderliche Freigabe für privilegierte Aktionen.


### Gebundene Antwortübernahme

Bei erstmaliger Registrierung für explizite Codex-Bindung `dialog open --codex-thread UUID` und bei `ask`
und `wait` dieselbe Sitzungskennung verwenden. Nach Resume dieselbe SESSION-ID wiederverwenden;
ein erneutes `open` widerruft die alte Bindung. Nach einem Werkzeug-Yield oder
Zeitlimit ohne Antwort denselben Warteablauf fortsetzen; weder abschließen noch
einen Worker starten. Ein Queue-Hinweis ist keine Freigabe und startet keinen
Runner. Ein reaktivierter Turn beansprucht die gespeicherte Antwort mit
`dialog claim FRAGE --session SESSION`; der gebundene Wartepfad beansprucht sie
ebenso. Nur mit erhaltenem Claim Laufzustand, Freigaben und Budget prüfen und
die Entscheidung verarbeiten, danach `dialog ack-answer FRAGE --session SESSION
--claim CLAIM`. Bei bereits beanspruchter oder bestätigter Antwort keine zweite
Entscheidung treffen. Ungeklärte Claims nicht automatisch wiederholen; zunächst
`dialog reconcile FRAGE --session SESSION`, Laufzustand und mögliche Aktionen
abgleichen und erst danach mit `--checked` eine erneute Übernahme ermöglichen.
