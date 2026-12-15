# mein-finagator

Web-App für mein.finagator.com.

- `public/` – wird vom Server ausgeliefert (nur statische Dateien).
- Der Server holt den Stand des Zweigs `main` jede Minute ab.
- Keine Passwörter, Schlüssel oder personenbezogenen Daten in dieses Repository.

## Sprache (verbindlich)

- Das Wort „man“ kommt in der App nirgends vor: nicht in Texten, Anleitungen, Briefen, E-Mails oder Hinweisen.
- Der Nutzer wird immer direkt angesprochen, nach der hinterlegten Anrede: im Code über `an('{du-Form|Sie-Form}')`.
- Auch unpersönliche Umschreibungen („wer … will, der …“, reine Infinitive in Anleitungen) werden durch die direkte Anrede ersetzt.
- Vor jedem Commit prüfen: `grep -rniw "man" public server` darf außer in `pdf-lib.min.js` nichts finden.
