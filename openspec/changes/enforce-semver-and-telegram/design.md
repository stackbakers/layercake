# Design

## Context
Siehe proposal.md zur Motivation. Der Root-Skill verweist auf die kanonische Template-Fassung. Telegram verwendet SQLite und Projekt-/Bot-Dateisperren. bind erzeugt eine neue Bindungs-ID; alte Nachrichten bleiben getrennt. adopt existiert noch nicht. Der bisherige Sitzungsszenario-Vertrag bleibt für bind erhalten; Übernahme wird separat spezifiziert. Aktuell existiert v1.0.0.

## Goals / Non-Goals
**Goals:** Konsistente Regeln im Quellprojekt und in generierten Projekten; nachvollziehbarer Versionsabschluss; bestehende Telegram-Autorisierung weiterverwenden.
**Non-Goals:** Automatische Pushes, Releases, Deployments, Image-Neubauten, neue Abhängigkeiten oder Migration alter Runnerdaten.

## Decisions
- Versionierung als Agentenworkflow in Root-/Template-AGENTS.md und kanonischem Skill verankern, nicht als Git-Hook: Nur der Agent kennt Change-Umfang, Prüfstatus und Reviewabschluss. Gezieltes Staging eigener Änderungen ist autorisiert; der commit-Skill bleibt auf den bestehenden Index beschränkt.
- Ein annotierter lokaler Tag pro Abschluss, nicht pro Reparaturcommit. Höchsten stabilen SemVer-Tag numerisch auswerten; Prereleases ignorieren. Major setzt Minor/Patch zurück, Minor setzt Patch zurück. Ohne Basis v0.1.0. Bei Wiederaufnahme passenden Tag am Abschlusscommit wiederverwenden; Kollisionen nicht überschreiben.
- Telegram-Helfer um adopt --thread UUID ergänzen. Vor Mutation Token mit getMe prüfen, Bot-Fingerprint und aufgelöstes CODEX_HOME mit der aktiven Bindung vergleichen. Unter beiden vorhandenen Sperren die aktive Bindung erneut lesen und ihren Thread atomar aktualisieren. ID, created, Chat, Benutzer, Cursor und Nachrichtenstatus bleiben unverändert; keine Schemaänderung erforderlich.
- Gleicher Zielthread ist idempotent. Nach Übernahme verhindern bestehende Threadprüfungen alte Supervisoraktionen. Alte notified-Nachrichten werden über Inbox bearbeitet; unklare Claims und Versandzustände bleiben bis zum tatsächlichen Abgleich gesperrt.
- Bekannte Empfänger über ihre kontrollierte Prozesssitzung geordnet stoppen, Sperrfreigabe abwarten und für den neuen Thread starten. Kein blindes PID-Killing. Ist Übergabe nicht möglich, Hinweis und lokale Fortsetzung statt konkurrierendem Empfänger.
- Vor jedem Aufruf Bindung und Empfänger prüfen. Ohne Bindung nur vertrauenswürdige bereits autorisierte Daten nutzen; fehlen diese, lokal weiterarbeiten. Referenz und README beschreiben diesen Einstieg und den Unterschied zwischen bind und adopt.

## Risks / Trade-offs
- Nicht kontrollierbarer Empfänger → lokale Fortsetzung mit Hinweis; kein garantierter automatischer Prozessübergang.
- Alte Queuehinweise können noch eintreffen → alte Threadzugriffe ablehnen; neue Sitzung prüft Inbox.
- Lokale Tags kennen unbekannte Remote-Tags nicht → kein automatischer Push; veröffentlichte Konflikte separat behandeln.
- Regeln benötigen Agentendisziplin → klare Abschlusskriterien und konkrete Prüfszenarien statt eines Hooks ohne Reviewkontext.

## Migration Plan
Regeln, Helfer und Dokumentation gemeinsam ändern. Bestehende SQLite-Daten bleiben kompatibel. Globale Helferinstallation benötigt weiterhin separat beauftragten Image-Neubau; bis dahin Projektwrapper verwenden. Bei Rücknahme der Codeänderung bleiben Daten erhalten; erfolgte Tags nicht löschen oder verschieben.
