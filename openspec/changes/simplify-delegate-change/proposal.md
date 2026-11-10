# Proposal

## Why

Der gewünschte Nutzen ist eine automatische Schleife aus Implementierung und unabhängigem Review mit `review-agent`. Der bestehende Runner übernimmt zusätzlich Ressourcenverwaltung, persistente Ausführung und Kommunikation; diese Verantwortlichkeiten dominieren inzwischen die Implementierung und erhöhen den Pflegeaufwand.

## What Changes

- `delegate-change` koordiniert zwei Rollen über vorhandene Agentenwerkzeuge der aktiven Sitzung.
- Reviewer verwenden ausdrücklich `review-agent`; Abschluss erst ohne handlungsrelevante Befunde und mit erfolgreichen relevanten Prüfungen.
- Feste Reviewbasis, ein schreibender Implementierer, frischer Reviewer pro Runde, begrenzte Wiederholungen und transparente Blocker bleiben erhalten.
- **BREAKING**: Agent-Delivery-CLI, Ressourcenregister, separate Abschlussreviews, Premiumverwaltung, Telegram-Brücke, persistente Wiederaufnahme und Prüfbeleg-Datenbank entfallen. Kein zusätzlicher Simple-Modus.
- Vorhandene private Laufdaten werden weder migriert noch gelöscht. Laufende alte Prozesse müssen vor dem Wechsel beendet sein.
- Template, Root-Einstiege, Image-Integration, Dokumentation und Tests werden konsistent bereinigt; allgemeine Container-Schutzmechanismen bleiben erhalten.

## Capabilities

### New Capabilities

Keine.

### Modified Capabilities

- `attached-supervision`: Sitzungsbasierte Implementierungs-/Reviewschleife ersetzt Runner- und Telegramsteuerung.
- `delivery-configuration`: Kleine Aufrufparameter ersetzen persistente Runner-Konfiguration.
- `delegation-verification`: Review mit `review-agent` und tatsächliche Prüfungen ersetzen Receipt- und Abschlussphasen.
- `bounded-premium-execution`: Runner-spezifische Premiumanforderungen entfallen.
- `delegation-resource-retention`: Automatische Laufdatenverwaltung entfällt; Altdaten bleiben unangetastet.

## Impact

Betroffen sind beide `delegate-change`-Skillpfade, `template/.agents/skills/delegate-change/scripts/`, Delivery-Tests, `.agent-delivery/config.json`, Dockerfile, Agent-Tool-Smokes, Compose-Telegramverweise und aktive Dokumentation. Historische OpenSpec-Archive bleiben unverändert. `review-agent` ist lokal installiert, aber bisher nicht Bestandteil des Templates; seine Verfügbarkeit wird vor Delegation geprüft. Keine neue Laufzeitabhängigkeit und keine Änderung an Copier-, VM- oder Container-Sicherheitsverhalten.
