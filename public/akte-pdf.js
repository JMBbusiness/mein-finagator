/* Gesamtakte als PDF: Deckblatt, je Fall Beteiligte, Beträge, Abgleich, Zahlungen, Verlauf und eigene Schreiben,
   danach das Anlagenverzeichnis und alle abgelegten Belege. Läuft vollständig im Browser (pdf-lib), nichts geht an einen Dienst.
   Aufruf: aktePdf({person:{name, zeilen:[]}, stand:'TT.MM.JJJJ', faelle:[{f, kurz, schritt, hinweise:[]}], lade: async id => Uint8Array, fortschritt: text => {}}) */
window.aktePdf = async function (d) {
  const { PDFDocument, StandardFonts, rgb } = PDFLib;
  const W = 595.28, H = 841.89, L = 56, B = W - 112, UNTEN = 62;
  const NAVY = rgb(0, 0.078, 0.247), GOLD = rgb(0.784, 0.588, 0.239), GRAU = rgb(0.36, 0.4, 0.47), LINIE = rgb(0.82, 0.85, 0.9), HELL = rgb(0.955, 0.965, 0.98);
  const de = iso => { if (!iso) return ''; const [j, m, t] = iso.split('-'); return t + '.' + m + '.' + j; };
  const euro = c => (c / 100).toLocaleString('de-DE', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' EUR';
  const ART = { nachweis: 'Nachweis', rechnung: 'Rechnung', eingang: 'Eingang', gericht: 'Eingang (Gericht / GV)', zahlung: 'Zahlung', erstattung: 'Erstattung erhalten', ausgang: 'Ausgang' };
  const ERG = { erledigt: 'erledigt wie verlangt', teilweise: 'teilweise erledigt', abgelehnt: 'abgelehnt', rueckfrage: 'Rückfrage der Gegenseite', bestaetigt: 'Eingang bestätigt, Entscheidung steht aus' };
  const fort = t => { if (d.fortschritt) d.fortschritt(t); };

  // --- Anlagen einsammeln (zeitlich je Fall, Belege zu Einträgen mit deren Datum) und einmal laden
  const anlagen = [];
  d.faelle.forEach(({ f }) => {
    const teil = f.dateien.map(da => {
      const e = f.eintraege.find(x => x.beleg === da.id) || f.eintraege.find(x => x.id === da.eintrag), b = f.briefe.find(x => x.id === da.brief);
      const datum = e ? e.datum : b ? b.verschickt : '';
      const was = e ? (e.art === 'zahlung' ? 'Zahlungsbeleg' + (e.betrag ? ' über ' + euro(e.betrag) : '') : (e.titel || ART[e.art])) + (e.von && e.art !== 'zahlung' ? ', ' + e.von : '') : da.name;
      return { da, f, datum, was };
    }).sort((a, b) => (a.datum || '9999').localeCompare(b.datum || '9999') || a.da.id - b.da.id);
    anlagen.push(...teil);
  });
  for (let i = 0; i < anlagen.length; i++) {
    const a = anlagen[i]; a.nr = 'A' + (i + 1); fort('Anlage ' + (i + 1) + ' von ' + anlagen.length + ' wird geladen …');
    try {
      a.bytes = await d.lade(a.da.id);
      if (a.da.typ === 'application/pdf') { a.pdf = await PDFDocument.load(a.bytes, { ignoreEncryption: true }); a.seiten = a.pdf.getPageCount(); } else a.seiten = 1;
    } catch (e) { a.fehlt = true; a.seiten = 1; a.pdf = null; }
  }
  const nrZu = (f, eintrag, brief) => { const e = eintrag ? f.eintraege.find(x => x.id === eintrag) : null; return anlagen.filter(a => a.f === f && ((e && (a.da.id === e.beleg || a.da.eintrag === eintrag)) || (brief && a.da.brief === brief))).map(a => a.nr).join(', '); };

  async function baue(ersteAnlagenseite) {
    const doc = await PDFDocument.create();
    doc.setTitle('Akte ' + d.faelle.map(x => x.f.titel).join(' / ')); doc.setAuthor(d.person.name || ''); doc.setCreator('FinaGator'); doc.setLanguage('de-DE');
    const F = await doc.embedFont(StandardFonts.Helvetica), FB = await doc.embedFont(StandardFonts.HelveticaBold);
    const zeichen = new Set(F.getCharacterSet());
    const rein = s => Array.from(String(s === null || s === undefined ? '' : s).replace(/\t/g, ' ').replace(/[‐‑]/g, '-').replace(/→/g, '->'))
      .map(c => c === '\n' || zeichen.has(c.codePointAt(0)) ? c : '?').join('');
    let seite, y; const eigene = [];
    const neu = () => { seite = doc.addPage([W, H]); eigene.push(seite); y = H - 64; };
    const platz = h => { if (y - h < UNTEN) neu(); };
    const umbruch = (text, font, gr, breite) => {
      const aus = [];
      rein(text).split('\n').forEach(abs => {
        let z = '';
        abs.split(' ').forEach(wort => {
          while (font.widthOfTextAtSize(wort, gr) > breite) {           // überlange Wörter (Aktenzeichen, Verwendungszweck) hart teilen
            let n = wort.length; while (n > 1 && font.widthOfTextAtSize(wort.slice(0, n), gr) > breite) n--;
            if (z) { aus.push(z); z = ''; } aus.push(wort.slice(0, n)); wort = wort.slice(n);
          }
          const probe = z ? z + ' ' + wort : wort;
          if (font.widthOfTextAtSize(probe, gr) > breite) { aus.push(z); z = wort; } else z = probe;
        });
        aus.push(z);
      });
      return aus;
    };
    const text = (t, o = {}) => {
      const font = o.fett ? FB : F, gr = o.gr || 10, x = L + (o.einzug || 0), zh = gr * 1.42;
      umbruch(t, font, gr, B - (o.einzug || 0)).forEach(z => { platz(zh); seite.drawText(z, { x, y: y - gr, size: gr, font, color: o.farbe || rgb(0.1, 0.12, 0.16) }); y -= zh; });
      y -= o.nach === undefined ? 5 : o.nach;
    };
    const kopf = (t, gr = 12.5) => { platz(46); y -= 8; seite.drawText(rein(t), { x: L, y: y - gr, size: gr, font: FB, color: NAVY }); y -= gr + 5; seite.drawRectangle({ x: L, y, width: 34, height: 1.6, color: GOLD }); y -= 9; };
    const tabelle = (spalten, zeilen, leer) => {
      const gr = 8.6, zh = gr * 1.36, pad = 4, gesamt = spalten.reduce((s, c) => s + c.w, 0), br = spalten.map(c => c.w / gesamt * B);
      const kopfzeile = () => { platz(18 + zh * 2); seite.drawRectangle({ x: L, y: y - 16, width: B, height: 16, color: HELL }); let x = L;
        spalten.forEach((c, i) => { seite.drawText(rein(c.t), { x: x + pad, y: y - 11.5, size: 8, font: FB, color: NAVY }); x += br[i]; }); y -= 16; };
      kopfzeile();
      if (!zeilen.length) { y -= 4; text(leer || 'Keine Einträge.', { gr: 9, farbe: GRAU }); return; }
      zeilen.forEach(zeile => {
        const zellen = zeile.map((z, i) => umbruch(z, F, gr, br[i] - 2 * pad)), hoehe = Math.max(...zellen.map(z => z.length)) * zh + 7;
        if (y - hoehe < UNTEN) { neu(); kopfzeile(); }
        let x = L;
        zellen.forEach((zs, i) => { zs.forEach((z, j) => seite.drawText(z, { x: x + pad, y: y - 4 - gr - j * zh, size: gr, font: F, color: rgb(0.1, 0.12, 0.16) })); x += br[i]; });
        y -= hoehe; seite.drawLine({ start: { x: L, y }, end: { x: L + B, y }, thickness: 0.5, color: LINIE });
      });
      y -= 10;
    };

    // --- Deckblatt
    neu();
    seite.drawRectangle({ x: 0, y: H - 14, width: W, height: 14, color: NAVY }); seite.drawRectangle({ x: 0, y: H - 17, width: W, height: 3, color: GOLD });
    y = H - 150; text('AKTE', { fett: true, gr: 11, farbe: GOLD, nach: 6 });
    d.faelle.forEach(x => text((d.faelle.length > 1 ? 'Fall ' + x.f.nr + ': ' : '') + x.f.titel, { fett: true, gr: d.faelle.length > 1 ? 17 : 22, farbe: NAVY, nach: 4 }));
    y -= 14; text('Zusammengestellt von', { gr: 9, farbe: GRAU, nach: 2 });
    text([d.person.name].concat(d.person.zeilen || []).filter(Boolean).join('\n') || '[Name]', { gr: 11, nach: 14 });
    text('Stand', { gr: 9, farbe: GRAU, nach: 2 }); text(d.stand, { gr: 11, nach: 14 });
    text('Umfang', { gr: 9, farbe: GRAU, nach: 2 });
    const nE = d.faelle.reduce((s, x) => s + x.f.eintraege.length + x.f.briefe.length, 0);
    text((d.faelle.length === 1 ? '1 Fall' : d.faelle.length + ' Fälle') + ', ' + nE + (nE === 1 ? ' Eintrag' : ' Einträge') + ' im Verlauf, ' + (anlagen.length === 1 ? '1 Anlage' : anlagen.length + ' Anlagen'), { gr: 11, nach: 22 });
    const hinw = 'Diese Akte hat die oben genannte Person selbst zusammengestellt. Die Angaben stammen aus ihren eigenen Eintragungen und aus den beigefügten Belegen. Die Akte enthält keine rechtliche Bewertung. Hinweise auf Unstimmigkeiten sind ein rein maschineller Vergleich der eingetragenen Angaben.';
    const hz = umbruch(hinw, F, 9.5, B - 24); seite.drawRectangle({ x: L, y: y - hz.length * 13.5 - 16, width: B, height: hz.length * 13.5 + 16, color: HELL });
    seite.drawRectangle({ x: L, y: y - hz.length * 13.5 - 16, width: 3, height: hz.length * 13.5 + 16, color: GOLD });
    hz.forEach((z, i) => seite.drawText(z, { x: L + 14, y: y - 18 - i * 13.5, size: 9.5, font: F, color: GRAU }));
    y -= hz.length * 13.5 + 34;
    if (d.faelle.length > 1) {                           // alle Fälle nebeneinander: welches Zeichen, was verlangt, was gezahlt
      kopf('Die Fälle im Überblick');
      tabelle([{ t: 'Fall', w: 30 }, { t: 'Aktenzeichen', w: 25 }, { t: 'Zuletzt verlangt', w: 15 }, { t: 'Gezahlt', w: 13 }, { t: 'Stand', w: 17 }], d.faelle.map(({ f, kurz }) => {
        const gef = f.eintraege.filter(e => (e.art === 'eingang' || e.art === 'gericht') && e.betrag).slice(-1)[0], zahl = f.eintraege.filter(e => e.art === 'zahlung');
        return ['Fall ' + f.nr + ': ' + f.titel, f.beteiligte.filter(b => b.az).map(b => b.az + (b.name ? ' (' + b.name + ')' : '')).join('\n'), gef ? euro(gef.betrag) + '\nam ' + de(gef.datum) : '-', euro(zahl.reduce((x, e) => x + (e.betrag || 0), 0)) + (zahl.length ? '\nzuletzt ' + de(zahl[zahl.length - 1].datum) : ''), kurz]; }));
    }

    // --- je Fall
    d.faelle.forEach(({ f, kurz, schritt, hinweise }) => {
      neu();
      text((f.bereich === 'inkasso' ? 'INKASSO' : 'SCHUFA') + ' · Fall ' + f.nr, { fett: true, gr: 9, farbe: GOLD, nach: 3 });
      text(f.titel, { fett: true, gr: 17, farbe: NAVY, nach: 4 });
      text('Stand: ' + kurz + (schritt ? ' · Nächster Schritt laut Akte: ' + schritt : '') + (f.gegenueber ? ' · Gegenseite: ' + f.gegenueber : ''), { gr: 9.5, farbe: GRAU, nach: 6 });

      kopf('Beteiligte und Aktenzeichen');
      tabelle([{ t: 'Rolle', w: 22 }, { t: 'Name', w: 43 }, { t: 'Aktenzeichen', w: 35 }], f.beteiligte.map(b => [b.rolle, b.name, b.az]), 'Keine Beteiligten eingetragen.');

      const zahlungen = f.eintraege.filter(e => e.art === 'zahlung'), summe = zahlungen.reduce((s, e) => s + (e.betrag || 0), 0);
      const gefordert = f.eintraege.filter(e => e.art !== 'zahlung' && e.art !== 'erstattung' && e.art !== 'ausgang' && e.betrag).slice(-1)[0];
      kopf('Beträge');
      tabelle([{ t: 'Angabe', w: 45 }, { t: 'Betrag', w: 20 }, { t: 'Quelle', w: 35 }], [
        ['Hauptforderung', f.forderung ? euro(f.forderung) : 'nicht eingetragen', 'Eintragung im Fall'],
        ['Zuletzt verlangter Gesamtbetrag', gefordert ? euro(gefordert.betrag) : 'nicht eingetragen', gefordert ? 'Schreiben vom ' + de(gefordert.datum) + (gefordert.von ? ', ' + gefordert.von : '') : ''],
        ['Summe der eingetragenen Zahlungen', euro(summe), zahlungen.length === 1 ? '1 Zahlung' : zahlungen.length + ' Zahlungen']]);

      if (hinweise.length) {
        kopf('Unstimmigkeiten in den Unterlagen');
        hinweise.forEach(h => text('• ' + h, { gr: 9.5, nach: 3 }));
        text('Maschineller Vergleich der eingetragenen Angaben (Aktenzeichen, Rechnungsnummern, Beträge, Daten), ohne Bewertung.', { gr: 8.5, farbe: GRAU, nach: 6 });
      }

      kopf('Zahlungen');
      tabelle([{ t: 'Datum', w: 12 }, { t: 'Betrag', w: 13 }, { t: 'Gezahlt von / Konto', w: 22 }, { t: 'An', w: 17 }, { t: 'Verwendungszweck / Aktenzeichen', w: 28 }, { t: 'Anlage', w: 8 }],
        zahlungen.map(e => [de(e.datum), euro(e.betrag || 0), [e.von, e.konto].filter(Boolean).join('\n'), e.an, [e.zweck, e.rechnung ? 'Rechnung: ' + e.rechnung : '', e.az ? 'Az.: ' + e.az : ''].filter(Boolean).join('\n'), nrZu(f, e.id, 0) || 'ohne Beleg']),
        'Keine Zahlungen eingetragen.');

      const verlauf = [];
      f.briefe.forEach(b => {
        verlauf.push([b.verschickt, [de(b.verschickt), 'Ausgang', b.empfaenger, (b.kurz || b.titel).replace(/^S\d /, '') + (b.art ? ' (' + b.art + ')' : '') + '\nAntwort erbeten bis ' + de(b.frist) + '. Wortlaut siehe unten.', nrZu(f, 0, b.id)]]);
        if (b.antwort_am || b.ergebnis) verlauf.push([b.antwort_am || b.frist, [de(b.antwort_am) || 'ohne Datum', 'Antwort', b.empfaenger, 'Ergebnis laut Eintragung: ' + (ERG[b.ergebnis] || 'noch offen'), '']]);
      });
      f.eintraege.forEach(e => { const zb = e.art === 'nachweis' && e.zu_brief > 0 ? f.briefe.find(b => b.id === e.zu_brief) : null; verlauf.push([zb ? zb.verschickt + '~' : e.datum, [de(e.datum), zb ? 'Einlieferung' : ART[e.art], e.art === 'zahlung' ? (e.von || '') : e.art === 'ausgang' ? 'an ' + (e.an || '') : (e.von || ''),
        [e.art === 'zahlung' ? (e.zahlart === 'rate' ? 'Ratenzahlung' : e.zahlart === 'teil' ? 'Teilzahlung' : 'Zahlung') + ' über ' + euro(e.betrag || 0) + (e.an ? ' an ' + e.an : '') : e.art === 'erstattung' ? 'Erstattung über ' + euro(e.betrag || 0) + ' erhalten' : zb ? 'Einlieferungsbeleg zum Brief vom ' + de(zb.verschickt) + ' an ' + zb.empfaenger + (e.titel ? '\n' + e.titel : '') : e.titel, e.az ? 'Az.: ' + e.az : '', e.rechnung ? 'Rechnung: ' + e.rechnung : '', e.haupt ? 'Hauptforderung: ' + euro(e.haupt) : '', e.art !== 'zahlung' && e.art !== 'erstattung' && e.betrag ? 'Verlangter Betrag: ' + euro(e.betrag) : '', e.bezug_datum ? 'Beruft sich auf: ' + (e.bezug || 'Schriftstück') + ' vom ' + de(e.bezug_datum) : '',
          e.frist ? 'Frist oder Termin: ' + de(e.frist) + (e.erledigt ? ' (als erledigt markiert)' : '') : ''].filter(Boolean).join('\n'), nrZu(f, e.id, 0)]]); });
      verlauf.sort((a, b) => a[0].localeCompare(b[0]));
      kopf('Verlauf');
      tabelle([{ t: 'Datum', w: 12 }, { t: 'Art', w: 14 }, { t: 'Wer', w: 21 }, { t: 'Inhalt', w: 45 }, { t: 'Anlage', w: 8 }], verlauf.map(v => v[1]), 'Noch keine Einträge.');

      if (f.notiz) { kopf('Notiz'); text(f.notiz, { gr: 10 }); }
      f.briefe.filter(b => b.text).forEach((b, i) => {
        if (!i) { neu(); kopf('Eigene Schreiben im Wortlaut'); }
        platz(90); text('Schreiben vom ' + de(b.verschickt) + ': ' + (b.kurz || b.titel).replace(/^S\d /, ''), { fett: true, gr: 10, nach: 6 });
        b.text.split('\n\n').forEach(a => text(a, { gr: 9.5, einzug: 10, nach: 6 })); y -= 10;
      });
    });

    // --- Anlagenverzeichnis und Anlagen
    neu(); const start = eigene.length; kopf('Anlagenverzeichnis', 15);
    let s = ersteAnlagenseite;
    tabelle([{ t: 'Nr.', w: 8 }, { t: 'Bezeichnung', w: 44 }, { t: 'Datum', w: 13 }, { t: 'Fall', w: 25 }, { t: 'ab Seite', w: 10 }],
      anlagen.map(a => { const z = [a.nr, a.was + (a.was !== a.da.name ? '\nDatei: ' + a.da.name : ''), de(a.datum), 'Fall ' + a.f.nr, String(s)]; s += a.seiten; return z; }), 'Zu dieser Akte sind keine Belege abgelegt.');
    void start;
    const eigeneSeiten = eigene.length;
    for (const a of anlagen) {
      let erste;
      if (a.pdf) { const kopien = await doc.copyPages(a.pdf, a.pdf.getPageIndices()); kopien.forEach(k => doc.addPage(k)); erste = kopien[0]; }
      else {
        erste = doc.addPage([W, H]);
        if (a.fehlt) erste.drawText(rein('Diese Anlage ließ sich nicht einfügen. Sie liegt gesondert bei: ' + a.da.name), { x: L, y: H - 120, size: 10, font: F, color: GRAU, maxWidth: B });
        else {
          const bild = a.da.typ === 'image/png' ? await doc.embedPng(a.bytes) : await doc.embedJpg(a.bytes);
          const m = Math.min((W - 60) / bild.width, (H - 110) / bild.height, 1.6), bw = bild.width * m, bh = bild.height * m;
          erste.drawImage(bild, { x: (W - bw) / 2, y: H - 62 - bh, width: bw, height: bh });
        }
      }
      // Stempel auf der ersten Seite der Anlage
      const { width: pw, height: ph } = erste.getSize(), marke = rein('Anlage ' + a.nr), mb = FB.widthOfTextAtSize(marke, 10) + 16;
      erste.drawRectangle({ x: pw - mb - 18, y: ph - 36, width: mb, height: 20, color: rgb(1, 1, 1), borderColor: NAVY, borderWidth: 1 });
      erste.drawText(marke, { x: pw - mb - 10, y: ph - 30, size: 10, font: FB, color: NAVY });
    }
    // Fußzeile mit Seitenzahl auf allen Seiten
    // Eigene Seiten: zwei Zeilen (wer die Akte zusammengestellt hat, Mitgliedschaft, Hinweis, Seitenzahl). Seiten der Anlagen: nur die Seitenzahl, damit nichts überdeckt wird.
    const alle = doc.getPages(), wer = rein('Akte von ' + (d.person.name || '') + ', selbst zusammengestellt mit mein.finagator.com');
    const zusatz = (d.person.mitglied ? 'Mitglied im Verein FinaGator' + (d.person.mitglied_nr ? ', Nr. ' + d.person.mitglied_nr : '') + ' · ' : '') + 'Keine Rechtsberatung, keine Vertretung · ';
    alle.forEach((p, i) => { const { width: pw } = p.getSize(), nr = 'Seite ' + (i + 1) + ' von ' + alle.length;
      if (i < eigeneSeiten){ p.drawText(wer, { x: L, y: 38, size: 8, font: F, color: GRAU }); p.drawText(rein(zusatz + nr), { x: L, y: 27, size: 8, font: F, color: GRAU }); }
      else p.drawText(nr, { x: pw - L - F.widthOfTextAtSize(nr, 8), y: 30, size: 8, font: F, color: GRAU }); });
    return { doc, eigeneSeiten };
  }

  fort('Die Akte wird zusammengestellt …');
  const probe = await baue(1);                          // erster Durchlauf nur, um die Zahl der eigenen Seiten zu kennen
  const fertig = await baue(probe.eigeneSeiten + 1);
  return await fertig.doc.save();
};

/* Eine E-Mail als PDF-Blatt: Kopfzeilen, Text, Liste der Anhänge. So liegt sie wie jeder andere Beleg in der Akte. */
window.mailPdf = async function (post) {
  const { PDFDocument, StandardFonts, rgb } = PDFLib, doc = await PDFDocument.create(), F = await doc.embedFont(StandardFonts.Helvetica), FB = await doc.embedFont(StandardFonts.HelveticaBold);
  const W = 595.28, H = 841.89, L = 56, B = W - 112, zeichen = new Set(F.getCharacterSet());
  const rein = t => Array.from(String(t || '').replace(/\t/g, ' ').replace(/[‐‑]/g, '-')).map(c => c === '\n' || zeichen.has(c.codePointAt(0)) ? c : '?').join('');
  let seite = doc.addPage([W, H]), y = H - 60;
  const zeile = (t, font, gr, farbe) => { if (y < 60){ seite = doc.addPage([W, H]); y = H - 60; } seite.drawText(t, { x: L, y: y - gr, size: gr, font, color: farbe || rgb(0.1, 0.12, 0.16) }); y -= gr * 1.42; };
  const absatz = (text, font, gr, farbe) => rein(text).split('\n').forEach(abs => { let z = '';
    abs.split(' ').forEach(wort => { while (font.widthOfTextAtSize(wort, gr) > B){ let n = wort.length; while (n > 1 && font.widthOfTextAtSize(wort.slice(0, n), gr) > B) n--; if (z){ zeile(z, font, gr, farbe); z = ''; } zeile(wort.slice(0, n), font, gr, farbe); wort = wort.slice(n); }
      const probe = z ? z + ' ' + wort : wort; if (font.widthOfTextAtSize(probe, gr) > B){ zeile(z, font, gr, farbe); z = wort; } else z = probe; });
    zeile(z, font, gr, farbe); });
  absatz(post.dokument ? 'Word-Dokument' : 'E-Mail', FB, 9, rgb(0.784, 0.588, 0.239)); absatz(post.betreff || '(ohne Betreff)', FB, 14, rgb(0, 0.078, 0.247)); y -= 6;
  if (!post.dokument) [['Von', post.von], ['An', post.an], ['Datum', post.datum ? post.datum.split('-').reverse().join('.') : '']].forEach(([a, b]) => absatz(a + ': ' + (b || ''), F, 9.5, rgb(0.36, 0.4, 0.47)));
  else absatz('Text aus der Word-Datei, ohne Briefkopf, Unterschrift und Gestaltung.', F, 9.5, rgb(0.36, 0.4, 0.47));
  if ((post.anhaenge || []).length) absatz('Anhänge (nicht mit abgelegt): ' + post.anhaenge.join(', '), F, 9.5, rgb(0.36, 0.4, 0.47));
  y -= 10; absatz(post.text || '(kein Text)', F, 10);
  return await doc.save();
};
