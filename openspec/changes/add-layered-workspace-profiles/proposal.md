# Proposal

## Why

Teams brauchen einen gemeinsam prüfbaren Workspace, Entwickler eigene Werkzeuge und Dotfiles. Heute lassen sich Dockerfile und Compose pro Projekt anpassen. Wer dieselbe Anpassung über mehrere Projekte pflegt, muss deren Herkunft, Reihenfolge und Updates selbst koordinieren.

## What Changes

- Profile mit einem Elternprofil und beliebig vielen geordneten, unabhängig versionierten Layern einführen. Jedes Profil kann Ausgangspunkt für weitere Profile und Projekte sein.
- Pro Checkout das aktive Profil auswählen. Auch persönliche Profile können beliebig viele Kinder und weitere Nachfahren besitzen. Jedes Profil kann sein Manifest und seine Lockdatei im eigenen Git-Repository versionieren.
- **BREAKING** Der Multiplexer wird wählbar. Jedes Profil aktualisiert seine direkten Abhängigkeiten unabhängig von seinen Nachfahren. Eine Migration früherer Projektformate gehört nicht zur Lieferung.
- Die vollständige Nutzung an zwei Entwickler-Checkouts und einem unabhängigen CI-Checkout automatisch abnehmen. Zusätzlich gemeinsamen Build und Release aus einem persönlich konfigurierten Checkout prüfen.

## Capabilities

### New Capabilities

- `workspace-profiles` definiert Ableitung, Beiträge, Einstieg und die automatische Abnahme.
- `workspace-profile-updates` definiert Herkunft, private Auswahl und getrennte Aktualisierung.

### Modified Capabilities

Keine bereits archivierte Fähigkeit betroffen.

## Impact

Betroffen sind das eigenständige Template, Copier-Generierung, Updatewerkzeug und Skill, Make-, Compose- und Editor-Einstiege sowie Tests und Dokumentation. Das Produkt liefert die Schnittstellen und öffentliche Testbeispiele. Persönliche Profile, Unternehmensfreigaben und Umbauten anderer Repositories gehören ihren jeweiligen Betreibern.
