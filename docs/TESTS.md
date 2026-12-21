# Testvertrag

Jedes ausgelieferte Verhalten erhält automatisierte Tests einschließlich Fehlerpfaden. Diese Liste ist die Mindestabnahme. Ergänze bei jedem neuen Feld, Filter, Recht, Fehler und bei jeder Änderung passende Tests. Dokumentiere je ID die tatsächlichen Testnamen. Keine Testausführung gegen DFBnet, Bank, Produktivsystem oder reale Mitgliederdaten.

## Prüfungen ab T01

Lokale und GitHub-Actions-Prüfungen mit identischen Befehlen über Make-Targets für Lint, Typprüfung, Migrationen, Unit-, PostgreSQL-Integrations- und Playwright-Tests sowie einen Gesamtcheck. pytest, pytest-django und Branch-Coverage mit Bericht fehlender Zweige. Ziel für Beitragsrechnung, Freigabe und XML sind 100 % Anweisungs- und Zweigabdeckung. Zusätzlich fachliche Assertions gegen unabhängige Erwartungswerte. Tests mit fester Uhr, isolierter Datenbank und synthetischen Daten. CI auf Push und Pull Requests einschließlich Dependabot ohne Produktionssecrets. Keine externen Zugriffe während der Fachtests.

The [T00 reference analysis](DEMO.md) adds A03, M04–M05, F03, B06, I04, P03–P04 and X07. These are planned acceptance cases, not implemented tests or execution results.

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
| B01 | Jeden Tarif am 30.06. und 01.07. anlegen | Beträge gemäß beiden Spalten in REGELN.md |
| B02 | 15.04., 16.04., 01.07. und Jahreswechsel | Jahreslauf, offener Einzugstermin und sofortige Fälligkeit unterscheidbar |
| B03 | 18. und 65. Geburtstag, Schaltjahr, letztes Familienkind | unklare Übergänge zur Prüfung, bestätigte Regeln mit Vorher- und Nachherwert testen |
| B04 | Erlass, Stundung, Ermäßigung und Ehrenstatus | korrekte Gültigkeit, keine Null-Lastschrift, kein Fortwirken nach Ablauf |
| B05 | Tarifänderung zum Jahreswechsel | alte Vorschau reproduzierbar, neuer Zeitraum verwendet richtige Version |
| B06 | Active member, two departments, covered through 31 December; repeat preview before and after the year boundary, also outside membership or assignment dates | No charge for covered or ineligible periods; one €70 base fee for the next eligible full year at the unchanged rate, no unconfirmed surcharge |
| I01 | Führende Nullen, Freifelder, zwei Abteilungen, abweichender Zahler | vollständige und nachvollziehbare Zuordnung |
| I02 | Defekte Zeile, unbekannte Referenz, geänderte Datei nach Prüfung | präziser Fehler, keine Teilimporte |
| I03 | Identischer Import zweimal, Altbestand bereits abgerechnet | keine Dubletten oder erneuten Beiträge für dieselbe Periode |
| I04 | Compare synthetic CSV variants with missing payer versus repeated groups, ambiguous IDs and matching names | Flag missing stable keys and ambiguity rather than guessing; no writes until confirmation |
| P01 | Familie 100 €, Aktiv 70 €, Kind ab Juli 15 €, Ehrenmitglied 0 €, getrennte Verträge und gültige Mandate | über alle ausgewählten Fälligkeiten 185 €, drei Lastschriften, keine Schreiboperation |
| P02 | Mandat nach Vorschau widerrufen | Freigabe blockiert, erneute Prüfung verlangt |
| P03 | Valid active member €70, active entrant on 16 April €70 with unresolved collection date, honorary member €0 | Show three people, one eligible debit (€70), one blocked case (€70, date unresolved) and one exemption (€0). No zero debit or silent subset; require explicit review before releasing the eligible debit |
| P04 | Change tariff, payer or selection after preview; separately revoke release rights | Require a fresh preview for changed inputs. Deny release after rights loss. No reservation during preview or export on failure |
| X01 | Freigegebener synthetischer Referenzfall | Namespace, Gläubiger, Mandat, Datum, IDs, Betrag, Gruppensummen und XSD korrekt |
| X02 | Ungültige IBAN, fehlendes Mandatsdatum, ungültige Zeichen, leere Auswahl | verständliche Fehler, keine ungültige Datei |
| X03 | Sonderzeichen, lange Namen, mehrere Termine und fehlerhafte Kontrollsumme | korrektes Escaping, Profilgrenzen, Gruppierung und Negativtest unabhängig vom Generator |
| X04 | Doppelklick, parallele Freigaben und überlappende Auswahl in echten DB-Transaktionen | dieselbe Position maximal einmal exportiert |
| X05 | Abbruch vor Speicherung und Verbindungsabbruch nach Speicherung | Rollback bzw. identischer erneuter Download ohne neuen Lauf |
| X06 | Export erneut laden nach Rechteentzug | Zugriff verweigert, keine IBAN oder XML in Logs und Fehlermeldungen |
| X07 | Omit creditor details, approved bank profile or collection date in turn; compare distinct confirmed fee due and collection dates | Block release on missing or unconfirmed inputs; never substitute a due date or temporary mandate date. With valid inputs use the confirmed collection date in XML |
| E01 | Browser vom Import bis XML-Download, 650 synthetische Mitglieder | Einzelvergleich je Zahler und Gesamtsumme gegen unabhängige Sollwerte, keine Bankanfrage |
| E02 | Backup in isolierte Umgebung zurückspielen | Bestand, Rechte und bereits exportierte Positionen bleiben konsistent |

XSD-Erfolg allein genügt nicht zur Bankfreigabe. Vor Echtbetrieb Bankprofil und Ergebnisse im vorgesehenen Testverfahren bestätigen. Keine echte Einreichung durch Agenten.
