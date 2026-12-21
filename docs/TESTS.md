# Testvertrag

Jedes ausgelieferte Verhalten erhält automatisierte Tests einschließlich Fehlerpfaden. Diese Liste ist die Mindestabnahme. Ergänze bei jedem neuen Feld, Filter, Recht, Fehler und bei jeder Änderung passende Tests. Dokumentiere je ID die tatsächlichen Testnamen. Keine Testausführung gegen DFBnet, Bank, Produktivsystem oder reale Mitgliederdaten.

## Prüfungen ab T01

Lokale und GitHub-Actions-Prüfungen mit identischen Befehlen über Make-Targets für Lint, Typprüfung, Migrationen, Unit-, PostgreSQL-Integrations- und Playwright-Tests sowie einen Gesamtcheck. pytest, pytest-django und Branch-Coverage mit Bericht fehlender Zweige. Ziel für Beitragsrechnung, Freigabe und XML sind 100 % Anweisungs- und Zweigabdeckung. Zusätzlich fachliche Assertions gegen unabhängige Erwartungswerte. Tests mit fester Uhr, isolierter Datenbank und synthetischen Daten. CI auf Push und Pull Requests einschließlich Dependabot ohne Produktionssecrets. Keine externen Zugriffe während der Fachtests.

| ID | Szenario | Erwartung |
|---|---|---|
| A01 | Leere DB, Upgrade ab vorheriger Migration, Container-Neustart | Start erfolgreich, Daten erhalten, keine ausstehenden Modelländerungen |
| A02 | Gast, Leserecht, Bearbeitung, Exportrecht je Ansicht und Direktaufruf, fremde ID, fehlendes CSRF | Matrix serverseitig durchgesetzt, keine unberechtigten Downloads oder Datenlecks |
| U01 | Browser 390 und 1440 px, Tastatur, Leerliste, Fehler, Erfolg, Zurück | sichtbarer Fokus, verständliche Fehler, Filter erhalten, zentrale Aktion erreichbar |
| M01 | 650 Datensätze, Umlaute, gleiche Namen, Sortierung und Seitenwechsel | stabile Reihenfolge und Treffer, keine Auslassungen |
| M02 | Mitglied aufnehmen, doppelte Nummer, parallele Änderung | eindeutige Nummer, Konflikt sichtbar, keine verlorene Änderung |
| M03 | Zwei Sparten, eine verlassen, später Vereinsaustritt | korrekter Bestand je Stichtag, Verlauf bleibt, keine doppelten Grundbeiträge |
| F01 | Vier Personen im gültigen Familienvertrag, zwei Sparten | ein Grundbeitrag 100 €, alle vier einzeln auffindbar |
| F02 | Externer Zahler, identische IBAN bei zwei Verträgen, Mandatswechsel | keine automatische Zusammenführung, nur gültiges Mandat nutzbar |
| B01 | Jeden Tarif am 30.06. und 01.07. anlegen | Beträge gemäß beiden Spalten in REGELN.md |
| B02 | 15.04., 16.04., 01.07. und Jahreswechsel | Jahreslauf, offener Einzugstermin und sofortige Fälligkeit unterscheidbar |
| B03 | 18. und 65. Geburtstag, Schaltjahr, letztes Familienkind | unklare Übergänge zur Prüfung, bestätigte Regeln mit Vorher- und Nachherwert testen |
| B04 | Erlass, Stundung, Ermäßigung und Ehrenstatus | korrekte Gültigkeit, keine Null-Lastschrift, kein Fortwirken nach Ablauf |
| B05 | Tarifänderung zum Jahreswechsel | alte Vorschau reproduzierbar, neuer Zeitraum verwendet richtige Version |
| I01 | Führende Nullen, Freifelder, zwei Abteilungen, abweichender Zahler | vollständige und nachvollziehbare Zuordnung |
| I02 | Defekte Zeile, unbekannte Referenz, geänderte Datei nach Prüfung | präziser Fehler, keine Teilimporte |
| I03 | Identischer Import zweimal, Altbestand bereits abgerechnet | keine Dubletten oder erneuten Beiträge für dieselbe Periode |
| P01 | Familie 100 €, Aktiv 70 €, Kind ab Juli 15 €, Ehrenmitglied 0 €, getrennte Verträge und gültige Mandate | über alle ausgewählten Fälligkeiten 185 €, drei Lastschriften, keine Schreiboperation |
| P02 | Mandat nach Vorschau widerrufen | Freigabe blockiert, erneute Prüfung verlangt |
| X01 | Freigegebener synthetischer Referenzfall | Namespace, Gläubiger, Mandat, Datum, IDs, Betrag, Gruppensummen und XSD korrekt |
| X02 | Ungültige IBAN, fehlendes Mandatsdatum, ungültige Zeichen, leere Auswahl | verständliche Fehler, keine ungültige Datei |
| X03 | Sonderzeichen, lange Namen, mehrere Termine und fehlerhafte Kontrollsumme | korrektes Escaping, Profilgrenzen, Gruppierung und Negativtest unabhängig vom Generator |
| X04 | Doppelklick, parallele Freigaben und überlappende Auswahl in echten DB-Transaktionen | dieselbe Position maximal einmal exportiert |
| X05 | Abbruch vor Speicherung und Verbindungsabbruch nach Speicherung | Rollback bzw. identischer erneuter Download ohne neuen Lauf |
| X06 | Export erneut laden nach Rechteentzug | Zugriff verweigert, keine IBAN oder XML in Logs und Fehlermeldungen |
| E01 | Browser vom Import bis XML-Download, 650 synthetische Mitglieder | Einzelvergleich je Zahler und Gesamtsumme gegen unabhängige Sollwerte, keine Bankanfrage |
| E02 | Backup in isolierte Umgebung zurückspielen | Bestand, Rechte und bereits exportierte Positionen bleiben konsistent |

XSD-Erfolg allein genügt nicht zur Bankfreigabe. Vor Echtbetrieb Bankprofil und Ergebnisse im vorgesehenen Testverfahren bestätigen. Keine echte Einreichung durch Agenten.
