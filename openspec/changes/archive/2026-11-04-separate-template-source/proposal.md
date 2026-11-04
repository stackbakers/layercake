# Proposal

## Why

Entwicklungszustand und ausgelieferte Infrastruktur sind derzeit im Repository vermischt.

## What Changes

- Auslieferbare Dateien unter template/ abgrenzen; Entwicklungsumgebung, Tests und OpenSpec am Root behalten. **BREAKING**: Root ist künftig Entwicklungsrepository, keine kopierbare Projektvorlage.
- Gemeinsame, projektseitig konfigurierbare Umgebungsregeln für `shell` und `tmux` anbieten: Weitergabe, feste Werte und Behandlung fehlender oder leerer Hostwerte. Die bisherigen Regeln für `TERM`, `VTE_VERSION`, `DISPLAY`, `TZ` und `COLORTERM` bleiben Standard.

## Capabilities

### New Capabilities
- `template-boundary`: Auslieferbare Dateien unter template/ abgrenzen und projektseitige Erweiterungspunkte einschließlich interaktiver Umgebungsregeln bereitstellen.

### Modified Capabilities
Keine. Bestehende Delivery-Anforderungen bleiben unverändert.

## Impact

Makefile, infra, .devcontainer, Skills, README und Tests; keine Änderung der Sandbox- oder Zustimmungssemantik.
