# Referenzanalyse von DFBnet Verein

Am 21.12.2026 zeigte die öffentliche [Demo](https://verein.dfbnet.org/login/99999995) den Testverein „SV Beispiel“, Version 9.5.4 vom 26.11.2026. Nur die Anmeldeseite wurde im Browser gesehen. Keine Innenansicht ist bisher live bestätigt.

## Durchführung in OpenCode

1. Prüfe, ob ein Browserwerkzeug für interaktive Seiten vorhanden ist. Nutze ein frisches, isoliertes Browserprofil. Bei Bedarf kann der Entwickler die Demo im selben kontrollierten Browser selbst anmelden. Keine privaten Browserprofile, persönlichen Logins oder gespeicherten Sitzungen verwenden.
2. Gehe über die [offizielle Demoseite](https://intg-portal.dfbnet.org/de/startseite/dfbnet-verein/start/demoversion) zum Testverein. Dort stehen die öffentlichen Anmeldehinweise. Keine Zugangsdaten in Dateien, Chat oder Terminalhistorie übernehmen. Wenn der Verein abweicht, nicht fortfahren.
3. Navigiere lesend durch sichtbare Menüs. Keine echten Daten eingeben, keine Änderungen speichern, keine Nachrichten senden, keine Läufe auslösen oder Dateien mit Testvereinsdaten herunterladen. Bei fehlendem Browser alternativ lokal anonymisierte Ansichten oder das [Handbuch](https://dfb.atlassian.net/wiki/spaces/VVW/overview) verwenden. Demo und Handbuch können voneinander abweichen.
4. Erfasse pro Weg Datum, Version, tatsächlichen Menüpfad, Felder, Pflichtstatus, Filter, Aktionen, beobachtete Zustandswechsel und Lücken. Keine Personenwerte, Cookies oder Sitzungs-URLs. Bei nicht erreichbaren Schritten ausdrücklich „unbestätigt“ eintragen. Prüfe insbesondere, ob die Demo Funktionen einschränkt. CI greift nie auf die Demo zu.

## Abgleich vor der Entwicklung

Die Zielspalte ist ein Entwurf. Ersetze den Prüfauftrag nach der Untersuchung durch konkrete Beobachtungen. Erhalte abweichende Handbuchangaben separat.

| Bereich | Bisherige Grundlage | In der Demo prüfen | Ziel und Abnahme |
|---|---|---|---|
| Mitgliedersuche | offen | Mehrfachfilter, Status, Sortierung, Rücksprung | Liste mit erhaltenem Filter M01 |
| Mitglied | Exportdokumentation | Reiter, Freifelder, Ein- und Austritt, Sparten | Profil mit Verlauf M02–M03 |
| Familie | Export kennt abweichenden Zahler | Zuordnung, Nichtmitglied als Zahler, Mandatsort | getrennte Beziehungen F01–F02 |
| Beiträge | [Beitragsautomatik](https://dfb.atlassian.net/wiki/spaces/VVW/pages/67175067) beschreibt Beitragsstart und „Gebucht bis“ | Vorschau, Stichtag, ausgeschlossene Fälle | erklärbare Berechnung P01–P02 |
| Lastschrift | offen | Gläubigerdaten, Auswahl, Prüfmöglichkeiten vor Dateiausgabe | nur XML-Download X01–X06 |
| Datenumzug | [Mitgliederexport](https://dfb.atlassian.net/wiki/spaces/VVW/pages/67175001/Mitglieder) und Login-Hinweis | Mein Portal → Administration → Import/Export → Export → Mitglieder, Varianten vergleichen | lokaler Dateiimport I01–I03 |

Weitere entdeckte Module als Kandidaten dokumentieren. Nur bestätigte Anforderungen in den Arbeitsplan aufnehmen.
