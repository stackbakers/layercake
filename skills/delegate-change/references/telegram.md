# Telegram-Brücke

`delegate-telegram` transportiert Status und freie Texte zur bereits laufenden
Supervisorunterhaltung. Python-Standardbibliothek, keine Runner-Datenbank,
keine Provideraufrufe. Im Quellprojekt vor einem Image-Neubau verwenden:
`python3 .agents/skills/delegate-change/scripts/delegate-telegram.py`.
In generierten Projekten liegt derselbe Helfer unter diesem relativen Pfad.
Die globale Installation entspricht dem letzten Imagebau.

## Bei jedem Aufruf

Vor Implementierungsbeginn Tokenverfügbarkeit, aktive Projektbindung, Codex-Profil
und laufende Empfänger lesend prüfen. Für die eigene Sitzung `status --thread UUID`
verwenden; ist der Thread unbekannt, kann die bestehende Bindung privat lokal
geprüft werden. IDs und Nachrichten nicht in öffentliche Ausgaben kopieren.
Bereits gebundene Sitzung und funktionierenden Empfänger weiterverwenden; keinen
zweiten Empfänger starten. Vor/nach jedem Schritt und während Wartephasen Inbox
prüfen, auch wenn frühere Nachrichten bereits `notified` sind.

Bei einem Sitzungswechsel die bestehende Autorisierung ohne erneute Chatfreigabe
übernehmen. Einen bekannten kontrollierbaren Empfänger über dessen Prozesssitzung
geordnet beenden und Sperrfreigabe abwarten; kein blindes PID-Killing. Danach:

```sh
delegate-telegram --project /absoluter/projektroot adopt --thread NEUE-SUPERVISOR-UUID
delegate-telegram --project /absoluter/projektroot inbox --thread NEUE-SUPERVISOR-UUID
delegate-telegram --project /absoluter/projektroot serve --thread NEUE-SUPERVISOR-UUID
```

`adopt` prüft Token über `getMe`, Bot-Fingerprint, Projekt und aufgelöstes
`CODEX_HOME` und benötigt beide freien Empfängersperren. Unter einer Transaktion
wird nur der Thread der aktiven Bindung geändert. Bindungs-ID, Erstellzeitpunkt,
Chat, Benutzer, Cursor, Inbox/Outbox und Claims bleiben erhalten. Derselbe Thread
ist idempotent; alte Supervisoraufrufe werden danach abgewiesen. Offene Claims
und unklare Queue-/Versandzustände zuerst mit tatsächlichen Aktionen abgleichen,
nicht blind erneut ausführen. `notified`-Nachrichten über die Inbox bearbeiten.

`bind` richtet ausdrücklich eine neue Autorisierung mit neuer Bindungs-ID ein;
alte Einträge bleiben getrennt. Es ersetzt keine Übernahme. Ohne bestehende
Bindung nur bereits autorisierte Daten aus vertrauenswürdiger Quelle verwenden.
Fehlen Token, solche Daten, Transport oder ein kontrollierbarer Prozessübergang,
Einschränkung ausdrücklich melden und lokal fortsetzen. Keinen fremden Absender
automatisch autorisieren und keinen konkurrierenden Empfänger starten. `status`
belegt nur lokalen Zustand; Zustellung erst nach Transportbestätigung behaupten.

## Lokal einrichten

Bot bei Telegram anlegen und ausschließlich lokal
`AGENT_DELIVERY_TELEGRAM_TOKEN` setzen. Compose lädt optional
`secrets.env` im Projektroot (ignoriert, Modus 0600, ausschließlich zur Laufzeit
für den Entwicklungsservice). Der allgemeine Compose-Einstieg lädt diese Datei
als raw env-file; nicht per Shell source auswerten. Beispiel ohne echte Werte:
`AGENT_DELIVERY_TELEGRAM_TOKEN=…`. Keine Tokens in Git, Ausgaben oder Chat kopieren.
Nach Änderung der Compose-Umgebung ist eine gesondert beauftragte Neuerstellung
des Containers erforderlich. Der Helfer liest keine alten Runner-Dateien.

Explizit den autorisierten privaten Chat, Benutzer und bestehenden Codex-Thread
binden. IDs aus einer vertrauenswürdigen lokalen Quelle entnehmen; nie den ersten
beliebigen Absender automatisch autorisieren. Thread ist die UUID der aufrufenden
Supervisorunterhaltung, beispielsweise deren `CODEX_THREAD_ID`.

```sh
delegate-telegram --project /absoluter/projektroot bind \
  --thread SUPERVISOR-UUID --chat PRIVATER-CHAT-ID --user BENUTZER-ID
delegate-telegram --project /absoluter/projektroot serve --thread SUPERVISOR-UUID
```

`bind` prüft den Bot mit `getMe`, bevor die bestehende Bindung geändert wird.
Das Projekt, der Thread, Bot, Chat, Benutzer und das aktuelle `CODEX_HOME` sind
lokal gebunden. Verwende dieselbe OS-Benutzerumgebung für Einrichtung und Betrieb;
ein abweichendes Codex-Profil muss vor der Bindung im passenden `CODEX_HOME`
konfiguriert sein. Fehlendes Token oder fehlgeschlagene Prüfung erlauben keine
Zustellungsbehauptung. Alte Runner/Empfänger zuvor lesend prüfen und nur autorisiert
beenden. Nicht beide Empfänger für denselben Bot betreiben.

