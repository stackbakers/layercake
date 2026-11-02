# Telegram für Attached-Sitzungen

Erstelle einen eigenen Bot bei BotFather und hinterlege dessen Token lokal als
`AGENT_DELIVERY_TELEGRAM_TOKEN` in der Umgebung des Supervisors/Empfängers.
Den Token weder als CLI-Argument noch in Chat, Projektkonfiguration oder Logs schreiben.
Ein dedizierter Bot je Repository ist erforderlich: Telegram hat einen gemeinsamen
Update-Cursor pro Bot. Bestehende Webhooks müssen für Long Polling entfernt sein.

1. `agent-delivery dialog pair` erzeugt einen zehn Minuten gültigen Verbindungscode.
2. `agent-delivery dialog serve` in einem separaten Terminal/aktiven Werkzeugprozess starten.
3. Den angezeigten `/start CODE` im privaten Bot-Chat senden.

Nur der gekoppelte private Chat und Benutzer darf antworten und Einstellungen ändern.
Lokale Dialogdaten liegen privat unter dem Git-common-dir in `agent-delivery/dialog`;
Tokens werden dort nicht gespeichert. Ohne Token funktioniert die CLI weiterhin;
`serve` baut dann keine Netzwerkverbindung auf. Der Empfänger muss für Zustellung
laufen. Er startet keine eigene Supervisorinstanz und weckt keine beendete Sitzung.

## Fragen

```sh
agent-delivery dialog ask --run-id RUN --text 'Wie weiter?' --option 'Reparieren' --option 'Abbrechen'
agent-delivery dialog answer FRAGE-ID '1 Zusätzliche Weisung'
agent-delivery dialog pending
agent-delivery dialog wait FRAGE-ID
```

`ask` zeigt die Frage und wartet unbegrenzt; interaktiv genügt `1` oder `1 Weisung`.
In Telegram sende `/answer FRAGE-ID 1 Weisung`. Die letzte Option ist automatisch
„Andere Weisung“ und benötigt Freitext. Eine komplette Nachricht wird sofort als
Antwort gewertet. Textantworten erlauben jede Option zusammen mit einer Weisung,
ohne einen vorzeitigen Button-Klick als Entscheidung zu behandeln.
Die erste gültige Antwort gewinnt unter Dateisperre. Späte Antworten bleiben ohne
Wirkung; Telegram erhält eine Erledigt-Meldung. Alte Nachrichten bleiben sichtbar.
Neustarts behalten offene Fragen und Antworten. Ein abgebrochener wait-Prozess
kann mit `wait` fortgesetzt werden; währenddessen wird kein Runnerbudget verbraucht.
Die aktive Attached-Sitzung muss den Prozess verfolgen und danach fortfahren.
Antworten im aufrufenden CLI/Chat übermittelt der Supervisor mit `dialog answer`
an dieselbe Ablage. Eine zusätzliche native, blockierende Plattformabfrage wird
nicht geöffnet, da diese durch Telegram nicht geschlossen werden kann.

## Ereignisse und Tool-Berichte

`dialog event 'Start/Phasenwechsel/Blockade/Abschluss …'` stellt eine feste Meldung
in die Zustellwarteschlange. `dialog event --tool 'Werkzeug: Zweck und Ergebnis'`
erfasst explizit bereinigte Zusammenfassungen. Fremde Werkzeuge der Attached-Sitzung
können nicht automatisch abgefangen werden; der Supervisor muss diese Ereignisse
melden. Tool-Berichte enthalten die gesammelten Beschreibungen, ohne zusätzliche
Modellaufrufe. Detailgrade begrenzen die Länge pro Ereignis.

Telegram-Befehle:

- `/tools off`: Tool-Berichte abschalten (Standard).
- `/tools 5`, `/tools 10`, `/tools 15`: Intervall in Minuten; 1–1440 möglich.
- `/verbosity kurz`, `/verbosity normal`, `/verbosity ausführlich`: Detailgrad.
- `/status`: Einstellungen und offene Fragen.

Intervalländerungen beginnen ein neues Zeitfenster und verwerfen den bisherigen
Tool-Puffer. Leere Zeitfenster erzeugen keine Meldung. Feste Ereignisse bleiben
unabhängig von diesen Einstellungen aktiv. Während Netzfehlern wird wiederholt;
die CLI bleibt nutzbar. Zustellung ist mindestens einmal: Ein Absturz nach dem
Senden und vor der lokalen Bestätigung kann eine Nachricht duplizieren. Antworten
werden trotzdem nur einmal angenommen. Lange Meldungen werden aufgeteilt.

## Übernahme älterer Mailboxen

