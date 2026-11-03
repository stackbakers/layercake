# Proposal

## Why

Entwicklungszustand und ausgelieferte Infrastruktur sind derzeit im Repository vermischt.

## What Changes

- Auslieferbare Dateien unter template/ abgrenzen; Entwicklungsumgebung, Tests und OpenSpec am Root behalten. **BREAKING**: Root ist künftig Entwicklungsrepository, keine kopierbare Projektvorlage.

## Capabilities

### New Capabilities
- `template-boundary`: Auslieferbare Dateien unter template/ abgrenzen

### Modified Capabilities
Keine. Bestehende Delivery-Anforderungen bleiben unverändert.

## Impact

Makefile, infra, .devcontainer, Skills, README und Tests; keine Änderung der Sandbox- oder Zustimmungssemantik.
