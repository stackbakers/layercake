# Tasks

## 1. Versionsabschluss
- [x] 1.1 Root- und Template-Projektregeln sowie kanonischen Delegationsskill um gezieltes Committen und annotierte SemVer-Tags ergänzen; Konsistenz mit commit-Skill und Schutz fremder Änderungen prüfen.
- [x] 1.2 Versionsauswahl, Wiederaufnahme, Kollisionen und Planungsausnahme dokumentieren; anhand der Spec-Szenarien einschließlich Major-/Minor-Reset und erstem Tag prüfen.

## 2. Telegram-Übernahme
- [x] 2.1 adopt --thread mit Identitätsprüfung, vorhandenen Sperren und atomarer Threadänderung implementieren; Tests für Erhalt von Nachrichten, Claims, Cursor und Ablehnung alter Threads ergänzen.
- [x] 2.2 Idempotenz, belegte Sperren, falschen Bot und abweichendes Profil testen; bei Fehlern unveränderte Bindung nachweisen.
- [x] 2.3 Skill-Einstieg, Telegram-Referenz und README auf Prüfung bei jedem Aufruf, kontrollierte Übernahme und lokale Fortsetzung bei Ausfällen aktualisieren; dokumentierte CLI-Syntax und bind/adopt-Unterscheidung prüfen.

## 3. Integration und Abschluss
- [x] 3.1 Gesamte Telegram-Testsuite und Skill-Validierung ausführen; finalen Diff und OpenSpec-Change streng validieren. Live-Zustellung nur bei echtem Nachweis berichten.
- [ ] 3.2 Eigene Implementierungsänderungen gezielt committen und nach erforderlichen Prüfungen sowie gegebenenfalls Delegationsreview lokal taggen; Tagziel, annotierten Tagtyp und Commit-ID verifizieren und berichten.
