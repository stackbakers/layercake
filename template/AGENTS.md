# Projektregeln

Diese Regeln gelten im Projekt und seinen Unterverzeichnissen. Spezifischere
AGENTS.md-Dateien ergänzen sie.

- Lies relevante Implementierungen und erhalte vorhandene fremde Änderungen.
- Setze nur den beauftragten Umfang um und prüfe Verhalten mit passenden Tests.
- Bewahre Geheimnisse außerhalb von Code, Logs und versionierten Dateien.
- Für Implementierungen gilt der lokale Versionsabschluss unten. Push, Veröffentlichung,
  Deployment und destruktive Aktionen benötigen einen gesonderten Auftrag.
- Vor sudo, su und privilegierten Docker-Aktionen: konkrete Befehle, Zweck und
  Auswirkungen nennen und ausdrückliche Freigabe abwarten. Das gilt auch für
  Geräte, zusätzliche Capabilities, Host-Namensräume und geschützte Host-Pfade.
- Keine Sicherheitskontrollen umgehen. Docker-Hostprüfungen benötigen eine
  passende Freigabe; lokale Prüfungen ersetzen keinen Laufzeitnachweis.
- Berichte Ergebnis, tatsächlich ausgeführte Prüfungen und verbleibende Blocker.

Projektbezogene Arbeitsabläufe, Modelle und Zustimmungen werden im Projekt
festgelegt. Diese Vorlage übernimmt keine Entwicklungsbudgets oder Freigaben.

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
