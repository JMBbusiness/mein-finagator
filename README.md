# mein-finagator

Web-App für mein.finagator.com.

- `public/` – wird vom Server ausgeliefert (nur statische Dateien).
- Der Server holt den Stand des Zweigs `main` jede Minute ab.
- Keine Passwörter, Schlüssel oder personenbezogenen Daten in dieses Repository.

## Sprache (verbindlich)

- Das Wort „man“ kommt in der App nirgends vor: nicht in Texten, Anleitungen, Briefen, E-Mails oder Hinweisen.
- Der Nutzer wird immer direkt angesprochen, nach der hinterlegten Anrede: im Code über `an('{du-Form|Sie-Form}')`.
- Auch unpersönliche Umschreibungen („wer … will, der …“, reine Infinitive in Anleitungen) werden durch die direkte Anrede ersetzt.
- Auch Meldungen und Hinweise sprechen direkt an: „{Trag|Tragen Sie} bitte das Datum ein.“ statt „Bitte das Datum eintragen.“ Ausgenommen sind nur Beschriftungen von Knöpfen, Reitern und Feldern.
- Feste Texte im HTML bekommen `data-t="…{du|Sie}…"`. Vor der Anmeldung und ohne gemerkte Anrede gilt die Sie-Form.
- Vor jedem Commit prüfen: `grep -rniw "man" public server` darf außer in `pdf-lib.min.js` nichts finden.
- Das Wort „wohnhaft“ wird in Briefen nicht verwendet. Stattdessen: „Anschrift: …“. Prüfen: `grep -rni "wohnhaft" public server`

## Vereinsbausteine und Hinweise auf den Verein

- `bausteine.json` (im Datenordner des Servers, wie `wissen.json`; die Fassung in `server/` ist leer) enthält die Absätze, die der Verein für Briefe freigibt:
  `{"bausteine": [{"id": "kurz_ohne_leerzeichen", "titel": "Überschrift", "thema": "<Themen-ID aus wissen.json>", "briefe": ["S3"], "text": "Absatz für den Brief.", "freigegeben": true}]}`
- `id`: höchstens 24 Zeichen, nur Kleinbuchstaben, Ziffern und `_`. Ohne `"freigegeben": true` erscheint ein Baustein nicht.
- Zuordnung nur über das Thema oder die Art des Briefs (`briefe`: Anfang der Kurzbezeichnung, z. B. `S3` oder `Erinnerung`), nie über den Inhalt eines Falls. Alle Mitglieder bekommen dieselbe Sammlung.
- Mitglieder haken die Bausteine im Brief an. Alle anderen sehen nur die Überschriften mit Schloss; den Text liefert der Server ihnen nicht aus.
- Hinweise auf den Verein erscheinen nur, wenn zum Thema wirklich Urteile oder Bausteine vorliegen. „Später“ blendet einen Hinweis für 14 Tage aus (im Browser gemerkt).
