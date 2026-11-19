# Proposal

## Why

Teams brauchen einen gemeinsam prüfbaren Workspace, Entwickler eigene Werkzeuge und Dotfiles. Heute lassen sich Dockerfile und Compose pro Projekt anpassen. Wer dieselbe Anpassung über mehrere Projekte pflegt, muss deren Herkunft, Reihenfolge und Updates selbst koordinieren.

## What Changes

- Profile mit einem Elternprofil und beliebig vielen geordneten, unabhängig versionierten Layern einführen. Jedes Profil kann Ausgangspunkt für weitere Profile und Projekte sein.
- Einen privaten Abschluss des Stacks pro Checkout ermöglichen. Entwickler können dessen Konfiguration und Lockdatei in ihrem eigenen Git-Repository pflegen.
- **BREAKING** Der Multiplexer wird wählbar. Gemeinsame und private Updates erhalten eigene Ziele für die Versionsauflösung. Eine Migration früherer Projektformate gehört nicht zur Lieferung.
- Die vollständige Nutzung an zwei Entwickler-Checkouts und einem unabhängigen CI-Checkout automatisch abnehmen.

## Capabilities

### New Capabilities

- `workspace-profiles` definiert Ableitung, Beiträge, Einstieg und die automatische Abnahme.
- `workspace-profile-updates` definiert Herkunft, private Auswahl und getrennte Aktualisierung.

### Modified Capabilities

Keine bereits archivierte Fähigkeit betroffen.

## Impact

Betroffen sind das eigenständige Template, Copier-Generierung, Updatewerkzeug und Skill, Make-, Compose- und Editor-Einstiege sowie Tests und Dokumentation. Das Produkt liefert die Schnittstellen und öffentliche Testbeispiele. Persönliche Profile, Unternehmensfreigaben und Umbauten anderer Repositories gehören ihren jeweiligen Betreibern.
