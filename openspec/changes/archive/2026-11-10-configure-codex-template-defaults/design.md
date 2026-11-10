# Design

## Context

Siehe proposal.md für die Motivation. Das Template installiert `@openai/codex@latest` beim Image-Build; der vorhandene Smoke-Test prüft bisher Versionen und Hilfeausgaben. Das Home liegt auf einem persistenten Volume. Die aktuelle tmux-Konfiguration stammt aus dem Home und nutzt xclip für PRIMARY und CLIPBOARD. Der konkrete ursprüngliche Konflikt wurde nicht reproduziert.

## Goals / Non-Goals

**Goals:** Eine systemweite Konfigurationsschicht liefert überschreibbare Standards unabhängig vom Alter des Home-Volumes. Die Verifikation unterscheidet Konfigurationsnachweis und interaktive Clipboard-Abnahme.

**Non-Goals:** Home-Migrationen, tmux-Dotfile-Verwaltung, neue Clipboard-Bridges, Änderungen an äußeren Sandbox-Grenzen, automatische Releases oder Projektupdates.

## Decisions

### Systemweite Defaults im Image

`template/infra/codex/config.toml` wird im Dockerfile vor der Smoke-Prüfung nach `/etc/codex/config.toml` kopiert:

```toml
approval_policy = "never"
sandbox_mode = "danger-full-access"

[tui]
vim_mode_default = true
alternate_screen = "never"
copy_on_select = "never"

[tui.keymap.global]
copy = []
```

Die systemweite Schicht wirkt auch bei vorhandenen Homes und bleibt unterhalb persönlicher Konfiguration. Home-Seeding würde vorhandene Volumes nicht erreichen; ein CLI-Wrapper würde persönliche Werte unnötig übersteuern. Kein zusätzliches `default_permissions` setzen: diese Alternative darf nicht mit `sandbox_mode` kombiniert werden. Nutzer mit bereits bestehenden Permission-Profilen müssen im Override-Test berücksichtigt werden; ihre explizite Konfiguration bleibt maßgeblich.

### tmux übernimmt die Verlaufsbedienung

Inline-Modus erhält den Terminal-Scrollback. Automatisches Kopieren und der globale Codex-Kopier-Shortcut werden deaktiviert. Das ist keine Behauptung, sämtliche Codex-Clipboard-Funktionen oder Mausereignisse global abzuschalten. Paste-Erkennung bleibt aktiv. Eine Änderung der tmux-Bindungen wird nicht vorsorglich vorgenommen; bei scheiternder Abnahme wird der konkrete Fehler dokumentiert und der Change nicht als vollständig verifiziert gemeldet.

### Verifikation der tatsächlich geladenen Konfiguration

Die Image-Smoke-Prüfung muss Codex tatsächlich Konfiguration laden lassen; `--help` allein genügt nicht. Ein lokaler App-Server-Protokolltest mit Initialisierung und `config/read` prüft zusammengeführte Werte und Herkunft. Ein anschließendes `thread/start` mit `ephemeral = true` prüft die tatsächlich aufgelöste Sandbox, Approval-Policy und das aktive Permission-Profil; es wird kein Turn gestartet und kein Modell aufgerufen. `config/read` allein weist die effektiven Berechtigungen nicht nach. Strikte Konfigurationsvalidierung wird beim Start aktiviert. Test-Homes enthalten keine Credentials; Prozesse erhalten Timeouts und werden beendet. Persönliche Overrides werden in einem zweiten isolierten Home geprüft, einschließlich klassischer Sandbox-Werte und separat eines Permission-Profils. Ein Negativfall mit unbekanntem Schlüssel stellt sicher, dass die strikte Prüfung tatsächlich greift.

Lokaler Vorabnachweis mit Codex 0.167.0: Bei einer unteren User-Schicht mit `sandbox_mode = "danger-full-access"` und einer höheren, vertrauenswürdigen Project-Schicht mit `default_permissions = "personal-read-only"` und `extends = ":read-only"` liefert `thread/start` `sandbox.type = "readOnly"` sowie das persönliche aktive Permission-Profil. Ein höheres klassisches `sandbox_mode = "read-only"` bleibt ebenfalls wirksam. Diese tatsächliche Schichtauflösung bestätigt die gewählten Legacy-Defaults trotz abweichender allgemeiner Beschreibung in der Permissions-Dokumentation. Sie ersetzt nicht den System-/User-Schichtnachweis im Image-Smoke; der Build muss bei geänderter Codex-Semantik scheitern.

Vorhandene Template-Boundary- und Copier-Prüfungen sichern Auslieferbarkeit. Ein interaktiver Test in der tatsächlichen tmux-/X11-Umgebung prüft Vim, Scrollback, PRIMARY, CLIPBOARD und mehrzeilige Eingaben. Fehlender Display-/Terminalzugriff wird als ausstehende Abnahme ausgewiesen.

## Risks / Trade-offs

- YOLO erweitert die Standardrechte → ausdrücklich dokumentieren; persönliche Overrides und äußere Grenzen gelten weiter.
- Inline verliert Codex-eigene Vollbild-Verlaufsbedienung → vom Nutzer gewählte Abwägung; persönlich überschreibbar.
- `latest` kann Konfiguration oder Protokoll ändern → Build-Smoke muss unbekannte Schlüssel und falsche effektive Werte erkennen.
- Lokales Schema und effektive GUI-Bedienung sind verschiedene Nachweise → Clipboard erst nach interaktiver Abnahme als behoben melden.

## Migration Plan

Image neu bauen und Container mit bestehendem Home neu erstellen; neue Codex-Sitzung starten. Bereits laufende Sitzungen übernehmen die Defaults nicht rückwirkend. Rollback über vorheriges Image oder persönliche Overrides. Build- und Laufzeitaktionen unterliegen den bestehenden Freigaberegeln.

## Sources

- [Konfigurationsrangfolge](https://learn.chatgpt.com/docs/config-file/config-basic)
- [Konfigurationsreferenz](https://learn.chatgpt.com/docs/config-file/config-reference)
- [Konfigurationsschema einschließlich Copy-on-select](https://learn.chatgpt.com/docs/config-schema.json)
