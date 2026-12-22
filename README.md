# TSV Aschach 1946 e. V. · Vereinsverwaltung

Planungspaket für ein neues Git-Repository. Es enthält keine Anwendung und keine echten Daten. In einem bestehenden Projekt die Dateien zuerst vergleichen, insbesondere AGENTS.md und .github/dependabot.yml.

## Start mit OpenCode

1. ZIP inklusive versteckter Ordner im Repo-Root entpacken. OpenCode dort mit `opencode` starten. Ein eigenes Modell ist nicht vorgegeben.
2. Im Build-Modus `/tsv-start` ausführen. Der Auftrag erlaubt nur Analyse und Dokumentation. Alternativ PROMPT.md als Nachricht einfügen. Für die Demo ist ein interaktiver Browser nötig. Webfetch allein reicht nicht. Vorgehen in docs/DEMO.md.
3. Ergebnis in docs/DEMO.md und TASKS.md prüfen. Erst `/tsv-next` beauftragt Entwicklung für genau eine Aufgabe. Alternativ `/tsv-next T01`. Nach Kontextwechsel erneut aufrufen.
4. Mit `/tsv-check` Tests und Änderungen prüfen. Die Befehle brauchen keine Erweiterung für die Projektsteuerung. Browserwerkzeuge werden separat bereitgestellt.

## Development and release plan

The club selected Django, PostgreSQL and Docker Compose. Test new features locally and on a protected DEV URL with synthetic data. GitHub Actions will build, start and test changes in isolation. Promote accepted changes through a `develop` → `main` pull request. Production on the club VPS requires a separate manual release.

See the [environment and release design](docs/ARCHITECTURE.md), [implementation plan](TASKS.md), [acceptance criteria](docs/TESTS.md), [development guide](docs/DEVELOPMENT.md) and [coding guidelines](docs/GUIDELINES.md). Local developer tooling is available; the application runtime and deployment remain planned. Dependabot is prepared; check its target branches, manifests and security updates when setting up CI.

## Documentation quickstart

Browse the [documentation in Git](docs/index.md). Set up local developer tooling as described in the [development guide](docs/DEVELOPMENT.md), then start [Zensical](https://zensical.org/docs/) locally:

```bash
.venv-tools/bin/zensical serve
```

Build the documentation with strict checks:

```bash
make docs
```

Git tracks the Markdown sources, not the generated `site/` directory. The documentation is not published.

[OpenCode-Projektregeln](https://opencode.ai/docs/instructions) · [Befehle](https://opencode.ai/docs/commands) · [Dependabot](https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference)
