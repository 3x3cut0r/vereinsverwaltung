# Arbeitsregeln für OpenCode

Lies zu Beginn TASKS.md und die für die Aufgabe relevanten Dateien unter docs/. Prüfe den Arbeitsbaum. Die konkrete Nutzernachricht hat Vorrang. Behalte fremde Änderungen. Antworte auf Deutsch und per Du. Schreibe Quellcode, Kommentare, technische Bezeichner und Testnamen auf Englisch. UI, Fehlermeldungen, Bedienhilfen und Projekttexte auf Deutsch.

Use English for all file and directory names, code, identifiers, comments, test names and log messages. Preserve existing German documentation, official field labels and import formats. Keep the documentation interface in German. Update links when moving files and check the documentation build before handover.

Follow the [development guide](docs/DEVELOPMENT.md) and [coding guidelines](docs/GUIDELINES.md). Use Conventional Commits and run `make check`. Never commit or push directly to `main`. Do not bypass hooks.

**Task completion:** Unless the user opts out, commit reviewed task files directly on `develop` after checks pass and push without asking again. Immediately open or update one same-repository `develop` → `main` pull request covering all completed work since the last merge. Keep its summary cumulative and list pending acceptance checks; do not wait for a DEV host to open the PR. Verify CI and report the PR link, checks and blockers. Leave merging and application deployment to the user.

The publication rule excludes T00 analysis and `/project-check`: neither may stage, commit, push or change pull requests.

## Produktgrenzen

Build for [one club per installation](docs/ARCHITECTURE.md#one-club-per-installation). Keep club names, domains, branding and policy values out of core defaults. Use the reference club only in examples, dedicated profiles and their tests. The external demo restriction below does not exclude our own synthetic demo package.

Eine selbst gehostete Webanwendung für einen Verein. Mitglieder, Abteilungen, Familien, Beitragslogik, dateibasierter Umzug und SEPA-XML zum manuellen Download. Keine Finanzbuchhaltung, Rechnungsverwaltung, offenen Posten, Mahnungen, Rücklastschriften, Kontoumsätze, Bankübermittlung oder direkte DFBnet-Verbindung. Keine öffentliche API, kein DRF, keine Tokens, keine Webhooks und kein WordPress-Connector. Demo nur als Arbeitsreferenz außerhalb der Anwendung. Keine Übernahme von Code, Assets oder Markenauftritt.

Product clarification (21.12.2026, [club decisions](docs/RULES.md)): the general invoicing exclusion does not cover numbered membership-fee invoices and their optional individual delivery. Manual payment confirmation with exceptions and voucher submission status are limited to club fees. They do not include accounting entries, bank access, automated submissions or handling returned debits. This scope clarification does not authorise implementation or sending real messages.

## Arbeitsweise

- `/project-start` covers T00 documentation only. Implement only on request, one ready task per `/project-next`. Split oversized tasks first. `/project-check` reviews without editing project files.
- Verknüpfe jedes Verhalten mit einem Akzeptanzfall. Schreibe zuerst einen aussagekräftigen fehlschlagenden Test, implementiere minimal, prüfe anschließend die gesamte betroffene Kette. Ergänze bei jedem Fehler einen Regressionstest.
- Teste UI, Berechtigungen, Fehlerfälle und Seiteneffekte. Keine abgeschalteten Prüfungen, unbemerkten Skips oder pauschalen Coverage-Ausnahmen. Markiere nur nach ausgeführten erfolgreichen Prüfungen als erledigt.
- Halte fachliche Entscheidungen mit Datum und Quelle in docs/RULES.md fest. Bei ungeklärten Regeln mit Geldwirkung keine stillen Defaults. Zeige betroffene Fälle in der Vorschau und sperre deren Freigabe. Unabhängige Arbeit fortsetzen.
- Keep real member, banking and credential data out of Git, prompts, logs, screenshots, CI and tests. Keep private exports outside the agent workspace. Only the task handoff above and the Pages exception below are authorised by default for external publication.
- Exception explicitly approved by the club: the dedicated GitHub Actions workflow may deploy only the public Zensical documentation from `main` to GitHub Pages after merge. Never deploy the application, member data, artifacts or secrets through this workflow.
- Aktualisiere TASKS.md nach jedem Schritt mit Status, Prüfbefehlen, Ergebnis und nächstem Schritt. Berichte, was nicht geprüft wurde. Bei fehlenden Werkzeugen den konkreten Blocker nennen.
