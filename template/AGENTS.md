# Projektregeln

Diese Regeln gelten im Projekt und seinen Unterverzeichnissen. Spezifischere
AGENTS.md-Dateien ergänzen sie.

- Lies relevante Implementierungen und erhalte vorhandene fremde Änderungen.
- Setze nur den beauftragten Umfang um und prüfe Verhalten mit passenden Tests.
- Bewahre Geheimnisse außerhalb von Code, Logs und versionierten Dateien.
- Führe keine Commits, Pushes, Deployments oder destruktiven Aktionen ohne Auftrag aus.
- Vor sudo, su und privilegierten Docker-Aktionen: konkrete Befehle, Zweck und
  Auswirkungen nennen und ausdrückliche Freigabe abwarten. Das gilt auch für
  Geräte, zusätzliche Capabilities, Host-Namensräume und geschützte Host-Pfade.
- Keine Sicherheitskontrollen umgehen. Docker-Hostprüfungen benötigen eine
  passende Freigabe; lokale Prüfungen ersetzen keinen Laufzeitnachweis.
- Berichte Ergebnis, tatsächlich ausgeführte Prüfungen und verbleibende Blocker.

Projektbezogene Arbeitsabläufe, Modelle und Zustimmungen werden im Projekt
festgelegt. Diese Vorlage übernimmt keine Entwicklungsbudgets oder Freigaben.
