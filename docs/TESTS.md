# Testvertrag

Jedes ausgelieferte Verhalten erhält automatisierte Tests einschließlich Fehlerpfaden. Diese Liste ist die Mindestabnahme. Ergänze bei jedem neuen Feld, Filter, Recht, Fehler und bei jeder Änderung passende Tests. Dokumentiere je ID die tatsächlichen Testnamen. Keine Testausführung gegen DFBnet, Bank, Produktivsystem oder reale Mitgliederdaten.

## Prüfungen ab T01

Lokale und GitHub-Actions-Prüfungen mit identischen Befehlen über Make-Targets für Lint, Typprüfung, Migrationen, Unit-, PostgreSQL-Integrations- und Playwright-Tests sowie einen Gesamtcheck. pytest, pytest-django und Branch-Coverage mit Bericht fehlender Zweige. Ziel für Beitragsrechnung, Freigabe und XML sind 100 % Anweisungs- und Zweigabdeckung. Zusätzlich fachliche Assertions gegen unabhängige Erwartungswerte. Tests mit fester Uhr, isolierter Datenbank und synthetischen Daten. CI auf Push und Pull Requests einschließlich Dependabot ohne Produktionssecrets. Keine externen Zugriffe während der Fachtests.

The [T00 reference analysis](DEMO.md) adds A03, M04–M05, F03, B06, I04, P03–P04 and X07. These are planned acceptance cases, not implemented tests or execution results.

F04–F05, B07–B08, N01–N07 and R01–R06 are also planned acceptance cases. N01–N07 use only synthetic data and a fake transport. Unconfirmed business rules remain subject to review and block affected releases as described in [REGELN.md](REGELN.md).

