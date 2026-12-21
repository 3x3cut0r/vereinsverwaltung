# Arbeitsplan

Stand 21.12.2026 · Planungspaket. Keine Anwendung implementiert. Die IDs verweisen auf docs/TESTS.md. Jede Zeile umfasst ihre automatisierten Tests. Bei Teilfortschritt den Rest offen lassen.

- [ ] **T00 · Referenzanalyse** – docs/DEMO.md vervollständigen. Jede Zeile hat Quelle, Zielfunktion und Test. Bei fehlendem Zugang Versuch protokollieren und unbestätigte Punkte offen lassen. T01 darf nach dem Versuch starten.
  - **Partial:** [Public login and manual crosswalk](docs/DEMO.md) documented. Internal screens, actual field requirements, permissions and demo limits still need a controlled read-only session. No implementation started.
  - **Additional acceptance coverage** ([test contract](docs/TESTS.md)): T02 A03 (also check at each protected action); T03 M04–M05; T04 F03; T05 B06; T06 I04; T07 P03–P04; T08/T09 X07. Planned only.
- [ ] **T01 · Grundlage** – Leeres Django-Projekt, uv-Lockfile, PostgreSQL, Dockerfile, Compose, lokales Beispiel für Umgebungsvariablen ohne Secrets. CI und Dependabot abgleichen. Nach sauberem Checkout starten, migrieren und prüfen. A01.
- [ ] **T02 · Zugang und UI** – Nach T01 Rollen, Anmeldung, Abmeldung, geschützte Navigation, responsive Grundansicht, Fehlerseiten. A02, U01.
- [ ] **T03 · Mitglieder** – Nach T02 Liste, Suche, Detailansicht, Aufnahme, Korrektur, Austritt und Abteilungsverlauf. M01–M03, U01.
- [ ] **T04 · Familien und Mandate** – Nach T03 Zahler unabhängig von Mitgliedern, Familienhistorie, Mandatswechsel, gesonderte Rechte. F01, F02, A02.
- [ ] **T05 · Beiträge** – Nach T04 versionierte Tarife, Stichtage, begründete Ausnahmen, schreibfreie Berechnung. B01–B05.
- [ ] **T06 · Umzug** – Nach T05 Importvorschau, Spaltenzuordnung, Konfliktliste, bestätigter atomarer Import. I01–I03.
- [ ] **T07 · Beitragsvorschau** – Nach T05 und T06 Stichtag, Ausschlussgründe, Einzelbeträge, Gesamtsumme, veraltete Vorschau erkennen. P01, P02.
- [ ] **T08 · XML-Profil** – Nach T07 Bankvorgaben klären, Quelle, Gültigkeit, XSD und Testvektoren dokumentieren. Lokalen Generator separat testen. X01–X03. Unbestätigtes Profil nicht produktiv freigeben.
- [ ] **T09 · Export** – Nach T08 Freigabe, unveränderlicher Export, Rechte, Wiederholung, Konkurrenz und Fehlerbehandlung. X04–X06, A02.
- [ ] **T10 · Abnahme** – Nach T09 isolierter Probelauf mit 650 synthetischen Personen, Vergleich je Zahler, Restore, Bedienanleitung und Betriebscheck. E01, E02. Keine Bankeinreichung.

## Übergabeprotokoll

Pro Sitzung eine Zeile ergänzen. Fehlende Werkzeuge, spätere Entscheidungen und offengebliebene Referenzprüfungen ausdrücklich vermerken.

| Datum | Aufgabe | Ergebnis und Prüfbefehl | Offen | Weiter |
|---|---|---|---|---|
| 21.12.2026 | Vorbereitung | Demologin-Seite und Quellen geprüft | Innenansichten | T00 |
| 21.12.2026 | T00 (partial) | `git status --short --branch` clean at entry; isolated Chrome `--headless --dump-dom` confirmed SV Beispiel 9.5.4 login only. Test references and `git diff --check` passed; no application tests. | No interactive browser tool for sign-in. Verify internal workflow and permissions; resolve collection dates, family/age transitions, surcharges, import keys/cutover and bank profile/corrections. | T01 allowed on separate request: clean startup and migration check (A01). Keep T00 live checks open. |
