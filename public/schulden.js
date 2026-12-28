/* Schuldenübersicht: alle Schulden auf einem Blatt, die Raten je Monat, ein Vergleichsangebot mit gleicher Quote für alle,
   die Gläubigerliste als PDF und je Gläubiger der Brief. Beträge in Cent. Gerechnet wird nur im Browser. */
(function (welt) {
  // Verteilt eine Summe nach Gewicht auf den Cent genau; niemand bekommt mehr als seinen offenen Betrag
  function verteile(summe, gewichte) {
    const g = gewichte.reduce((a, b) => a + b, 0); if (!g || summe <= 0) return gewichte.map(() => 0);
    const s = Math.min(summe, g), roh = gewichte.map(x => s * x / g), aus = roh.map(Math.floor); let rest = s - aus.reduce((a, b) => a + b, 0);
    roh.map((x, i) => [x - Math.floor(x), i]).sort((a, b) => b[0] - a[0] || a[1] - b[1]).forEach(([, i]) => { if (rest > 0) { aus[i]++; rest--; } });
    return aus;
  }
  // Raten alle vier Wochen: 13 im Jahr
  const jeMonat = (rate, rhythmus) => rate ? (rhythmus === '4w' ? Math.round(rate * 13 / 12) : rate) : 0;
  // Haushalt: jeder Posten auf den Monat umgerechnet
  const TEILE = {monat: 1, '4w': 12 / 13, quartal: 3, halbjahr: 6, jahr: 12}, imMonat = x => Math.round((x.betrag || 0) / (TEILE[x.r] || 1));
  function haushalt(h, raten) { const ein = (h.ein || []).reduce((a, x) => a + imMonat(x), 0), aus = (h.aus || []).reduce((a, x) => a + imMonat(x), 0); return {ein, aus, frei: ein - aus, bleibt: ein - aus - raten}; }
  const H_EIN = ['Gehalt oder Lohn (netto)', 'Weiteres Einkommen', 'Rente', 'Bürgergeld, Wohngeld und andere Leistungen', 'Kindergeld', 'Unterhalt'], H_AUS = ['Miete mit Nebenkosten', 'Strom und Heizung', 'Lebensmittel und Haushalt', 'Telefon, Internet, Rundfunkbeitrag', 'Versicherungen', 'Auto, Bus und Bahn', 'Kinder und Unterhalt', 'Kleidung, Gesundheit, Freizeit', 'Rücklage für Unerwartetes'];
  /* zeilen: [{offen}], a: {art: 'einmal'|'raten', summe, rate, monate} -> Angebot je Zeile, Quote, Laufzeit.
     Raten: je Gläubiger gleiche Raten, der Rest steckt in der letzten. */
  function rechne(offene, a) {
    const gesamt = offene.reduce((x, y) => x + y, 0), raten = a.art === 'raten', topf = raten ? (a.rate || 0) * (a.monate || 0) : (a.summe || 0);
    if (!gesamt || !topf) return null;
    const summe = Math.min(topf, gesamt), betraege = verteile(summe, offene), monate = raten ? Math.min(a.monate, Math.ceil(summe / a.rate)) : 0;
    return {art: a.art, gesamt, summe, quote: summe / gesamt, voll: summe === gesamt, monate, erlass: gesamt - summe,
      je: betraege.map(b => { if (!raten) return {betrag: b}; const rate = Math.floor(b / monate); return {betrag: b, rate, letzte: b - rate * (monate - 1)}; })};
  }
  const prozent = q => (q * 100).toLocaleString('de-DE', {minimumFractionDigits: 1, maximumFractionDigits: 1}) + ' %';

  // ---- PDF: Gläubigerliste und Briefe
  async function pdf(P) {
    const {PDFDocument, StandardFonts, rgb} = welt.PDFLib, doc = await PDFDocument.create(), F = await doc.embedFont(StandardFonts.Helvetica), FB = await doc.embedFont(StandardFonts.HelveticaBold);
    const W = 595.28, H = 841.89, L = 56, B = W - 112, zeichen = new Set(F.getCharacterSet()), NAVY = rgb(0, .078, .247), GOLD = rgb(.784, .588, .239), GRAU = rgb(.36, .4, .47), LINIE = rgb(.82, .85, .9), INK = rgb(.1, .12, .16);
    const rein = t => Array.from(String(t == null ? '' : t).replace(/[‐‑]/g, '-').replace(/\u00a0|\u202f/g, ' ')).map(c => c === '\n' || zeichen.has(c.codePointAt(0)) ? c : '?').join('');
    let s, y; const neu = () => { s = doc.addPage([W, H]); y = H - 60; };
    const umbruch = (t, font, gr, breite) => rein(t).split('\n').flatMap(abs => { const aus = []; let z = ''; abs.split(' ').forEach(w => { while (font.widthOfTextAtSize(w, gr) > breite) { let n = w.length; while (n > 1 && font.widthOfTextAtSize(w.slice(0, n), gr) > breite) n--; if (z) { aus.push(z); z = ''; } aus.push(w.slice(0, n)); w = w.slice(n); } const p = z ? z + ' ' + w : w; if (font.widthOfTextAtSize(p, gr) > breite) { aus.push(z); z = w; } else z = p; }); aus.push(z); return aus; });
    const absatz = (t, font, gr, farbe, rechts) => umbruch(t, font, gr, B).forEach(z => { if (y < 66) neu(); s.drawText(z, {x: rechts ? L + B - font.widthOfTextAtSize(z, gr) : L, y: y - gr, size: gr, font, color: farbe || INK}); y -= gr * 1.42; });
    if (P.briefe) { doc.setTitle('Vergleichsvorschläge');
      P.briefe.forEach(t => { neu(); t.forEach((x, i) => { absatz(String(x).replace(/^\n/, '\n\n'), i === 3 ? FB : F, 10.5, INK, i === 2); y -= i < 3 ? 18 : 8; }); }); }
    else { doc.setTitle('Gläubigerliste'); neu();
      absatz('Gläubigerliste', FB, 18, NAVY); absatz(P.name + (P.anschrift ? ', ' + P.anschrift : '') + ' · Stand ' + P.stand, F, 9.5, GRAU); y -= 10;
      P.eckdaten.forEach(([a, b]) => { if (y < 80) neu(); s.drawText(rein(a), {x: L, y: y - 10, size: 10, font: F, color: GRAU}); s.drawText(rein(b), {x: L + 230, y: y - 10, size: 10, font: FB, color: NAVY}); y -= 16; }); y -= 10;
      const tabelle = (titel, spalten, reihen, summe) => { if (!reihen.length) return; if (y < 160) neu(); absatz(titel, FB, 11.5, NAVY); y -= 4;
        const kopf = () => { spalten.forEach(c => { const t = rein(c.t); s.drawText(t, {x: c.r ? c.x + c.b - FB.widthOfTextAtSize(t, 8) : c.x, y: y - 9, size: 8, font: FB, color: GRAU}); }); y -= 15; s.drawLine({start: {x: L, y}, end: {x: L + B, y}, thickness: 1, color: GOLD}); y -= 5; }; kopf();
        const reihe = (r, font) => { const z = spalten.map((c, i) => umbruch(r[i], font, 9, c.b)), h = Math.max(...z.map(x => x.length)) * 12 + 6; if (y - h < 60) { neu(); kopf(); }
          spalten.forEach((c, i) => z[i].forEach((t, n) => s.drawText(t, {x: c.r ? c.x + c.b - font.widthOfTextAtSize(t, 9) : c.x, y: y - 9 - n * 12, size: 9, font, color: INK}))); y -= h; s.drawLine({start: {x: L, y: y + 1}, end: {x: L + B, y: y + 1}, thickness: .5, color: LINIE}); y -= 3; };
        reihen.forEach(r => reihe(r, F)); if (summe) reihe(summe, FB); y -= 14; };
      P.tabellen.forEach(t => tabelle(t.titel, t.spalten.map(c => Object.assign({}, c, {x: L + c.x})), t.reihen, t.summe));
      absatz(P.fuss, F, 8.5, GRAU);
      doc.getPages().forEach((p, i, a) => p.drawText('Seite ' + (i + 1) + ' von ' + a.length, {x: L, y: 34, size: 8, font: F, color: GRAU})); }
    return doc.save();
  }

  // ---- Ansicht
  const STAND = {'': 'Noch kein Brief', verschickt: 'Verschickt', zugestimmt: 'Zugestimmt', gegen: 'Gegenangebot', abgelehnt: 'Abgelehnt'};
  function ansicht(ctx) {
    const {el, euro, centAus, centEin, de, an} = ctx, box = ctx.box; let D, form = null, briefZu = '', meldung = '', uhr = 0;
    const leer = () => ({eigene: [], faelle: {}, angebot: {art: 'einmal'}, antworten: {}, haushalt: {ein: [], aus: []}});
    const nimm = d => { D = Object.assign(leer(), d || {}); D.angebot = Object.assign({art: 'einmal'}, D.angebot); D.haushalt = Object.assign({ein: [], aus: []}, D.haushalt); };
    const schnitt = z => z.rate && z.monat !== z.rate, summeR = l => l.reduce((x, z) => x + z.rate, 0), summeM = l => l.reduce((x, z) => x + z.monat, 0);
    const heute = () => ctx.heute(), sag = t => { meldung = t; const m = box.querySelector('#sd-meld'); if (m) m.textContent = t; };
    // Speichern kurz nach der letzten Eingabe; die Antworten des Servers überschreiben keine neueren Eingaben
    const sichere = () => { clearTimeout(uhr); uhr = setTimeout(async () => { const a = await ctx.ruf('schulden', {schulden: D}); sag(a.ok ? 'Gespeichert.' : an('Das ließ sich nicht speichern. {Versuch|Versuchen Sie} es bitte noch einmal.')); }, 500); };

    function zeilen() {
      const aus = [], bezahlt = [], offen = ctx.faelle().filter(f => f.bereich === 'inkasso' && !f.abgeschlossen);
      offen.forEach(f => { const zs = ctx.zahlStand(f); if (zs.rest === 0) return void bezahlt.push({f, zuviel: zs.zuviel}); const e = D.faelle[f.id] || {}, gegen = ctx.gegen(f), gl = (f.beteiligte.find(b => b.rolle === 'Gläubiger') || {}).name || '';
        const strittig = !!(f.check && f.check.a && ['nein', 'hoehe', 'bezahlt'].includes(f.check.a.kennen)), zwilling = offen.find(g => g.id < f.id && ctx.gleicheRechnung(f, g)), rate = f.rate && f.rate.aus ? 0 : zs.rate || 0, rh = e.rhythmus || '4w';
        aus.push({k: 'f' + f.id, fall: f, name: gl || gegen.name || f.titel, durch: gl && gegen.name && gegen.name !== gl ? gegen.name : '', az: gegen.az || '', anschrift: ctx.anschrift(f), offen: zs.rest || 0, rate, rh, monat: jeMonat(rate, rh), termin: zs.termin || '', gezahlt: zs.summe,
          strittig, zwilling, unklar: zs.unklar || 0, rein: typeof e.rein === 'boolean' ? e.rein : !strittig && !zwilling}); });
      D.eigene.forEach(s => aus.push({k: 'e' + s.id, eigen: s, name: s.name, durch: s.durch || '', az: s.az || '', anschrift: s.anschrift || '', offen: s.offen || 0, rate: s.rate || 0, rh: s.rhythmus || 'monat', monat: jeMonat(s.rate, s.rhythmus), gezahlt: 0, strittig: !!s.strittig, rein: typeof s.rein === 'boolean' ? s.rein : !s.strittig}));
      aus.forEach(z => { z.rein = z.rein && z.offen > 0; });
      const dabei = aus.filter(z => z.rein), R = rechne(dabei.map(z => z.offen), D.angebot); dabei.forEach((z, i) => { z.ang = R ? R.je[i] : null; });
      return {alle: aus, dabei, R, bezahlt};
    }
    const datumPlus = (iso, tage) => { const d = new Date(iso + 'T12:00:00'); d.setDate(d.getDate() + tage); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };
    const angebotText = (z, R) => !z.ang ? '' : R.art === 'einmal' ? euro(z.ang.betrag) : euro(z.ang.betrag) + ' in ' + R.monate + (R.monate === 1 ? ' Rate' : ' Raten');

    function brief(z, Z) {
      const R = Z.R, A = ctx.absender(), n = Z.dabei.length, a = D.angebot, bis = de(datumPlus(heute(), 28)), g = z.ang, mz = R.art === 'raten' && R.monate > 1;
      const fuer = z.durch ? ' für ' + z.name : '';
      return [A.kopf, (z.durch || z.name) + '\n' + (z.anschrift ? z.anschrift.split(/\s*,\s*/).join('\n') : '[Anschrift]'), (A.ort || '[Ort]') + ', ' + de(heute()), (z.az ? 'Ihr Zeichen ' + z.az.split(/[;,]/)[0].trim() + ': ' : '') + (R.voll ? 'Zahlungsvorschlag' : 'Vorschlag für einen Vergleich'), 'Sehr geehrte Damen und Herren,',
        'Sie machen gegen mich' + fuer + ' eine Forderung geltend, nach meinen Unterlagen sind noch ' + euro(z.offen) + ' offen. ' + (R.voll ? 'Auf einmal kann ich das neben meinen anderen Verpflichtungen nicht zahlen.' : 'Den gesamten Betrag kann ich nicht aufbringen.')
          + (a.zahlen !== false && n > 1 ? ' Ich schreibe heute ' + n + ' Gläubiger mit Forderungen von zusammen ' + euro(R.gesamt) + ' an und biete allen dieselbe Quote von ' + prozent(R.quote) + ' an.' : ''),
        'Um die Sache abzuschließen, schlage ich Ihnen Folgendes vor: ' + (R.art === 'einmal' ? 'Ich zahle einmalig ' + euro(g.betrag) + '. Mit dieser Zahlung' : 'Ich zahle insgesamt ' + euro(g.betrag) + (mz ? ' in ' + R.monate + ' Monatsraten' + (g.letzte === g.rate ? ' von je ' + euro(g.rate) : ', ' + (R.monate - 1 === 1 ? 'die erste über ' : R.monate - 1 + ' Raten von je ') + euro(g.rate) + ' und die letzte über ' + euro(g.letzte)) : ' in einer Rate') + '. Die erste Rate zahle ich am ' + (a.beginn ? de(a.beginn) : '[Datum]') + (mz ? ', die weiteren jeweils einen Monat später' : '') + '. Mit der letzten Rate') + ' sind alle Ansprüche aus dieser Sache einschließlich Zinsen und Kosten abgegolten. Liegt ein Vollstreckungstitel vor, geben Sie ihn danach an mich heraus.',
        R.art === 'raten' ? 'Solange ich die Raten zahle, berechnen Sie keine weiteren Zinsen und Kosten und leiten keine Vollstreckung ein. Kosten für diese Vereinbarung übernehme ich nicht.' : null,
        a.alle ? 'Der Vergleich kommt nur zustande, wenn alle angeschriebenen Gläubiger zustimmen. Sobald das feststeht, gebe ich Ihnen Bescheid.' : null,
        'Bitte stimmen Sie dem Vorschlag bis zum ' + bis + ' schriftlich zu und nennen Sie mir die Bankverbindung.' + (R.art === 'einmal' ? ' Innerhalb von 14 Tagen nach ' + (a.alle ? 'der Zustimmung aller Gläubiger' : 'Eingang Ihrer Zustimmung') + ' überweise ich den Betrag.' : ''),
        'Bitte bestätigen Sie mir nach Eingang der ' + (R.art === 'einmal' ? 'Zahlung' : 'letzten Rate') + ' schriftlich, dass die Forderung erledigt ist (§ 368 BGB), und melden Sie die Erledigung allen Auskunfteien, denen die Forderung gemeldet wurde.',
        'Diesen Vorschlag mache ich ohne Anerkennung einer Rechtspflicht. Er ist kein Anerkenntnis im Sinne des § 212 Abs. 1 Nr. 1 BGB. Kommt der Vergleich nicht zustande, können Sie aus diesem Schreiben nichts herleiten. An den Vorschlag halte ich mich bis zum ' + bis + ' gebunden.',
        'Mit freundlichen Grüßen', '\n' + A.name].filter(Boolean);
    }
    async function lade(P, name, knopf) { knopf.disabled = true; sag('Einen Moment …');
      try { await ctx.skript('/pdf-lib.min.js'); const url = URL.createObjectURL(new Blob([await pdf(P)], {type: 'application/pdf'})), a = el('a', {href: url, download: name + ' ' + heute() + '.pdf'}); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 60000); sag('Die PDF ist fertig.'); }
      catch (e) { sag('Die PDF ließ sich nicht erstellen.'); } knopf.disabled = false; }
    function listePdf(Z, knopf) { const R = Z.R, A = ctx.absender(), einmalig = Z.alle.filter(z => !z.zwilling), offen = einmalig.reduce((x, z) => x + z.offen, 0), wer = z => z.name + (z.durch ? '\nvertreten durch ' + z.durch : '') + (z.az ? '\nAz. ' + z.az : '');
      lade({name: A.name, anschrift: A.anschrift, stand: de(heute()),
        eckdaten: [['Schulden insgesamt', euro(offen)], ['Forderungen', String(einmalig.length)], ['Vereinbarte Raten', euro(summeR(Z.alle)) + (Z.alle.some(schnitt) ? ', im Schnitt ' + euro(summeM(Z.alle)) + ' im Monat' : ' im Monat')]].concat(R ? [['Angebot', R.art === 'einmal' ? euro(R.summe) + ' einmalig' : euro(D.angebot.rate) + ' im Monat, ' + R.monate + ' Monate'], ['Quote für alle', prozent(R.quote)]] : []),
        tabellen: [{titel: R ? 'Im Vergleichsangebot' : 'Forderungen', spalten: [{t: 'Gläubiger', x: 0, b: 168}, {t: 'Offen', x: 172, b: 68, r: 1}, {t: 'Rate', x: 246, b: 58, r: 1}, {t: 'Angebot', x: 310, b: 68, r: 1}, {t: 'Antwort', x: 394, b: 88}],
            reihen: Z.dabei.map(z => { const w = D.antworten[z.k] || {}; return [wer(z), euro(z.offen), z.rate ? euro(z.rate) + (z.rh === '4w' ? '\nalle 4 Wochen' : '\nim Monat') : '-', z.ang ? euro(z.ang.betrag) + (R.art === 'raten' ? '\n' + euro(z.ang.rate) + '/Monat' : '') : '-', (STAND[w.stand || ''] || '') + (w.datum ? '\n' + de(w.datum) : '') + (w.stand === 'gegen' && w.betrag ? '\n' + euro(w.betrag) : '')]; }),
            summe: ['Summe', euro(Z.dabei.reduce((x, z) => x + z.offen, 0)), euro(summeR(Z.dabei)), R ? euro(R.summe) : '-', '']},
          {titel: 'Nicht im Angebot', spalten: [{t: 'Gläubiger', x: 0, b: 210}, {t: 'Offen', x: 214, b: 70, r: 1}, {t: 'Rate', x: 290, b: 62, r: 1}, {t: 'Grund', x: 366, b: 116}], reihen: Z.alle.filter(z => !z.rein).map(z => [wer(z), z.offen ? euro(z.offen) : 'unbekannt', z.rate ? euro(z.rate) + (z.rh === '4w' ? '\nalle 4 Wochen' : '\nim Monat') : '-', !z.offen ? 'Betrag fehlt' : z.zwilling ? 'dieselbe Rechnung wie Fall ' + z.zwilling.nr : z.strittig ? 'bestritten' : 'nicht ausgewählt'])}],
        fuss: 'Die Beträge stammen aus den eingetragenen Schreiben und Zahlungen. Zinsen und Kosten können dazugekommen sein. Bestrittene Forderungen sind mit dieser Liste nicht anerkannt.'}, 'Gläubigerliste', knopf); }

    const zahl = (w, t) => el('div', {klasse: 'zahl'}, el('b', {text: w}), el('span', {text: t}));
    function eigenForm() { const s = form.id ? D.eigene.find(x => x.id === form.id) || {} : {}, f = el('form', {klasse: 'sd-form', novalidate: ''}), e = {};
      const nimmF = (id, titel, wert, mehr) => { const [w, i] = ctx.feld('sd-' + id, titel, (mehr || {}).typ || 'text', wert); if ((mehr || {}).geld) { i.inputMode = 'decimal'; i.placeholder = 'z. B. ' + mehr.geld; } if ((mehr || {}).ph) i.placeholder = mehr.ph; e[id] = i; return w; };
      const rh = el('select', {id: 'sd-rh'}, el('option', {value: 'monat', text: 'jeden Monat'}), el('option', {value: '4w', text: 'alle vier Wochen'})); rh.value = s.rhythmus || 'monat'; const st = el('input', {type: 'checkbox', id: 'sd-st'}); st.checked = !!s.strittig;
      const m = el('p', {klasse: 'status', role: 'status'}), weg = el('button', {type: 'button', klasse: 'zweit', text: 'Abbrechen'}); weg.addEventListener('click', () => { form = null; zeichne(); });
      f.append(el('b', {klasse: 'sd-ft', text: form.id ? 'Schuld ändern' : 'Schuld ohne Fall eintragen'}), nimmF('name', 'Gläubiger', s.name, {ph: 'z. B. Musterbank'}), nimmF('offen', 'Noch offen in €', centEin(s.offen), {geld: '1.200,00'}), nimmF('rate', 'Vereinbarte Rate in € (freiwillig)', centEin(s.rate), {geld: '50,00'}), el('div', {klasse: 'f'}, el('label', {for: 'sd-rh', text: 'Die Rate zahle ich'}), rh),
        nimmF('az', 'Aktenzeichen oder Vertragsnummer (freiwillig)', s.az), nimmF('anschrift', 'Anschrift für den Brief (freiwillig)', s.anschrift, {ph: 'Straße 1, 12345 Ort'}), el('label', {klasse: 'haken klein', for: 'sd-st'}, st, an(' Diese Forderung {bestreitest du|bestreiten Sie}.')), el('div', {klasse: 'knoepfe'}, el('button', {type: 'submit', text: 'Speichern'}), weg, m));
      f.addEventListener('submit', ev => { ev.preventDefault(); const offen = centAus(e.offen.value), rate = centAus(e.rate.value); if (!e.name.value.trim() || !offen) return void (m.textContent = an('{Trag|Tragen Sie} bitte Gläubiger und offenen Betrag ein.')); if (e.rate.value.trim() && rate === null) return void (m.textContent = an('{Prüfe|Prüfen Sie} bitte die Rate.'));
        const neu = {id: s.id || Math.max(0, ...D.eigene.map(x => x.id)) + 1, name: e.name.value.trim(), offen, rate: rate || 0, rhythmus: rh.value, az: e.az.value.trim(), anschrift: e.anschrift.value.trim(), strittig: st.checked}; if (typeof s.rein === 'boolean' && s.strittig === neu.strittig) neu.rein = s.rein;
        D.eigene = s.id ? D.eigene.map(x => x.id === s.id ? neu : x) : D.eigene.concat(neu); form = null; sichere(); zeichne(); });
      return f; }
    function zeile(z, Z) { const w = D.antworten[z.k] || {}, h = el('input', {type: 'checkbox', 'aria-label': z.name + ' in das Angebot aufnehmen'}); h.checked = z.rein; h.disabled = !z.offen;
      h.addEventListener('change', () => { if (z.fall) D.faelle[z.fall.id] = Object.assign({}, D.faelle[z.fall.id], {rein: h.checked}); else z.eigen.rein = h.checked; briefZu = ''; sichere(); liste(); });
      const kn = el('div', {klasse: 'sd-kn'}), leise = (t, k) => { const b = el('button', {type: 'button', klasse: 'leise', text: t}); b.addEventListener('click', k); kn.append(b); };
      if (z.fall) leise('Fall ' + z.fall.nr + ' öffnen', () => ctx.oeffne(z.fall)); else { leise('Ändern', () => { form = {id: z.eigen.id}; zeichne(); }); let sicher = false; leise('Entfernen', ev => { if (!sicher) { sicher = true; ev.target.textContent = 'Wirklich entfernen'; return; } D.eigene = D.eigene.filter(x => x !== z.eigen); delete D.antworten[z.k]; sichere(); zeichne(); }); }
      const rh = z.fall && z.rate ? el('select', {'aria-label': 'Wie oft die Rate gezahlt wird'}, el('option', {value: '4w', text: 'alle 4 Wochen'}), el('option', {value: 'monat', text: 'jeden Monat'})) : null; if (rh) { rh.value = z.rh; rh.addEventListener('change', () => { D.faelle[z.fall.id] = Object.assign({}, D.faelle[z.fall.id], {rhythmus: rh.value}); sichere(); zeichne(); }); }
      const wo = !z.offen ? 'Betrag fehlt noch' : z.zwilling ? 'Dieselbe Rechnung wie in Fall ' + z.zwilling.nr + ', nicht doppelt gezählt' : z.strittig ? 'Bestritten' : z.unklar ? 'Unklar, ob ' + euro(z.unklar) + ' schon abgezogen sind' : '';
      const zelle = (t, ...x) => el('td', {'data-t': t}, ...x);
      let antw = null; if (z.ang) { const s = el('select', {'aria-label': 'Antwort von ' + z.name}, ...Object.keys(STAND).map(k => el('option', {value: k, text: STAND[k]}))); s.value = w.stand || '';
        s.addEventListener('change', () => { D.antworten[z.k] = s.value ? {stand: s.value, datum: heute(), betrag: s.value === 'gegen' ? w.betrag || 0 : 0, zu: w.zu || z.ang.betrag} : undefined; if (!s.value) delete D.antworten[z.k]; sichere(); liste(); });
        antw = [el('span', {klasse: 'sd-punkt ' + (w.stand || 'sd-ohne')}), s, w.datum ? el('small', {text: 'am ' + de(w.datum)}) : null];
        if (w.zu && w.zu !== z.ang.betrag) antw.push(el('span', {klasse: 'sd-marke', text: 'Angeboten waren ' + euro(w.zu) + ', das Angebot hat sich seitdem geändert'}));
        if (w.stand === 'gegen') { const g = el('input', {type: 'text', inputmode: 'decimal', placeholder: 'Betrag in €', 'aria-label': 'Gegenangebot in Euro'}); g.value = centEin(w.betrag); g.addEventListener('change', () => { w.betrag = centAus(g.value) || 0; sichere(); }); antw.push(g); } }
      const bB = z.ang ? el('button', {type: 'button', klasse: 'zweit klein-knopf', text: briefZu === z.k ? 'Schließen' : 'Brief', 'aria-expanded': String(briefZu === z.k)}) : null; if (bB) bB.addEventListener('click', () => { briefZu = briefZu === z.k ? '' : z.k; liste(); });
      return el('tr', {klasse: z.rein ? '' : 'sd-aus'}, el('td', {klasse: 'sd-h'}, h), el('td', {klasse: 'sd-wer'}, el('b', {text: z.name}), el('small', {text: [z.durch ? 'über ' + z.durch : '', z.az ? 'Az. ' + z.az : ''].filter(Boolean).join(' · ')}), wo ? el('span', {klasse: 'sd-marke', text: wo}) : null, kn),
        zelle('Offen', z.offen ? euro(z.offen) : '–'), zelle('Vereinbarte Rate', z.rate ? euro(z.rate) : '–', rh, !rh && z.rate ? el('small', {text: z.rh === '4w' ? 'alle 4 Wochen' : 'jeden Monat'}) : null, schnitt(z) ? el('small', {text: '13 Raten im Jahr, im Schnitt ' + euro(z.monat) + ' im Monat'}) : null, z.termin ? el('small', {text: 'nächste am ' + de(z.termin)}) : null), zelle('Angebot', z.ang ? euro(z.ang.betrag) : '–', z.ang && Z.R.art === 'raten' ? el('small', {text: euro(z.ang.rate) + ' im Monat'}) : null), el('td', {klasse: 'sd-antw', 'data-t': 'Antwort'}, ...(antw || ['–']), bB)); }
    function briefBox(z, Z) { const t = brief(z, Z), bl = ctx.blattAus(t), m = el('p', {klasse: 'status', role: 'status'}), b = (x, kl, k) => { const y = el('button', {type: 'button', klasse: kl, text: x}); y.addEventListener('click', k); return y; }, fehlt = () => /\[(Datum|Anschrift|Ort|Straße[^\]]*|Postleitzahl[^\]]*)\]/.exec(t.join(' '));
      return el('tr', {klasse: 'sd-brief'}, el('td', {colspan: '6'}, el('p', {klasse: 'klein warnzeile', text: an('Ein Angebot kann als Anerkenntnis der Forderung gewertet werden und die Verjährung neu beginnen lassen. Bei alten oder bestrittenen Forderungen {lass|lassen Sie} das vorher anwaltlich klären.')}), bl, el('div', {klasse: 'knoepfe rechts'}, m,
        b('Text kopieren', 'zweit', async () => { try { await navigator.clipboard.writeText(t.join('\n\n')); m.textContent = 'Der Text ist kopiert.'; } catch (e) { m.textContent = 'Kopieren hat nicht funktioniert.'; } }), b('Drucken', 'zweit', () => ctx.drucke(t)),
        b(z.fall ? 'Heute verschickt: zum Fall legen' : 'Heute verschickt', '', async ev => { const f = fehlt(); if (f) return void (m.textContent = 'Im Brief fehlt noch: ' + f[1] + '.'); ev.target.disabled = true; if (z.fall && !(await ctx.legeZumFall(z.fall, t))) { ev.target.disabled = false; return void (m.textContent = 'Der Brief ließ sich nicht zum Fall legen.'); } D.antworten[z.k] = {stand: 'verschickt', datum: heute(), betrag: 0, zu: z.ang.betrag}; briefZu = ''; sichere(); zeichne(); })))); }

    // Haushaltsrechner: Was kommt herein, was geht hinaus, was bleibt für Raten?
    let hErg = null; const hhAuf = false;
    function haushaltErg() { if (!hErg) return; const Z = zeilen(), raten = summeM(Z.alle), h = haushalt(D.haushalt, raten), z = (a, b, k) => el('div', {klasse: 'hh-z' + (k ? ' ' + k : '')}, el('span', {text: a}), el('b', {text: b}));
      hErg.textContent = ''; if (!h.ein && !h.aus) return void hErg.append(el('p', {klasse: 'klein', text: an('{Trag|Tragen Sie} Einnahmen und Ausgaben ein. Dann {siehst du|sehen Sie} hier, ob die Raten passen.')}));
      hErg.append(z('Einnahmen im Monat', euro(h.ein)), z('Ausgaben im Monat', '− ' + euro(h.aus)), z('Frei für Raten', euro(h.frei), 'hh-summe'), z(Z.alle.some(schnitt) ? 'Vereinbarte Raten, im Monatsschnitt' : 'Vereinbarte Raten', '− ' + euro(raten)), z(h.bleibt < 0 ? 'Es fehlen' : 'Es bleiben', euro(Math.abs(h.bleibt)), 'hh-summe'));
      const text = !h.ein ? an('{Trag|Tragen Sie} noch die Einnahmen ein.') : !h.aus ? an('{Trag|Tragen Sie} noch die Ausgaben ein, sonst sieht das Ergebnis zu gut aus.') : !raten ? 'Zurzeit sind keine Raten vereinbart.' + (h.frei > 0 ? ' Frei wären ' + euro(h.frei) + ' im Monat.' : ' Für Raten ist zurzeit nichts frei.') : h.bleibt < 0 ? an('Die Raten sind höher als das, was frei ist. {Vereinbare|Vereinbaren Sie} möglichst niedrigere Raten, bevor eine ausfällt.') : 'Die vereinbarten Raten passen in den Haushalt.';
      hErg.append(el('p', {klasse: 'sd-passt ' + (!h.ein || !h.aus ? '' : h.bleibt < 0 || (!raten && h.frei <= 0) ? 'nein' : 'ja'), id: 'hh-urteil', text}));
      if (raten && Z.alle.some(schnitt)) hErg.append(el('p', {klasse: 'klein', text: 'Bei Raten alle vier Wochen fallen in einen Monat im Jahr zwei Raten. Dafür ist der Monatsschnitt etwas höher als die einzelne Rate.'})); }
    function haushaltBox() { const RH = [['monat', 'im Monat'], ['4w', 'alle 4 Wochen'], ['quartal', 'im Vierteljahr'], ['halbjahr', 'im Halbjahr'], ['jahr', 'im Jahr']];
      const spalte = (k, titel, namen) => { const liste_ = el('div', {klasse: 'hh-liste'}), merke = () => { sichere(); haushaltErg(); liste(); };
        const reihe = (name, eigen, neu) => { let x = D.haushalt[k].find(y => y.name === name) || null; const id = 'hh-' + k + '-' + liste_.childElementCount;
          const b = el('input', {type: 'text', id, inputmode: 'decimal', placeholder: '0,00'}), r = el('select', {'aria-label': 'Wie oft: ' + (name || 'eigener Posten')}, ...RH.map(([w, t]) => el('option', {value: w, text: t}))); b.value = x ? centEin(x.betrag) : ''; r.value = x ? x.r : 'monat';
          const n = eigen ? el('input', {type: 'text', maxlength: '60', placeholder: 'Bezeichnung', 'aria-label': 'Bezeichnung'}) : null; if (n) n.value = name;
          const setze = () => { const betrag = centAus(b.value) || 0, nm = n ? n.value.trim() : name; if (x && (!betrag || !nm)) { D.haushalt[k] = D.haushalt[k].filter(y => y !== x); x = null; } else if (betrag && nm) { if (!x) { x = {}; D.haushalt[k].push(x); } x.name = nm; x.betrag = betrag; x.r = r.value; } merke(); };
          b.addEventListener('input', setze); r.addEventListener('change', setze); if (n) n.addEventListener('input', setze);
          const z = el('div', {klasse: 'hh-r'}, n || el('label', {for: id, text: name}), b, r); if (n) b.setAttribute('aria-label', 'Betrag in Euro'); liste_.append(z); if (neu) n.focus(); };
        namen.forEach(n => reihe(n)); D.haushalt[k].filter(x => !namen.includes(x.name)).forEach(x => reihe(x.name, true));
        const plus = el('button', {type: 'button', klasse: 'leise', text: '＋ Weiterer Posten'}); plus.addEventListener('click', () => reihe('', true, true));
        return el('div', {klasse: 'hh-sp'}, el('h4', {text: titel}), liste_, plus); };
      hErg = el('div', {klasse: 'hh-erg', 'aria-live': 'polite'});
      return el('details', Object.assign({klasse: 'sd-rechner hh'}, hhAuf || D.haushalt.ein.length || D.haushalt.aus.length ? {open: ''} : {}), el('summary', {}, el('b', {text: 'Haushaltsrechner'}), el('span', {text: 'Passen die Raten zu Einnahmen und Ausgaben?'})), el('div', {klasse: 'hh-zwei'}, spalte('ein', 'Einnahmen', H_EIN), spalte('aus', 'Ausgaben ohne Schuldenraten', H_AUS)), hErg,
        el('p', {klasse: 'klein', text: an('Die vereinbarten Raten kommen von selbst aus der Liste oben. Die Angaben sind freiwillig, werden in {deinem|Ihrem} Konto gespeichert und stehen in keinem Brief und nicht in der Gläubigerliste.')})); }

    let ziel, kopf, erg;
    function liste() { const Z = zeilen(), R = Z.R, summe = Z.alle.filter(z => !z.zwilling).reduce((x, z) => x + z.offen, 0), monat = summeM(Z.alle), mitSchnitt = Z.alle.some(schnitt);
      kopf.replaceChildren(zahl(euro(summe), 'Schulden insgesamt'), zahl(euro(summeR(Z.alle)), mitSchnitt ? 'vereinbarte Raten, im Schnitt ' + euro(monat) + ' im Monat' : 'Raten im Monat'), zahl(String(Z.alle.filter(z => !z.zwilling).length), Z.alle.length === 1 ? 'Forderung' : 'Forderungen'));
      const tab = el('table', {klasse: 'sd-tab'}, el('thead', {}, el('tr', {}, ...['Im Angebot', 'Gläubiger', 'Offen', 'Vereinbarte Rate', 'Angebot', 'Antwort'].map(t => el('th', {scope: 'col', text: t}))))), tb = el('tbody'); tab.append(tb);
      Z.alle.forEach(z => { tb.append(zeile(z, Z)); if (briefZu === z.k && z.ang) tb.append(briefBox(z, Z)); });
      if (Z.dabei.length) tb.append(el('tr', {klasse: 'sd-summe'}, el('td'), el('td', {text: 'Im Angebot zusammen'}), el('td', {'data-t': 'Offen', text: euro(Z.dabei.reduce((x, z) => x + z.offen, 0))}), el('td', {'data-t': 'Vereinbarte Rate', text: euro(summeR(Z.dabei))}), el('td', {'data-t': 'Angebot', text: R ? euro(R.summe) : '–'}), el('td')));
      ziel.replaceChildren(Z.alle.length ? tab : el('p', {klasse: 'klein', text: 'Noch keine Schulden erfasst. Offene INKASSO-Fälle erscheinen hier von selbst.'}));
      if (Z.bezahlt.length) ziel.append(el('ul', {klasse: 'sd-bezahlt'}, ...Z.bezahlt.map(({f, zuviel}) => { const b = el('button', {type: 'button', klasse: 'leise', text: 'Fall ' + f.nr + ' öffnen'}); b.addEventListener('click', () => ctx.oeffne(f)); return el('li', {}, el('span', {text: f.titel + ': nach den Belegen ist nichts mehr offen' + (zuviel ? ', ' + euro(zuviel) + ' mehr gezahlt als verlangt' : '') + '. Zählt nicht zu den Schulden. '}), b); })));
      erg.textContent = ''; if (!Z.alle.length) return;
      if (!R) return void erg.append(el('p', {klasse: 'klein', text: an(Z.dabei.length ? '{Trag|Tragen Sie} ein, was {du|Sie} insgesamt anbieten {kannst|können}. Die App verteilt es so, dass jeder Gläubiger dieselbe Quote bekommt.' : 'Zurzeit ist keine Forderung im Angebot. {Setz|Setzen Sie} oben mindestens ein Häkchen.')}));
      const st = k => Z.dabei.filter(z => (D.antworten[z.k] || {}).stand === k).length, zu = st('zugestimmt'), nMonat = summeM(Z.dabei);
      erg.append(el('div', {klasse: 'sd-quote'}, el('b', {text: prozent(R.quote)}), el('div', {}, el('strong', {text: R.voll ? 'Damit sind alle Forderungen im Angebot vollständig bezahlt.' : 'Quote für alle ' + Z.dabei.length + ' Gläubiger im Angebot'}),
        el('span', {text: (R.art === 'raten' ? euro(D.angebot.rate) + ' im Monat, ' + R.monate + ' Monate lang, zusammen ' + euro(R.summe) + '.' : 'Einmalig ' + euro(R.summe) + ' statt ' + euro(R.gesamt) + '.') + (R.voll ? '' : ' Stimmen alle zu, entfallen ' + euro(R.erlass) + '.') + (R.art === 'raten' && nMonat ? ' Heute sind es für diese Gläubiger' + (Z.dabei.some(schnitt) ? ' im Schnitt ' : ' ') + euro(nMonat) + ' im Monat.' : '')}))));
      { const h = haushalt(D.haushalt, 0); if (R.art === 'raten' && h.ein) { const andere = summeM(Z.alle.filter(z => !z.rein)), frei = h.frei - andere, rest = frei - D.angebot.rate;
        erg.append(el('p', {klasse: 'sd-passt ' + (rest < 0 ? 'nein' : 'ja'), id: 'sd-angebot-passt', text: rest < 0 ? 'Laut Haushaltsrechner passt dieses Angebot nicht: ' + (frei > 0 ? 'Dafür sind höchstens ' + euro(frei) + ' im Monat frei.' : 'Für Raten ist zurzeit nichts frei.') : 'Laut Haushaltsrechner passt dieses Angebot: Danach bleiben ' + euro(rest) + ' im Monat.'})); } }
      if (Z.dabei.some(z => D.antworten[z.k])) { const teile = [['zugestimmt', 'zugestimmt'], ['gegen', 'mit Gegenangebot'], ['abgelehnt', 'abgelehnt'], ['verschickt', 'noch ohne Antwort']].filter(x => st(x[0])).map(x => st(x[0]) + ' ' + x[1]); erg.append(el('p', {klasse: 'sd-stand' + (zu === Z.dabei.length ? ' fertig' : ''), text: zu === Z.dabei.length ? 'Alle Gläubiger haben zugestimmt.' : 'Stand der Antworten: ' + teile.join(', ') + '.'})); }
      const m = el('p', {klasse: 'status', role: 'status', id: 'sd-meld', text: meldung}), b1 = el('button', {type: 'button', klasse: 'zweit', text: 'Gläubigerliste als PDF'}), b2 = el('button', {type: 'button', text: Z.dabei.length === 1 ? 'Brief als PDF' : 'Alle ' + Z.dabei.length + ' Briefe als PDF'}); meldung = '';
      b1.addEventListener('click', () => listePdf(zeilen(), b1)); b2.addEventListener('click', () => { const Y = zeilen(); if (Y.R.art === 'raten' && !D.angebot.beginn) return sag(an('{Trag|Tragen Sie} bitte noch ein, wann die erste Rate kommt.')); const ohne = Y.dabei.filter(z => !z.anschrift).length; lade({briefe: Y.dabei.map(z => brief(z, Y))}, 'Vergleichsbriefe', b2).then(() => { if (ohne) sag('Die PDF ist fertig. In ' + (ohne === 1 ? 'einem Brief' : ohne + ' Briefen') + ' fehlt noch die Anschrift.'); }); });
      erg.append(el('div', {klasse: 'knoepfe rechts'}, m, b1, b2)); }
    function zeichne() { const A = D.angebot; box.textContent = ''; kopf = el('div', {klasse: 'zahlen drei'}); ziel = el('div'); erg = el('div', {klasse: 'sd-erg'});
      const plus = el('button', {type: 'button', klasse: 'zweit klein-knopf', id: 'sd-neu', text: '＋ Schuld ohne Fall eintragen'}); plus.addEventListener('click', () => { form = {}; zeichne(); box.querySelector('#sd-name').focus(); });
      const wahl = el('div', {klasse: 'wahl', role: 'group', 'aria-label': 'Art des Angebots'}, ...[['einmal', 'Einmalzahlung'], ['raten', 'Monatliche Rate']].map(([k, t]) => { const b = el('button', {type: 'button', 'aria-pressed': String(A.art === k), text: t}); b.addEventListener('click', () => { A.art = k; sichere(); zeichne(); }); return b; }));
      const ein = (id, titel, wert, setze, typ) => { const [w, i] = ctx.feld('sd-' + id, titel, typ || 'text', wert); if (!typ) i.inputMode = id === 'monate' ? 'numeric' : 'decimal'; i.addEventListener('input', () => { setze(i.value); briefZu = ''; sichere(); liste(); }); return w; };
      const hak = (id, titel, an_, setze) => { const h = el('input', {type: 'checkbox', id: 'sd-' + id}); h.checked = an_; h.addEventListener('change', () => { setze(h.checked); sichere(); liste(); }); return el('label', {klasse: 'haken klein', for: 'sd-' + id}, h, ' ' + titel); };
      const felder = el('div', {klasse: 'sd-felder'}, ...(A.art === 'einmal' ? [ein('summe', an('So viel {kannst du|können Sie} insgesamt zahlen, in €'), centEin(A.summe), v => { A.summe = centAus(v) || 0; })]
        : [ein('mrate', an('So viel {kannst du|können Sie} im Monat zahlen, in €'), centEin(A.rate), v => { A.rate = centAus(v) || 0; }), ein('monate', 'Wie viele Monate?', A.monate || '', v => { A.monate = Math.min(120, parseInt(v, 10) || 0); }), ein('beginn', 'Erste Rate am', A.beginn || '', v => { A.beginn = v; }, 'date')]));
      box.append(el('p', {klasse: 'klein', text: an('Alle offenen Schulden auf einem Blatt. INKASSO-Fälle stehen von selbst hier, alles andere {trägst du|tragen Sie} dazu ein.')}), kopf, ziel, form ? eigenForm() : el('div', {}, plus),
        haushaltBox(), el('div', {klasse: 'sd-rechner'}, el('h3', {text: 'Vergleich rechnen'}), el('div', {klasse: 'ton'}, wahl), felder, el('div', {klasse: 'sd-haken'}, hak('zahlen', 'Im Brief Zahl der Gläubiger, Gesamtsumme und Quote nennen, ohne Namen', A.zahlen !== false, v => { A.zahlen = v; }), hak('alle', 'Der Vergleich soll nur gelten, wenn alle zustimmen', !!A.alle, v => { A.alle = v; })), erg),
        el('p', {klasse: 'klein', text: an('Die App rechnet und schreibt, sie berät nicht. Wie hoch ein Angebot sein sollte, können und dürfen wir nicht beurteilen. {Denkst du|Denken Sie} an eine Privatinsolvenz, muss eine anerkannte Schuldnerberatung oder eine Kanzlei den Einigungsversuch bescheinigen (§ 305 InsO). {Geh|Gehen Sie} dann zuerst dorthin, die Gläubigerliste hilft beim Termin.')}));
      liste(); haushaltErg(); }
    return {setze(d) { nimm(d); }, zeichne() { if (!D) nimm(null); zeichne(); }, zeilen, brief};
  }
  const api = {verteile, jeMonat, rechne, haushalt, prozent, pdf, ansicht};
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else welt.fnSchulden = api;
})(typeof window !== 'undefined' ? window : globalThis);
