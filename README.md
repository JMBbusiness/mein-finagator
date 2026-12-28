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

## Impressum

- Die Angaben im Impressum pflegt der Verwalter in der App: „Mein Konto“ → „Impressum bearbeiten“. Gespeichert wird in `impressum.json` im Datenordner des Servers, nicht im Repository.
- `public/impressum.html` holt die Angaben über `/konto/impressum` (ohne Anmeldung lesbar). Der feste Text in der Datei ist nur der Stand für den Fall, dass der Dienst nicht antwortet; er entspricht `IMPRESSUM_STD` in `server/konto.py`.
- Die Datenschutzerklärung übernimmt Firma, Anschrift und E-Mail des Verantwortlichen, sobald das Impressum einmal in der App gespeichert wurde.
- In den Textfeldern gilt für die Anrede dieselbe Schreibweise wie überall: `{du-Form|Sie-Form}`.

## Anleitungen zur finanziellen Bildung

- Zweites Feld im Reiter „Wissen“, neben den Urteilen. Der Umschalter „Urteile / Anleitungen“ erscheint erst, wenn mindestens eine Anleitung freigegeben ist.
- `anleitungen.json` (im Datenordner des Servers, sonst die Fassung in `server/`): `{"stufen": [{"nr": 1, "name": "…"}], "anleitungen": [{"id": "a11", "stufe": 1, "nr": "1.1", "titel": "…", "frei": true, "worum": "…", "brauchst": ["…"], "schritte": ["…"], "hinweis": "…", "app": {"text": "…", "ziel": "#akte"}, "stand": "2026-12-28", "freigegeben": true}]}`
- Anrede in den Texten als `{du-Form|Sie-Form}`. Ohne `"freigegeben": true` erscheint eine Anleitung nicht. `"frei": true` macht sie für alle lesbar; von den übrigen bekommen Nichtmitglieder nur Nummer und Titel.
- Die Felder `pruefen` und `quelle` sind Vermerke für die Freigabe und werden nicht ausgeliefert.
- Allgemeine Anleitungen für alle Mitglieder gleich: keine Prüfung des Einzelfalls, keine Geldanlage, keine Anbieter- oder Partnerlinks.
