# Proposal

## Why

Der gewünschte Nutzen ist eine automatische Schleife aus Implementierung und unabhängigem Review mit `review-agent`. Der bestehende Runner übernimmt zusätzlich Ressourcenverwaltung, persistente Ausführung und Kommunikation; diese Verantwortlichkeiten dominieren inzwischen die Implementierung und erhöhen den Pflegeaufwand.

## What Changes

- `delegate-change` koordiniert zwei Rollen über vorhandene Agentenwerkzeuge der aktiven Sitzung.
- Reviewer verwenden ausdrücklich `review-agent`; Abschluss erst ohne handlungsrelevante Befunde und mit erfolgreichen relevanten Prüfungen.
- Feste Reviewbasis, ein schreibender Implementierer, frischer Reviewer pro Runde, unbegrenzte Korrekturrunden und transparente Blocker bleiben erhalten.
- **BREAKING**: Agent-Delivery-CLI, Ressourcenregister, separate Abschlussreviews, Premiumverwaltung, persistente Runner-Wiederaufnahme und Prüfbeleg-Datenbank entfallen. Kein zusätzlicher Simple-Modus.
- Vorhandene private Laufdaten werden weder migriert noch gelöscht. Laufende alte Prozesse müssen vor dem Wechsel beendet sein.
- Template, Root-Einstiege, Image-Integration, Dokumentation und Tests werden konsistent bereinigt; allgemeine Container-Schutzmechanismen bleiben erhalten.

- Implementierer: GPT-6.1 Terra oder Sol, jeweils Low/Medium/High, pro Runde durch den Supervisor gewählt. Supervisor-Empfehlung: GPT-6.1 Sol High. Erstes Review: GPT-6 Astra High; weitere: Astra Low/Medium/High nach Aufwand.
- Jede Implementierungsrunde wird nach gezieltem Staging mit `commit` committed und danach mit `review-agent` unabhängig geprüft. Keine Zeit- oder Rundengrenzen.
- Telegram liefert Statusmeldungen und nimmt beliebige Textnachrichten dauerhaft in eine Warteschlange für denselben Supervisor auf.

## Capabilities

### New Capabilities

Keine.

### Modified Capabilities

- `attached-supervision`: Sitzungsbasierte Implementierungs-/Reviewschleife ersetzt Runnersteuerung; kleine Telegram-Brücke für Status und freie Nachrichten.
- `delivery-configuration`: Aufwandsbezogene Rollenwahl ersetzt persistente Runner-Konfiguration.
- `delegation-verification`: Review mit `review-agent` und tatsächliche Prüfungen ersetzen Receipt- und Abschlussphasen.
- `bounded-premium-execution`: Runner-spezifische Premiumanforderungen entfallen.
- `delegation-resource-retention`: Automatische Laufdatenverwaltung entfällt; Altdaten bleiben unangetastet.

## Impact

Betroffen sind beide `delegate-change`-Skillpfade, `template/.agents/skills/delegate-change/scripts/`, Delivery-Tests, `.agent-delivery/config.json`, Dockerfile, Agent-Tool-Smokes, Compose-Telegramverweise und aktive Dokumentation. Historische OpenSpec-Archive bleiben unverändert. `review-agent` ist lokal installiert, aber bisher nicht Bestandteil des Templates; seine Verfügbarkeit wird vor Delegation geprüft. Eine eigenständige Telegram-Brücke nutzt die Python-Standardbibliothek. Keine neue Paketabhängigkeit und keine Änderung an Copier-, VM- oder Container-Sicherheitsverhalten.
