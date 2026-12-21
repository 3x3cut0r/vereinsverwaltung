# TSV Aschach 1946 e. V. · Vereinsverwaltung

Planungspaket für ein neues Git-Repository. Es enthält keine Anwendung, keine echten Daten und keine installierten Abhängigkeiten. In einem bestehenden Projekt die Dateien zuerst vergleichen, insbesondere AGENTS.md und .github/dependabot.yml.

## Start mit OpenCode

1. ZIP inklusive versteckter Ordner im Repo-Root entpacken. OpenCode dort mit `opencode` starten. Ein eigenes Modell ist nicht vorgegeben.
2. Im Build-Modus `/tsv-start` ausführen. Der Auftrag erlaubt nur Analyse und Dokumentation. Alternativ PROMPT.md als Nachricht einfügen. Für die Demo ist ein interaktiver Browser nötig. Webfetch allein reicht nicht. Vorgehen in docs/DEMO.md.
3. Ergebnis in docs/DEMO.md und TASKS.md prüfen. Erst `/tsv-next` beauftragt Entwicklung für genau eine Aufgabe. Alternativ `/tsv-next T01`. Nach Kontextwechsel erneut aufrufen.
4. Mit `/tsv-check` Tests und Änderungen prüfen. Die Befehle brauchen keine Erweiterung für die Projektsteuerung. Browserwerkzeuge werden separat bereitgestellt.

Die erste technische Aufgabe richtet lokale Prüfungen und CI ein. Dependabot ist für GitHub vorbereitet. Die Konfiguration zusammen mit den passenden Manifesten auf den Standardbranch bringen. Vorher fehlen Updateziele. Security Updates separat in den Repository-Einstellungen prüfen. Keine Veröffentlichung oder Lizenzentscheidung ist vorgegeben.

[OpenCode-Projektregeln](https://opencode.ai/docs/instructions) · [Befehle](https://opencode.ai/docs/commands) · [Dependabot](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference)
