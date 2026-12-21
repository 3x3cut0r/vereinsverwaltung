# Technischer Vorschlag für den Projektstart

Modularer Monolith mit unterstützter Django-LTS-Version, PostgreSQL, uv, Django Templates, lokal bereitgestelltem HTMX und eigenem CSS. Docker Compose für den Betrieb. Ein Repo, ein Deployment. Versionswahl bei T01 prüfen und festschreiben. Kein Node-Build erforderlich. Bei zusätzlichen Paketmanagern Dependabot passend ergänzen.

## Abhängigkeiten

- Django-Views prüfen die Sitzung, parsen Formulare und rendern HTML. Geschäftsregeln liegen in separat aufrufbaren Python-Funktionen. Keine Berechnung in Templates oder versteckten Model-Signalen.
- Anwendungsfälle erhalten Akteur, fachliche Eingaben und expliziten Stichtag. Sie prüfen Rechte, kapseln Transaktionen und liefern strukturierte Ergebnisse sowie Fehlercodes. Eine spätere API könnte diese Funktionen verwenden. Heute keine API-Routen oder zusätzlichen Abstraktionsschichten dafür.
- Person, Mitgliedschaft, zeitliche Abteilungszuordnung, Familie, Zahler und Mandat getrennt modellieren. Gleiche IBAN oder Adresse beweist keine Familienbeziehung. Tarifversion und Abrechnungszeitraum nachvollziehbar halten.
- Import in zwei Schritten. Zuerst normalisieren, prüfen und Differenzen zeigen. Danach exakt die geprüfte Eingabe atomar übernehmen. Externe IDs als Text bewahren. Keine Zusammenführung bloß nach Namen. Wiederholte Spalten für Abteilungen und Tarife verlustfrei zuordnen. Unbekannte Zuordnungen melden.
- Beiträge in Eurocent oder Decimal, kein Float. Stichtage in Europe/Berlin. Ein Beitrag gehört zu Mitgliedschaft oder Familienvertrag, Beitragsart und Zeitraum. Separater Zahlerwechsel erzeugt keinen zweiten Beitrag.
- Vorschau ohne Reservierung. Bei Freigabe Rechte und Datenstand erneut prüfen. Pro fachlichem Beitrag eine eindeutige Exportzuordnung in PostgreSQL erzwingen. Parallelaufrufe und überlappende Läufe absichern. Validierung und Speicherung des unveränderlichen XML mit Exportreferenz atomar abschließen. Wiederholter Download liefert dieselben Bytes. Ein Export ist kein Zahlungsnachweis.
- SEPA Core Direct Debit pain.008. Version anhand der Bankvorgaben wählen. Offizielle Schemaquelle, Versionsstand und Prüfsumme dokumentieren. Offline gegen lokales XSD und zusätzliche Profilregeln prüfen. IDs, Anzahl und Summe je Gruppe und Datei prüfen. Nie an eine Bank übertragen.
- Sitzungsanmeldung, CSRF, sparsame Rechte, geschützte Downloads ohne öffentliche URLs, maskierte Kontodaten und minimales Ereignisprotokoll. Verschlüsselte Backups, Wiederherstellung und Löschkonzept einschließlich XML vor Produktivbetrieb testen.

## Bedienung

Startansicht mit Suche, zuletzt relevanten Arbeitsvorgängen und konkreten Prüffällen. Desktop mit kompakter Seitennavigation, mobil mit einklappbarem Menü. Tabellen mit sortierbaren Spalten, sichtbaren Filterchips, Trefferzahl und verständlichem Leerzustand. Beim Zurückkehren Filter und Seite erhalten. Keine Bankdaten in Such-URLs.

Mitgliedsprofil mit Stammdaten, Abteilungen, Familie, Beiträgen und separat geschützten Mandaten. Änderungen mit klaren Feldfehlern und Schutz vor ungespeichertem Verlassen. Exportweg über Auswahl, Vorschau, Prüfung und Download. Zeige Anzahl Personen, Lastschriften, Ausschlüsse und Summe getrennt. Tastaturbedienung, sichtbarer Fokus, Kontraste, Text statt reiner Farbcodes. Formate TT.MM.JJJJ und 1.234,56 €.
