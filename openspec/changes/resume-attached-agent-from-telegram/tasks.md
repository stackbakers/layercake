# Tasks

## 1. Sitzungsbindung und dauerhafte Übergabe

- [ ] 1.1 In `delivery/dialog.py` und `delivery/cli.py` optionale Thread-Bindung beim Öffnen, Fragezuordnung und Widerruf beim Schließen/Ersetzen ergänzen; Tests prüfen gültige/ungültige UUIDs, Kontextkonflikte, alte Fragen und unveränderten ungebundenen Betrieb. CLI-Hilfe und `references/telegram.md` dokumentieren die lokale Einrichtung.
- [ ] 1.2 Antwort und Übergabedatensatz am gemeinsamen CLI-/Telegram-Annahmepunkt atomar speichern; Tests in `tests/test_agent_delivery_dialog.py` prüfen Neustart nach Speicherung, konkurrierende Antworten, Duplikate und unautorisierte Eingaben ohne zusätzlichen Auftrag.

## 2. Exklusive Antwortübernahme

- [ ] 2.1 Gemeinsamen Claim-/Ack-Pfad für gebundenes `wait` und reaktivierte Turns ergänzen; Konkurrenztests belegen genau einen Gewinner, Zurückweisung fremder Claims und keine erneute Verarbeitung bestätigter Antworten. Bestehendes Ack freier Nachrichten und ungebundene Warteaufrufe bleiben durch Regressionstests abgesichert.
- [ ] 2.2 Sichtbaren ungeklärten Zustand und expliziten Recovery-Ablauf mit Zustandsabgleich ergänzen; Tests simulieren Abbruch nach Claim sowie nach fachlicher Entscheidung vor Ack und prüfen, dass kein Timeout automatisch erneut ausführt. Anleitung enthält Recovery- und Downgrade-Schritte ohne Löschen der Antworten.

## 3. Queue-Adapter und Empfänger

- [ ] 3.1 Lokalen Codex-Queue-Adapter mit fester UUID, kennungsbasierter Nachricht, Argumentliste und Prozess-Timeout implementieren; Fake-CLI-Tests prüfen exakte Argumente, fehlendes Werkzeug, Timeout, Exitfehler und Exit 0 mit Resume-Warnung. Antworttext darf nicht in Prozessargumenten erscheinen.
- [ ] 3.2 Offene Übergaben im bestehenden exklusiven Empfänger bearbeiten und Versuche vor externem Aufruf persistieren; Tests prüfen höchstens drei automatische Versuche, Mindestabstand, Neustarts, manuellen Retry, keine Queue-Aufrufe unter Mailboxsperre und Widerruf während einer ausstehenden Zustellung.
- [ ] 3.3 Dialogstatus und Empfangsbestätigung um Speicherung, Wiederaufnahmeanforderung, Claim/Ack und letzte Empfängeraktivität erweitern; Tests prüfen verständliche Statusausgabe bei fehlendem Daemon und ausgeschöpften Versuchen. `references/telegram.md` dokumentiert unabhängigen Empfängerstart, Voraussetzungen, Retry und manuelle Übernahme ohne erneute Antwort.

## 4. Supervisorablauf und Gesamtabnahme

- [ ] 4.1 `prompts/supervisor.md` und `SKILL.md` an den gebundenen Claim-/Ack-Ablauf und fortgesetztes Warten nach Werkzeug-Yield anpassen; vorhandene Prompt-/Skillprüfungen ausführen und den Ablauf gegen die Spezifikationsszenarien prüfen. Queue-Hinweise ersetzen keine Freigabe und starten keinen Runner direkt.
- [ ] 4.2 Dialogtests und relevante vorhandene Agent-Delivery-Regressionstests ausführen; Ergebnisse dokumentieren und insbesondere freien Dialog, andere Harnesses, Budgetprüfungen und entfernte Detached-Optionen auf unverändertes Verhalten prüfen.
- [ ] 4.3 Mit echtem lokalen Codex-Daemon und unabhängigem Empfänger eine Telegram-Antwort nach Turnende in derselben Thread-UUID übernehmen; zusätzlich aktiven Waiter, doppelte Zustellung und fehlenden Daemon prüfen. CLI-Version, Schritte und Ergebnisse als reproduzierbaren Abnahmebericht im Change ablegen. Erfolg erfordert Fortsetzung ohne erneute CLI-Nutzerantwort und ohne zweite Supervisorentscheidung; fehlende Infrastruktur ausdrücklich als offene Abnahme melden.
