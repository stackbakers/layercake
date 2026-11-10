# Tasks

## 1. Skill und Rollenablauf

- [x] 1.1 Kanonischen Skill und dünne Root-/Provider-Einstiege mit Modellwahl, commit/review-agent, fester Reviewbasis und unbegrenzter Schleife implementieren; Verweise und Ablauf anhand der Spec prüfen.
- [x] 1.2 Gezieltes Staging vor commit sowie Schutz fremder Änderungen dokumentieren; leeren Index, Konflikte und Hookfehler in der Szenarioprüfung berücksichtigen.

## 2. Telegram und Bereinigung

- [x] 2.1 Eigenständige Telegram-Brücke mit privater Bindung, dauerhafter Inbox/Outbox, freiem Text, Deduplizierung und Queue-/Übernahmebestätigung implementieren; Transport- und Wiederanlauffälle mit isolierten Tests prüfen.
- [x] 2.2 Alte Runtime, Schemata, Prompts und ausschließlich zugehörige Tests entfernen; aktive Altprozesse vorher prüfen und private Altdaten erhalten. Dateiinventar und Imports prüfen.
- [x] 2.3 Docker-, Smoke-, Template- und Adapterintegration auf schlanken Skill und Telegram-Helfer umstellen; vorhandene unabhängige Tests erhalten und ausführen.
- [x] 2.4 Aktive Dokumentation zu Rollen, Telegram-Einrichtung, Queuefehlern, fehlenden Voraussetzungen und Breaking Changes aktualisieren; Links prüfen, historische Archive erhalten.

## 3. Abnahme

- [x] 3.1 Relevante Tests und make check ausführen; verbleibende Umgebungsgrenzen und tatsächliche Telegram-Liveverifikation präzise dokumentieren, keine nicht ausgeführte Prüfung behaupten.
- [x] 3.2 Erste Implementierungsrunde mit commit abschließen und durch GPT-6 Astra High mit review-agent prüfen lassen; Befunde durch passend gewählten Implementierer korrigieren, committen und unabhängig erneut prüfen bis No findings.
- [x] 3.3 Finalen Change und Spezifikationen mit openspec validate --strict und Diffprüfung verifizieren; kein Push, Deployment oder Archivieren.

## Prüfstand der ersten Implementierungsrunde

- `make check`: 141 Tests erfolgreich, anschließend Shellsyntaxprüfung erfolgreich.
- Ergänzend `tests.test_sandbox`: 5 Tests erfolgreich, einschließlich echter
  Bubblewrap-Schreibschutz- und Abhängigkeitsprüfungen in der Root-Umgebung.
- Skillvalidierung, Markdown-Linkprüfung, `git diff --check` und
  `openspec validate simplify-delegate-change --strict`: erfolgreich.
- Telegram live: Botidentität und fehlender Webhook geprüft, neue explizite
  Threadbindung und Statusversand bestätigt. Eine neue freie Nutzernachricht
  wurde tatsächlich empfangen, von der Codex-Queue angenommen und in der aktiven
  Sitzung gelesen, beantwortet und bestätigt. Resume nach beendeter Sitzung
  wurde nicht separat live geprüft.
- Kein Imagebau, privilegierter Docker-Laufzeitnachweis, Push, Deployment oder
  Archivieren. Frühere lokale Testfehler betrafen eingeschränkte Socketrechte
  und fehlende Testabhängigkeiten; die Root-Prüfungen liefen erfolgreich.
- Unabhängige Review-/Korrekturschleife (3.2) folgt nach dem Rundencommit.
- Erste Reviewkorrektur: Leere Polls erneuern den Updatezeitpunkt nicht mehr;
  14 Telegram-Tests erfolgreich, einschließlich acht simulierter Tage leerer
  Polls mit anschließend niedrigerer Update-ID und Deduplizierung.

Reviewabschluss: Erst-Review durch GPT-6 Astra High für `766af48..fd41470` mit einem P2-Cursorbefund. Reparatur durch GPT-6.1 Sol Low in `f563df1`; frisches GPT-6 Astra Medium Review für `766af48..f563df1`: **No findings.** Reviewer prüfte zusätzlich 23 Telegram-/Adapter-/Sandboxfälle erfolgreich. Kein Imagebau, privilegierter Containercheck oder Live-Resume einer beendeten Sitzung ausgeführt.
