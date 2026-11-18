# Von Schnittstelle 1 auf 2 aktualisieren

Beginne mit dem geprüften Updateplan und einem separaten Updatebranch.
Eine bestehende Installation mit Schnittstelle 1 kann das neueste
Major-Release noch übersehen. Verwende dann den Update-Skill samt
Prüfwerkzeug aus einem geprüften Checkout der neuen Quelle und führe
auch dessen `infra/template-update.py` aus. Die vorhandenen
Copier-Metadaten bleiben die Grundlage.

1. Rendere den belegten Zielstand zusätzlich mit Copier in ein temporäres
   Verzeichnis und vergleiche die beiden Projektdateien. Verwende dieselbe
   Basisvariante und denselben Projektnamen wie im Ausgangsstand.
2. Übernimm den neuen `base`-Build sowie `dev.extends` in `compose.yaml`.
   Erhalte Projektnamen, Service-Namen, Volume-Name und Home-Pfad. Übertrage
   eigene Mounts, Env-Werte, Laufzeitbefehle, Build-Argumente und weitere
   Dienste. Die Shell aus `.devenv.json` gehört zu `dev.environment.SHELL`.
3. Übertrage eigene Dockerfile-Anweisungen aus dem bisherigen Projekt
   sowie Einträge aus `project/packages.txt` und den bewusst ausgewählten
   Tool-Paketen in das neue Dockerfile. Starte vom neuen `FROM base` und
   behalte `USER dev` am Ende. Für eine ausgewählte Personal-Stufe oder
   andere Build-Kontexte überträgst du deren explizite Referenzen und
   bindest den vorhandenen Home-Hook ein. Prüfe dabei insbesondere, unter
   welchem Pfad die Dotfiles tatsächlich gebaut werden. Ein bereits
   kompatibles Dockerfile kann direkt in den Test aus Schritt 5 gehen.
4. Belasse alte Lockdateien, Quellen und importierte Skills als
   Referenz für die Migration. Die neuen Laufzeitbefehle beziehen ihre
   Einstellungen aus Compose und Dockerfile. Ersetze einen alten Home-Pfad,
   Socket oder benutzerdefinierten Startmechanismus erst, wenn dessen
   Zuordnung geklärt ist. Bei unklarer Zuordnung nenne Datei und Einstellung
   und halte auf dem Updatebranch an.
5. Prüfe den Diff und `make config`. Prüfe den Build und Start mit
   `make build` und `make up` in einem Testprojekt mit eigenem Compose-Namen
   und Test-Home. Prüfe den Erhalt von eigenen Skills und lokalen Secrets.
   Aktualisiere erst dann den Hauptbranch nach dem normalen Skill-Ablauf.