Der Empfänger bleibt unabhängig von Agentenwerkzeugen aktiv. Eine Dateisperre
verhindert mehrere Empfänger je Bot und Projekt desselben OS-Benutzers. Vor einer
neuen Bindung den bisherigen Empfänger autorisiert beenden. Alte Inbox-/Outbox-
Einträge bleiben erhalten und werden einer neuen Bindung nicht angeboten.
Noch nicht empfangene Telegram-Nachrichten mit Zeitstempel vor der Bindung werden
übersprungen. Telegram liefert Sekundenzeitstempel; Nachrichten aus derselben
Sekunde sind zeitlich nicht genauer zuzuordnen. Nicht während der Bindungssekunde
Aufträge senden; mit der bestätigten Bindung und der nächsten Sekunde beginnen.

## Nachrichten bearbeiten

Vor und nach jedem Arbeitsschritt sowie während Wartephasen:

```sh
delegate-telegram --project /absoluter/projektroot inbox --thread SUPERVISOR-UUID
delegate-telegram --project /absoluter/projektroot claim NACHRICHT-ID --thread SUPERVISOR-UUID
# Inhalt verarbeiten; Claim-ID aus der privaten lokalen Ausgabe übernehmen.
delegate-telegram --project /absoluter/projektroot ack NACHRICHT-ID \
  --thread SUPERVISOR-UUID --claim CLAIM-ID
```

Jeder freie Text wird unverändert gespeichert, inklusive Pause-/Stop-Wünschen.
Nur der gebundene private Chat UND Benutzer werden akzeptiert. Text wird nie als
Shellbefehl ausgeführt. `claim` liefert Text und eindeutige Übernahmekennung;
konkurrierende Übernahmen scheitern. Nach tatsächlicher Bearbeitung `ack` ausführen;
dann wird eine Bestätigung in die Outbox gestellt. Queue-Annahme ist keine
Erledigung oder Nutzerfreigabe. Pause/Stop greifen an der nächsten sicheren
Werkzeuggrenze; laufende Werkzeuge werden nicht garantiert sofort unterbrochen.
Plattformfreigaben können durch Telegram nicht umgangen werden.

Status an den Nutzer dauerhaft vormerken:

```sh
delegate-telegram --project /absoluter/projektroot send --thread SUPERVISOR-UUID \
  --text 'Implementierung committed; unabhängiges Review läuft.'
delegate-telegram --project /absoluter/projektroot status --thread SUPERVISOR-UUID
```

`send` meldet `pending`, niemals vorzeitig „gesendet“. `serve` pollt, queuet Hinweise
und versendet Outbox-Einträge. `serve --once` führt einen einzelnen Transportversuch
aus. `sent` bedeutet Telegram-API-Annahme, keinen menschlichen Lesenachweis.

## Fehler und Wiederanlauf

Privater Zustand: `PROJECT/.local/delegate-telegram/transport.sqlite3`, Verzeichnis
0700, Datei 0600. SQLite-Transaktionen sichern Inbox, Offset und Outbox atomar.
Keine alten Runnerdaten übernehmen; Zustand weder manuell löschen noch umkopieren,
um Sitzungsgrenzen zu umgehen. Update-IDs deduplizieren Telegram-Wiederholungen.
Nach sechs Tagen ohne empfangenes Update wird der Cursor neu ermittelt, auch bei
laufenden leeren Polls; alte Einträge bleiben dedupliziert. Die bestehende
SQLite-Spalte `polled` speichert dafür den letzten Updateempfang statt des
letzten Polls; vorhandene Datenbanken bleiben ohne Schemaänderung verwendbar.
Die Sperren liegen privat unter `~/.cache/delegate-telegram/`.

Der lokal geprüfte Aufruf ist `codex queue --thread UUID --message HINWEIS --resume
-C PROJEKT`. Der Hinweis enthält nur Nachrichten-ID und lokale Bindungsdaten,
keinen Freitext. Es wird dieselbe Unterhaltung mit deren Modell angesprochen,
keine neue Supervisorinstanz. Queue/Daemon müssen in dieser Codex-Installation
verfügbar sein. `codex queue --help` prüft nur die Syntax, nicht die Zustellung.
Ein CLI-Erfolg kann mit einer Warnung über gescheitertes Resume einhergehen;
das bleibt als unbestätigte Reaktivierung sichtbar. Der aktive Supervisor kann
jederzeit die Inbox selbst prüfen.

Bei Queuefehlern bleibt die Nachricht `pending`; spätere Polls versuchen erneut.
`notified` heißt nur Queue-Annahme. Ein nach Prozessabbruch verbliebenes
`notifying`, `claimed` oder `sending` ist unklar und wird nicht blind wiederholt.
Gleiche Sitzung öffnen, tatsächliche Queue-/Agentenaktionen bzw. Telegramversand
abgleichen. Erst nach diesem Abgleich explizit wieder freigeben:

```sh
delegate-telegram --project /absoluter/projektroot retry NACHRICHT-ID \
  --thread SUPERVISOR-UUID --kind inbox --checked
# Entsprechend für einen unklaren Statusversand: --kind outbox
```

Ein gespeicherter Claim kann nach abgeschlossenem Abgleich weiterhin mit `ack`
bestätigt werden. Bei Netzwerkabbruch nach Versand sind doppelte Telegram-
Statusmeldungen möglich. Kurze HTTP-Timeouts und Pollingintervalle begrenzen nur
Transportversuche; es gibt keine Auftrags-, Warte- oder Rundendeadline.

Ohne echte Bot-/Chatprüfung nur die lokalen Tests als solche berichten. Eine
Liveprüfung benötigt autorisierten Telegramzugriff und echte Nachricht/Antwort;
fehlende externe Voraussetzungen transparent als Grenze nennen.

Frühere `.agent-delivery/telegram.env` nur ausdrücklich über den dokumentierten
Secret-Migrationsweg übernehmen. Quelldatei und vorhandene Bindung erhalten;
doppelte Schlüssel ohne Wertausgabe klären. Ein Paketupdate liest/migriert
keinen privaten Zustand und startet keinen zusätzlichen Empfänger.
