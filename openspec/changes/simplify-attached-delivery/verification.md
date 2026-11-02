# Verification

Die Tests verwenden temporäre Git-Repositories und synthetische Adapter/Worker.
Es werden keine kostenpflichtigen Provideraufrufe oder privilegierten Aktionen ausgeführt.

| Anforderung | Nachweis |
| --- | --- |
| Attached-only und entfernte Schnittstellen | `AttachedContractTests.test_removed_configuration_and_cli_are_rejected`, Attached-CLI-Integration; Referenzsuche in Skill und README |
| Telegram ohne Detached-Supervisor | bestehende `test_agent_delivery_dialog.py`-Tests für persistente Fragen, erste Antwort und Wiederholung |
| Geteilte Policy und begrenzte lokale Felder | `ConfigurationSchemaTests`, `ConfigurationResolutionTests`, `ConfigurationWriterTests` |
| Lokale Zustimmung, neue Klone und Brokeränderungen | `AttachedContractTests.test_clone_shares_policy_without_consent`, `LocalBindingTests` und bestehende Broker-/Direct-Tests |
| Migration, Konflikte und Schreibunterbrechung | `ConfigurationMigrationTests`; Originaldatei bleibt unverändert, fehlender Abschluss blockiert Lesen/Ausführung |
| Lokale Daten außerhalb von Snapshots | `AttachedContractTests.test_local_receipts_never_enter_source_snapshot_even_if_force_tracked`; gemeinsamer Laufzeit-Lock bleibt unverändert |
| Eingefrorene Runs und explizite Übernahme | bestehende `ResumeConfigurationTests`, `PromptAdoptionTests` und `test_limit_only_reload_preserves_phase_plan_and_counters`; letzterer isoliert die Policyübernahme vom separat geprüften Quelländerungs-Gate |
| Premium ohne Rückfrage, Audit und einmalige Anwendung | `test_premium_exception_is_one_call_and_bounded`, `AttachedIntegrationTests.test_shared_config_premium_review_and_cli_resume` |
| Premium-Grenzen und unveränderte Defaults | `PremiumBoundaryTests`, vorhandene Ressourcen-, Budget- und Reparaturgrenztests |
| Privilegierte Aktionen | Review von Skill, Supervisorprompt und Hilfe: Premium-Ausnahmen ersetzen keine gesonderte Betriebssystemfreigabe |

Detached-spezifische Hintergrund-, Supervisor-Provider-Recovery- und Smoke-Tests
entfallen zusammen mit den betreffenden Schnittstellen. Gemeinsame Writer-Recovery,
Import-Reconciliation, Review-, Evidenz- und Budgetprüfungen bleiben erhalten.
Die früheren Supervisor-Korrekturtests prüfen jetzt die Ablehnung einer ungültigen
und anschließende Annahme einer korrigierten Attached-Entscheidung ohne Provideraufruf.

Befehle für den Abschluss:

```sh
python3 -m unittest discover -s tests -p 'test_agent_delivery*.py'
git diff --check
openspec validate simplify-attached-delivery --strict
```

Ergebnis: Die vollständige Suite bestand mit 179 Tests ohne Auslassungen. Nach
der abschließenden Importvalidierung bestanden zusätzlich sieben gezielte
Konfigurations-/CLI-Tests. Ein `ResourceWarning` zur impliziten Bereinigung eines
temporären Testverzeichnisses trat auf; es gab keine Testfehler.
`git diff --check` und die strenge OpenSpec-Validierung waren erfolgreich.
Ein Live-Test mit echten Providerzugängen oder einem Telegram-Bot wurde nicht
ausgeführt; Telegram ist durch die bestehenden synthetischen Tests abgedeckt.

## Review-Korrekturen

Alle vier Review-Befunde sind durch `ReviewRegressionTests` und
`PartialTeamMigrationTests` abgedeckt: alte Attached-Snapshots mit unveränderten
Limits, neue Worktrees nach Migration und Policyänderung, partielle alte
Konfigurationen einschließlich wiederholbarer Ressourcenübernahme sowie ungültige
`verification`-Importwerte ohne Dateiveränderungen. Alte Run-Snapshots werden vor
dem Überschreiben zusätzlich unverändert gesichert.

Die vollständige Suite bestand mit 188 Tests; nach der abschließenden Prüfung der
übertragenen Brokerzustimmung bestanden zusätzlich neun gezielte Regressionstests.
`git diff --check` und strenge OpenSpec-Validierung waren erfolgreich. Der bekannte
ResourceWarning zur Bereinigung eines temporären Testverzeichnisses trat weiterhin auf.

## Dauerhafte Migrationsziele

`DurableMigrationTests` prüft wiederholte Schreibunterbrechungen bei partieller
Altkonfiguration: ausschließlich in der Teamdatei vorhandene Ressourcenverfügbarkeit
und Brokerpfade bleiben in den gesicherten Zielen erhalten und werden beim erneuten
Abschluss wiederhergestellt. Ungültige Container und Ressourcen-IDs in beiden alten
Quellen werden ohne Dateiänderungen mit Fehlercode 2 abgelehnt.

Die vollständige Suite bestand mit 190 Tests; nach der abschließenden zusätzlichen
ID-Prüfung bestanden elf gezielte Regressionstests. Diff-Check und strenge
OpenSpec-Validierung waren erfolgreich. Der bekannte ResourceWarning zur
Bereinigung eines temporären Testverzeichnisses trat weiterhin auf.

Die Legacy-Erkennung berücksichtigt außerdem alte Supervisor-Rollen und
Ressourcenbindungen ohne explizites Modusfeld. `ImplicitAttachedMigrationTests`
prüft diese Varianten einschließlich wiederholter Migration. Alle 45 Tests des
Konfigurationsmoduls sowie Diff-Check und strenge OpenSpec-Validierung bestanden.

Auch ausschließlich vorhandene alte Supervisor-Budgetfelder werden als Legacy
erkannt. `test_old_budget_without_mode_migrates_and_repeats` prüft normale und
unterbrochene Migration mit erneuter Ausführung: `final_supervisor_calls` entfällt,
Abschlussreserve und Gesamtbudget bleiben erhalten. Alle 46 Konfigurationstests,
Diff-Check und strenge OpenSpec-Validierung bestanden.