| ID | Szenario | Erwartung |
|---|---|---|
| A01 | Leere DB, Upgrade ab vorheriger Migration, Container-Neustart | Start erfolgreich, Daten erhalten, keine ausstehenden Modelländerungen |
| A02 | Gast, Leserecht, Bearbeitung, Exportrecht je Ansicht und Direktaufruf, fremde ID, fehlendes CSRF | Matrix serverseitig durchgesetzt, keine unberechtigten Downloads oder Datenlecks |
| A03 | Member editor without payment or mandate access; preview-only user; importer without export rights; direct requests | No mandate details or bank edits via member access; mask account data in previews; deny unauthorised upload, release and download without side effects |
| U01 | Browser 390 und 1440 px, Tastatur, Leerliste, Fehler, Erfolg, Zurück | sichtbarer Fokus, verständliche Fehler, Filter erhalten, zentrale Aktion erreichbar |
| M01 | 650 Datensätze, Umlaute, gleiche Namen, Sortierung und Seitenwechsel | stabile Reihenfolge und Treffer, keine Auslassungen |
| M02 | Mitglied aufnehmen, doppelte Nummer, parallele Änderung | eindeutige Nummer, Konflikt sichtbar, keine verlorene Änderung |
| M03 | Zwei Sparten, eine verlassen, später Vereinsaustritt | korrekter Bestand je Stichtag, Verlauf bleibt, keine doppelten Grundbeiträge |
| M04 | Combined name fragment, status and department filters; separate exact textual member number; no results and return | Correct matches and empty state; retain filter, sort and page on return; no bank data in URL |
| M05 | Club exit notice versus confirmed year-end exit; four weeks, disputed deadline; cancel edit | Flag disputed deadline without deciding it; distinguish notice from confirmed exit; cancel changes and retain departmental history |
| F01 | Vier Personen im gültigen Familienvertrag, zwei Sparten | ein Grundbeitrag 100 €, alle vier einzeln auffindbar |
| F02 | Externer Zahler, identische IBAN bei zwei Verträgen, Mandatswechsel | keine automatische Zusammenführung, nur gültiges Mandat nutzbar |
| F03 | Family versus unrelated people sharing a payer or address; dated changes and switch to external payer | Preserve correct relationships and effective dates; no second fee or stale mandate |
| F04 | Family with a child and a spouse, including a payer who is neither; import a relationship with an unknown role | Keep child and spouse roles distinct and payer assignment independent. Flag the unknown role as unresolved; do not infer it from age, address or payer |
| F05 | At 2026-01-01 list a still-assigned family child born 2007-12-31 after a missed transition run, alongside a spouse; test child auto-transition off and on separately from timing | List the child aged 18 even after the missed run; exclude the spouse. Off leaves the assignment unchanged; on applies only an eligible confirmed transition according to its timing. For an active individual using the same payer, check mandate scope; block invalid payment and prevent a double fee |
| B01 | Jeden Tarif am 30.06. und 01.07. anlegen | Beträge gemäß beiden Spalten in REGELN.md |
| B02 | 15.04., 16.04., 01.07. und Jahreswechsel | Jahreslauf, offener Einzugstermin und sofortige Fälligkeit unterscheidbar |
| B03 | 18. und 65. Geburtstag, Schaltjahr, letztes Familienkind | unklare Übergänge zur Prüfung, bestätigte Regeln mit Vorher- und Nachherwert testen |
| B04 | Erlass, Stundung, Ermäßigung und Ehrenstatus | korrekte Gültigkeit, keine Null-Lastschrift, kein Fortwirken nach Ablauf |
| B05 | Tarifänderung zum Jahreswechsel | alte Vorschau reproduzierbar, neuer Zeitraum verwendet richtige Version |
| B06 | Active member, two departments, covered through 31 December; repeat preview before and after the year boundary, also outside membership or assignment dates | No charge for covered or ineligible periods; one €70 base fee for the next eligible full year at the unchanged rate, no unconfirmed surcharge |
| B07 | Member turns 65 on 2026-06-15; compare active status with active tariff against other status and tariff combinations | At the applicable effective date, only the eligible fee tariff changes to the passive rate of €40 under the current schedule; membership and department status never change, and history remains accurate |
| B08 | Members turn 18 or 65 on 2026-06-15; compare default timing with the 'Am Geburtstag' setting, repeat the transition and inspect historical periods separately from preview | Default effective date is 2027-01-01 for both ages; 'Am Geburtstag' uses 2026-06-15. Repetition is idempotent, history remains accurate and no retroactive charge is silently created; preview alone performs no transition |
| I01 | Führende Nullen, Freifelder, zwei Abteilungen, abweichender Zahler | vollständige und nachvollziehbare Zuordnung |
| I02 | Defekte Zeile, unbekannte Referenz, geänderte Datei nach Prüfung | präziser Fehler, keine Teilimporte |
| I03 | Identischer Import zweimal, Altbestand bereits abgerechnet | keine Dubletten oder erneuten Beiträge für dieselbe Periode |
| I04 | Compare synthetic CSV variants with missing payer versus repeated groups, ambiguous IDs and matching names | Flag missing stable keys and ambiguity rather than guessing; no writes until confirmation |
| P01 | Familie 100 €, Aktiv 70 €, Kind ab Juli 15 €, Ehrenmitglied 0 €, getrennte Verträge und gültige Mandate | über alle ausgewählten Fälligkeiten 185 €, drei Lastschriften, keine Schreiboperation |
| P02 | Mandat nach Vorschau widerrufen | Freigabe blockiert, erneute Prüfung verlangt |
| P03 | Valid active member €70, active entrant on 16 April €70 with unresolved collection date, honorary member €0 | Show three people, one eligible debit (€70), one blocked case (€70, date unresolved) and one exemption (€0). No zero debit or silent subset; require explicit review before releasing the eligible debit |
| P04 | Change tariff, payer or selection after preview; separately revoke release rights | Require a fresh preview for changed inputs. Deny release after rights loss. No reservation during preview or export on failure |
| N01 | Automatic family-child to active transition in Europe/Berlin: birthday 2027-06-15 versus 2028-01-01 timing; check 2026-05-31 and 2026-06-01 for the former, 2027-05-31 and 2027-06-01 for the latter; include spouses, disabled automation, cancellations and age 65 | Notification eligibility starts on June 1 of the year before the actual effective transition: 2026-06-01 for the birthday and 2027-06-01 for January 1. Exclude spouses, disabled or cancelled transitions and age-65 transitions |
| N02 | Eligible child with distinct permitted payer and child contact emails, then a shared permitted address; include siblings and bank details in synthetic records | Notify each distinct permitted address once; include the child's name, transition date and confirmed annual active amount from the target tariff and period. Include no bank data or sibling information |
| N03 | Miss the eligible day or add an eligible child late but before transition; run concurrently and retry | Process eligible cases before transition; ensure uniqueness per transition and address across concurrent runs and retries. Transport acceptance is not delivery confirmation |
| N04 | Missing or invalid contacts, unconfirmed fee, failed send and ambiguous send status alongside unaffected cases | Flag only affected cases for review; no silent failures, blind resends or data leaks. Unaffected cases remain eligible |
| N05 | Change payer before sending; change tariff or cancel after sending; preview and attempt configuration with restricted rights | Revalidate before sending when the payer changes; mark a post-send tariff change or cancellation for correction review. Preview sends nothing; restrict configuration to authorised users |
| N06 | Change the annual start from 1 June to 15 August for a 01.01.2028 transition; try an invalid date and reschedule after an accepted notice | With the new setting, no send on 14.08.2027; eligible on 15.08.2027. Show next run and count, reject invalid dates, keep the fee date unchanged and never resend accepted notices |
| N07 | Edit subject and body; preview synthetic recipients with a different future fee, unknown placeholders or missing required details | Use the saved template and future fee for pending messages. Preview sends nothing, invalid templates cannot be activated and edits do not trigger duplicate notices |
| X01 | Freigegebener synthetischer Referenzfall | Namespace, Gläubiger, Mandat, Datum, IDs, Betrag, Gruppensummen und XSD korrekt |
| X02 | Ungültige IBAN, fehlendes Mandatsdatum, ungültige Zeichen, leere Auswahl | verständliche Fehler, keine ungültige Datei |
| X03 | Sonderzeichen, lange Namen, mehrere Termine und fehlerhafte Kontrollsumme | korrektes Escaping, Profilgrenzen, Gruppierung und Negativtest unabhängig vom Generator |
| X04 | Doppelklick, parallele Freigaben und überlappende Auswahl in echten DB-Transaktionen | dieselbe Position maximal einmal exportiert |
| X05 | Abbruch vor Speicherung und Verbindungsabbruch nach Speicherung | Rollback bzw. identischer erneuter Download ohne neuen Lauf |
| X06 | Export erneut laden nach Rechteentzug | Zugriff verweigert, keine IBAN oder XML in Logs und Fehlermeldungen |
| X07 | Omit creditor details, approved bank profile or collection date in turn; compare distinct confirmed fee due and collection dates | Block release on missing or unconfirmed inputs; never substitute a due date or temporary mandate date. With valid inputs use the confirmed collection date in XML |
| R01 | Annual BLSV report using synthetic members and sports against a verified template; round-trip the generated file through an Excel-compatible reader | Produce a true XLSX or XLS file in the verified template format, not CSV; verify required template fields and sports, including multiple sports, survive the round trip |
| R02 | BLSV report with an unconfirmed template or mapping, missing or invalid required data, and users with and without download permission | Block generation or release for each unresolved template, mapping or data error; identify errors, omit unnecessary data, make no submission, and deny restricted downloads without permission |
| R03 | Proposed completed-age filter: select 30 as of 2026-06-15; two members turn 30 on 2026-06-15 and 2026-06-16 respectively | Include the first at 30, exclude the second at 29. Excel and/or PDF must contain the same selection and reference date as the list |
| R04 | Membership started 2016-06-15; select dates 2026-06-14, 2026-06-15, 2026-06-16 and 2027-06-15; compare single 10-year and multiple 10, 20, 30, 40, 50-year filters | Completed years are respectively 9, 10, 10 and 11. Both filters match only the two dates with exactly 10 completed years; the multiple filter also matches exactly 20, 30, 40 and 50, not intermediate years |
| R05 | Compare the seven BLSV sample fields to the verified annual workbook; blank optional fields, then omit each required field in turn | Allow empty title and suffix; require surname, given name, gender, date of birth and sport code. Check `m/w/d` and `TT.MM.JJJJ` display. Never substitute a renamed CSV |
| R06 | Check the seven TSV import codes, a custom code with leading zeros, Gymnastik and Walking together, multiple sports, passive membership and a fee change at 65 | Preserve club codes as text. Flag Walking (TSV 34, reference 17) for review without overwriting it. After confirmation report a shared 34 only once per person, retaining other applicable sports regardless of tariff. No automatic `99` |
| E01 | Browser vom Import bis XML-Download, 650 synthetische Mitglieder | Einzelvergleich je Zahler und Gesamtsumme gegen unabhängige Sollwerte, keine Bankanfrage |
| E02 | Backup in isolierte Umgebung zurückspielen | Bestand, Rechte und bereits exportierte Positionen bleiben konsistent |

XSD-Erfolg allein genügt nicht zur Bankfreigabe. Vor Echtbetrieb Bankprofil und Ergebnisse im vorgesehenen Testverfahren bestätigen. Keine echte Einreichung durch Agenten.
