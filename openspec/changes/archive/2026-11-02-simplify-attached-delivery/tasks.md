# Tasks

## 1. Attached-only-Ausführung

- [x] 1.1 Detached-Moduswahl und Supervisor-Providerbindung aus Defaults, Schemas, Ressourcenbeispielen und Verträgen entfernen; Schema-Tests müssen ausschließlich die verbleibenden Rollen akzeptieren und entfernte Eingaben zurückweisen.
- [x] 1.2 Detached-Verzweigungen und Hintergrundstart aus Runner/CLI entfernen, background.py und ausschließlich Detached-bezogene Smoke-Pfade bereinigen; CLI-Tests müssen entfernte Optionen vor Prozessstart ablehnen und Attached-Übergabe/Resume erfolgreich prüfen.
- [x] 1.3 Supervisor-Aufrufreserven aus Budgetberechnung und Profilen entfernen, das vorhandene autonome Profil für Attached erhalten; Grenzwerttests müssen gültige Abschlussreserven und unveränderte harte Gesamtlimits nachweisen.
- [x] 1.4 Tests aus test_agent_delivery_autonomous.py nach Verhalten aufteilen: ausschließlich Detached-spezifische Tests entfernen, gemeinsame Recovery-/Review-Prüfungen für Attached erhalten; die betroffenen Testmodule müssen bestehen.
- [x] 1.5 Skill, Supervisorprompt, Hilfe und README auf Attached-only aktualisieren; Referenzsuche und CLI-Hilfetests müssen keine angebotenen Detached-Befehle mehr finden und Telegram `dialog serve` weiterhin dokumentieren.

## 2. Versionierbare Konfiguration

- [x] 2.1 Projekt- und lokale Konfigurationsschemas mit erlaubten lokalen Feldern einführen; Tests müssen lokale Budget-/Rollenoverrides sowie geteilte Zustimmungsfelder ablehnen und zulässige Verfügbarkeitsbefunde und lokale Brokerpfade akzeptieren; Broker-Hashes und Prüfdefinitionen bleiben Projektpolicy.
- [x] 2.2 Repository-Konfigurationspfade von Laufzeitdaten trennen und Quellenauflösung/Herkunftsausgabe anpassen; Tests müssen Defaults plus Projektpolicy und begrenzte lokale Daten korrekt zusammenführen, ohne alte Vollsnapshots zu laden.
- [x] 2.3 Einrichtung, Import, Setzen, Profile, Reset und Live-Probes auf die vorgesehenen Schreibziele umstellen; CLI-Tests müssen Projektänderungen als Git-Diff und Verfügbarkeitsänderungen ausschließlich lokal nachweisen.
- [x] 2.4 Ignore-Regel und lokale Zustimmungsbindung implementieren; Tests mit neuem Klon müssen lokale Dateien ausschließen und direkte Ausführung/Broker ohne passende lokale Zustimmung verhindern, einschließlich geänderter Brokerprüfungen.
- [x] 2.5 Snapshot-, Worktree- und Importbehandlung für die neue lokale Datei absichern; Tests müssen zeigen, dass lokale Zustimmungen nicht in Implementierungsartefakte gelangen und aktive Runs nur durch explizite Konfigurationsübernahme ihre Policy wechseln.
- [x] 2.6 Neue Dateistruktur, Präzedenz, lokale Felder und Konfigurationsbefehle dokumentieren; Beispiele müssen gegen die neuen Schemas validieren und dokumentierte Befehle in einem temporären Repository funktionieren.

## 3. Übernahme bestehender Attached-Konfiguration

- [x] 3.1 `config migrate` mit vollständiger Vorabvalidierung und Trennung von Policy/Zustimmungen implementieren; Migrationstests müssen wirksame Attached-Einstellungen erhalten und die redundanten Supervisorfelder entfernen.
- [x] 3.2 Konflikte, Wiederholung und unterbrochene Schreibvorgänge behandeln; Tests müssen unveränderte Konfliktziele, erhaltene Originaldatei, wiederholbaren Abschluss und fehlende Ausführungsfreigabe bei unvollständiger Migration nachweisen.
- [x] 3.3 Fehlermeldung für ausschließlich alte Konfiguration sowie Migrations- und Rollback-Anleitung ergänzen; Tests müssen lesende Befehle ohne Dateiveränderung und die dokumentierte Migration in temporären Repositories prüfen.

## 4. Eigenständige begrenzte Premium-Ausnahmen

- [x] 4.1 Supervisorprompt, Skill und Hilfetexte ausdrücklich auf Ausnahmeausführung ohne zusätzliche Nutzerfrage innerhalb vorhandener Grenzen ausrichten; inhaltlicher Review muss klare Abgrenzung zu Budgeterhöhungen und privilegierten Aktionen bestätigen.
- [x] 4.2 Bestehenden Premium-Ausnahmeablauf mit den geänderten Verträgen prüfen und bei Bedarf anpassen; Tests müssen Ausführung ohne Bestätigungsabfrage, Auditbegründung, einmalige Anwendung und Rückkehr zur regulären Auswahl nachweisen.
- [x] 4.3 Negative Tests für verbotene Ressourcen, fehlende Begründung, Policy `never`, ausgeschöpfte Aufruf-/Zeitbudgets und erweiterten Schreibbereich erhalten oder ergänzen; alle Fälle müssen vor unzulässiger Ausführung scheitern und Defaults bei einem Aufruf/zehn Minuten bleiben.

## 5. Integration

- [x] 5.1 Gesamte Agent-Delivery-Suite mit `python3 -m unittest discover -s tests -p 'test_agent_delivery*.py'` ausführen; Ergebnisse und gegebenenfalls umgebungsbedingte Auslassungen dokumentieren, einschließlich unveränderter Telegram-Fragenverwaltung.
- [x] 5.2 Einen vollständigen Attached-Ablauf in einem temporären Git-Repository mit geteilter Konfiguration, lokaler Zustimmung, begründeter Premium-Ausnahme, Review und Resume prüfen; es darf kein Detached-Supervisor gestartet und kein Premium-Zusatzprompt erzeugt werden.
- [x] 5.3 Finalen Diff und Spec-Abdeckung prüfen; `git diff --check` und `openspec validate simplify-attached-delivery --strict` müssen erfolgreich sein, jede Spec-Anforderung muss durch Test oder dokumentierten Review abgedeckt sein.