Ältere Mailboxen speichern keine einzelnen empfangenen Updates. Bei einer
kleineren Telegram-ID lässt sich deshalb während der Umstellung nicht sicher
feststellen, ob eine Nachricht schon verarbeitet wurde oder aus einer neuen
ID-Sequenz stammt. Solche Nachrichten werden in den ersten 24 Stunden nach der
Migration dauerhaft zur Klärung gespeichert und mit ihrem Inhalt gemeldet.
Mit `/confirm ÜBERNAHME-ID` kannst du die gespeicherte Nachricht einmalig ausführen;
`/status` zeigt die offenen Übernahmen. Nur der gekoppelte Benutzer darf bestätigen.
Die Nachrichten bleiben über Neustarts und das Ende dieses Zeitfensters erhalten.
Bereits beantwortete Fragen bleiben auch bei Bestätigung hinfällig. Normale neue
Mailboxen benötigen diese einmalige Übernahme nicht.

## Freier Dialog in derselben aktiven Sitzung

Registriere die aktive Attached-Sitzung einmal mit `dialog open` und bewahre die
zurückgegebene SESSION-ID im Sitzungskontext auf. Verwende dieselbe ID bei allen
Dialogaufrufen dieser Sitzung. Nur eine Sitzung pro Repository darf aktiv sein;
`open` ersetzt die vorherige Registrierung, übernimmt aber keine alten Nachrichten.
Bei Beendigung verwende `dialog close --session SESSION`.

Frage vor/nach Arbeitsschritten mit `dialog receive --session SESSION` ab;
`null` bedeutet keine neue Nachricht. Der Empfang markiert die Nachricht dauerhaft
als in Bearbeitung. Weitere Empfangs- und Frageaufrufe überspringen sie, damit du
während der Bearbeitung Rückfragen stellen und neue Antworten empfangen kannst.
Freitext ist eine Nutzerweisung; prüfe Berechtigungen weiterhin. Sende Antworten
mit `dialog event TEXT` und bestätige erledigte Nachrichten erst danach mit
`dialog ack --session SESSION NACHRICHT-ID`.

Verwende bei `dialog ask` und `dialog wait FRAGE-ID` ebenfalls `--session SESSION`.
Sie können statt einer nummerierten Antwort ein Objekt mit `message` und
`question_id` liefern. Bearbeite diese Rückfrage, bestätige ihre Nachrichten-ID
und warte auf die weiterhin offene Frage. Ordne Freitext nur bei eindeutiger
Nutzerentscheidung mittels `dialog answer` einer Option zu.

Nach BLOCKED oder einem Gesprächsbeitrag halte dieselbe Sitzung mit
`dialog receive --session SESSION --wait` als laufendem Werkzeugprozess erreichbar
(bei offener Frage stattdessen `dialog wait FRAGE-ID --session SESSION`). Verfolge
den Prozess in kurzen Abständen; ein Werkzeug-Zeitlimit beendet nicht den Dialog.
Untersuche bei Nachrichten den aktuellen Lauf, antworte und höre weiter zu.
BLOCKED wird durch Empfang allein nicht aufgehoben. Beende auf Nutzerwunsch.
Während des Wartens keine Runner- oder Modellaufrufe starten. Telegram kann keine
beendete CLI-Sitzung wecken und keinen laufenden Werkzeugaufruf unterbrechen.

Nach einem Prozessverlust zeigt `dialog messages` alle unbestätigten Nachrichten
mit Sitzungszuordnung und Bearbeitungsstatus. Prüfe bereits ausgeführte Aktionen,
bevor du mit `dialog recover --session SESSION` die in dieser Sitzung beanspruchten
Nachrichten erneut freigibst. Verwende recover niemals während laufender Bearbeitung.
Nachrichten alter Sitzungen, ältere Nachrichten ohne Sitzungszuordnung und während
fehlender Registrierung empfangene Nachrichten werden nicht automatisch zugestellt.
Übernimm sie erst nach ausdrücklicher Nutzerentscheidung mit
`dialog adopt --session SESSION NACHRICHT-ID`. Eine neue Sitzung darf alte
Weisungen nicht als Auftrag für ihre aktuelle Aufgabe behandeln.

Die Sitzungszuordnung berücksichtigt den Telegram-Sendezeitpunkt. Nachrichten von
vor dem Sitzungsstart, aus derselben Sekunde wie der Start oder ohne verlässlichen
Zeitstempel benötigen ausdrückliche Übernahme mit `dialog adopt`. Das gilt auch
für verspätet zugestellte Nachrichten nach einem Empfängerausfall und für alte
Registrierungen ohne gespeicherten Startzeitpunkt. Sie bleiben mit `dialog messages`
sichtbar. Bei einer neuen Nachricht in der Startsekunde kann der Nutzer alternativ
nach Ablauf dieser Sekunde erneut senden.
