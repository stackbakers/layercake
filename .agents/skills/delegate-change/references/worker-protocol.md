# Aufträge, Entscheidungen und Berichte

Aufträge folgen `contracts/task.schema.json`, Berichte `contracts/report.schema.json`,
Supervisorentscheidungen `contracts/decision.schema.json`. `run_id`, `role` und
`base_snapshot` setzt der Runner für jeden Aufruf neu. `snapshot` im Bericht bezeichnet
immer diesen untersuchten Ausgangsstand. Der Runner berechnet den Ergebnisstand selbst.
`changed_files` muss genau die tatsächlichen Änderungen in der Arbeitskopie aufzählen.
Jedes Akzeptanzkriterium benötigt im Review einen `acceptance`-Eintrag mit Beleg.

Große Aufrufkontexte werden vollständig in einer privaten `invocation-context.json`
im Worker-Home bereitgestellt. Der Prompt nennt deren erreichbaren Pfad (im
Sandboxmodus `/tmp/delivery-home/invocation-context.json`). Worker lesen daraus
zuerst `task`, `schema` und `brief` und untersuchen `evidence` gezielt mit
Dateitools. Diff und Manifeste werden dabei nicht abgeschnitten. Kleine Kontexte
bleiben direkt im Prompt; übergroße Rollenprompts werden vor der Aufrufreservierung
abgewiesen.

Bei einem Harnessfehler enthält die Fehlermeldung den relativen Pfad einer privaten
`homes/.../native-failure.json` im Run-Verzeichnis. Diese Datei bewahrt stdout und
stderr mit Dateimodus `0600`; sie kann Zugangsdaten oder Repositoryinhalte enthalten.
Öffentliche Ereignisse und Fehlermeldungen enthalten keine nativen Fehlertexte.
Die Diagnose gezielt auswerten und keine Rohlogs veröffentlichen.

Eingangsaufträge und Arbeitspakete haben `role: implementer`, mindestens ein Kriterium
und einen vorhandenen Schreibbereich (für neue Dateien das Elternverzeichnis).
Abhängigkeiten verweisen auf vorherige oder bereits abgeschlossene Pakete. Kriterien
werden beim Split aufgeteilt, niemals abgeschwächt; Nichtziele bleiben erhalten.

Eine typische Fortsetzungsentscheidung:

```json
{
  "action": "continue",
  "snapshot": "SNAPSHOT-AUS-STATUS",
  "reason": "Kontextlücke: bestehende Parserfunktion in src/parser.py verwenden; Regression für leere Eingabe ergänzen."
}
```

`plan` enthält vollständige `packages`. `diagnose` enthält eine eng begrenzte Frage
in `reason`, optional `resource`. Danach gibt der Runner die Diagnose zurück und
wartet auf eine neue Entscheidung. `reject_findings` enthält `resolutions` mit
`id` und `evidence`. Danach erfolgt ein unabhängiger Reviewaufruf, keine direkte Freigabe.
`block` beendet die automatische Arbeit mit einem benannten Blocker.

Teure Ausnahme: zusätzlich `resource` sowie `exception` mit `blocker`, `alternatives`,
`goal`, `write_scope`, `max_minutes`, `return_to_economy: true`. Sie gilt für genau
einen Aufruf; normale Folgeaufträge verwenden wieder die günstige Auswahl.
Soft-Limits können über `soft_limits.regular` und `soft_limits.escalated` innerhalb
der unveränderlichen harten Run-Grenzen angehoben werden.

Finale Reviewer bekommen zuerst Originalanforderungen, Basis-/Istmanifest und
beobachtete Prüfungen. Frühere Implementiererurteile werden nicht als Freigabegrund
mitgeschickt. Jede finale Reparatur benötigt ein neues unabhängiges Review.
