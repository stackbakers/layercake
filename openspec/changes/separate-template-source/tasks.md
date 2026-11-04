# Tasks

## 1. Umsetzung und zugehörige Verifikation

- [x] 1.1 Dateiinventar mit Zuordnung Entwicklung, Auslieferung und Projektbesitz dokumentieren; Docker-COPY und Skill-Links vollständig erfassen. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.
- [x] 1.2 Generische Quellen unter template/ abgrenzen und Root-Entwicklungsadapter sowie Tests auf kanonische Quellen umstellen. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.
- [x] 1.3 Projekt-bootstrap, neutrale Agentenregeln und dokumentierte Compose-/Make-/Paket-Erweiterungspunkte einrichten. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.
- [x] 1.4 Isolierte Vorlagenkopie auf fehlende Dateien, ausbrechende Symlinks und unerwünschte Entwicklungsdaten prüfen. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.
- [x] 1.5 Vorhandene Verhaltenstests und Shell-Prüfungen ausführen; genehmigungspflichtige Docker-Hostprüfung separat dokumentieren. Verifikation: zugehörige Dokumentation und gezielte Prüfungen gemeinsam liefern und Ergebnis protokollieren.

## 2. Interaktive Umgebungsregeln

- [x] 2.1 Projektbesessene Konfiguration und gemeinsame Regelauflösung für shell/tmux einführen; Weitergabe, feste Werte, Deaktivierung sowie fehlende und leere Hostwerte unterstützen. Schema und Vorrang gegenüber Standards dokumentieren; gültige, ungültige und widersprüchliche Regeln gezielt testen.
- [x] 2.2 Beide Exec-Aufrufe einschließlich Make-Einstieg auf die gemeinsame Auflösung umstellen. Tests müssen die bisherigen Standards für TERM, VTE_VERSION, DISPLAY, TZ und COLORTERM sowie zusätzliche Variablen, feste Overrides, Deaktivierung und Werte mit Shell-Sonderzeichen bestätigen.
- [x] 2.3 Reichweite der Regeln für neue tmux-Sitzungen und erneutes Attach dokumentieren. Mit gezielter Prüfung bestätigen, dass beide Wege die konfigurierte Exec-Umgebung erhalten; keine nachträgliche Änderung bestehender Prozesse als Erfolgskriterium verwenden.

