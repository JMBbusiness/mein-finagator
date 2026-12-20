/* Kostenprüfer: feste Rechenregeln für Inkassokosten. Beträge in Cent.
   Regeln und Quellen: Projektablage „kostenpruefer-rechenregeln“. Noch nicht anwaltlich geprüft.
   Wird vom INKASSO-Check und vom Brief „Inkassokosten beanstanden“ in der Akte benutzt. */
(function(wurzel){
  const STAND = '20.12.2026';
  const euro = c => (c / 100).toLocaleString('de-DE', {minimumFractionDigits: 2, maximumFractionDigits: 2}) + ' €';
  // Volle Gebühr nach § 13 RVG (Fassung ab 01.06.2025). Bis 50 € und unbestritten: 31,50 € (§ 13 Abs. 2 RVG).
  function volleGebuehr(wertCent, kleinUnbestritten){
    const w = wertCent / 100; if (kleinUnbestritten && w <= 50) return 3150; if (w <= 500) return 5150;
    let g = 5150, ab = 500;
    for (const [bis, schritt, plus] of [[2000,500,4150],[10000,1000,5950],[25000,3000,5500],[50000,5000,8600],[200000,15000,9950],[500000,30000,14000],[Infinity,50000,17500]]){
      if (w <= ab) break; g += Math.ceil((Math.min(w, bis) - ab) / schritt) * plus; ab = bis; }
    return g;
  }
  // Gebühr mit Satz (mindestens 15 €, § 13 Abs. 3 RVG) und Auslagenpauschale (20 %, höchstens 20 €, Nr. 7002 VV RVG)
  function mitSatz(voll, satz){ const geb = Math.max(1500, Math.round(voll * satz)); return {geb, aus: Math.min(2000, Math.round(geb * 0.2))}; }
  const MAHNUNG = 250, T = 1;   // je Mahnung ohne Nachweis hingenommen; Toleranz ein Cent
  const n = x => (typeof x === 'number' && isFinite(x) && x > 0) ? Math.round(x) : 0;

  /* e: haupt, gebuehr, auslagen, ust, mahn, mahnAnz, konto, auskunft, einigung, anwalt, zinsen, gesamt (Cent),
        lage: 'normal' | 'erst' (auf das erste Schreiben gezahlt) | 'bestritten' */
  function pruefe(e){
    const haupt = n(e.haupt), lage = e.lage === 'erst' || e.lage === 'bestritten' ? e.lage : 'normal';
    if (!haupt) return null;
    const voll = volleGebuehr(haupt, lage !== 'bestritten'), satz = lage === 'erst' ? 0.5 : lage === 'bestritten' ? 1.3 : 0.9;
    const regel = mitSatz(voll, satz), hoch = mitSatz(voll, 1.3), posten = [];
    const basis = {haupt, lage, voll, satz, regelGeb: regel.geb, regelAus: regel.aus, hochGeb: hoch.geb, hochAus: hoch.aus};
    const neu = p => { posten.push(Object.assign({hoechstens: null, zuviel: 0, klaeren: 0}, p)); };
    const geb = n(e.gebuehr), anwalt = n(e.anwalt), aus = n(e.auslagen), ust = n(e.ust), mahn = n(e.mahn), konto = n(e.konto), auskunft = n(e.auskunft), einigung = n(e.einigung), zinsen = n(e.zinsen), gesamt = n(e.gesamt);
    const satzText = String(satz).replace('.', ',');
    // 1. Inkassovergütung, gegebenenfalls zusammen mit Anwaltskosten (§ 13e, § 13f RDG; Nr. 2300 VV RVG)
    const gebSum = geb + anwalt;
    if (gebSum){
      const p = {id: 'gebuehr', name: anwalt ? 'Inkasso- und Anwaltsgebühr zusammen' : 'Inkassogebühr', verlangt: gebSum, hoechstens: regel.geb, anwalt: !!anwalt};
      const doppelt = anwalt ? ' Inkassobüro und Kanzlei dürfen zusammen nur so viel kosten wie eine Kanzlei allein.' : '';
      if (gebSum <= regel.geb + T){ p.farbe = 'gruen'; p.text = 'Die Gebühr liegt nicht über der ' + satzText + '-Gebühr, die hier die Obergrenze ist.' + doppelt; }
      else if (gebSum <= hoch.geb + T){ p.farbe = 'gelb'; p.klaeren = gebSum - regel.geb;
        p.text = (lage === 'erst' ? 'Wer auf das erste Schreiben hin zahlt, schuldet in der Regel nur eine 0,5-Gebühr.' : 'Die Gebühr liegt über der 0,9-Gebühr. Mehr ist nur zulässig, wenn der Fall besonders umfangreich oder besonders schwierig war.') + ' {Lass dir|Lassen Sie sich} den höheren Betrag begründen.' + doppelt; }
      else { p.farbe = 'rot'; p.zuviel = gebSum - hoch.geb; p.klaeren = hoch.geb - regel.geb;
        p.text = 'Die Gebühr liegt über der 1,3-Gebühr von ' + euro(hoch.geb) + '. Mehr dürfte auch eine Kanzlei für dieselbe Tätigkeit nicht verlangen.' + doppelt; }
      neu(p);
    }
    // 2. Auslagenpauschale (Nr. 7002 VV RVG)
    if (aus){
      const grenze = Math.min(2000, Math.round(0.2 * Math.max(1500, Math.min(gebSum || regel.geb, hoch.geb))));
      neu(aus <= grenze + T ? {id: 'auslagen', name: 'Auslagenpauschale', verlangt: aus, hoechstens: grenze, farbe: 'gruen', text: 'Die Pauschale beträgt 20 % der Gebühr, höchstens 20 €. Das ist eingehalten.'}
        : {id: 'auslagen', name: 'Auslagenpauschale', verlangt: aus, hoechstens: grenze, farbe: 'rot', zuviel: aus - grenze, text: 'Die Pauschale beträgt 20 % der Gebühr, höchstens 20 €. Verlangt wird mehr.'});
    }
    // 3. Umsatzsteuer auf die Inkassokosten
    if (ust){
      const grenze = Math.round(0.19 * (gebSum + aus)), mehr = (gebSum + aus) && ust > grenze + T ? ust - grenze : 0;
      neu({id: 'ust', name: 'Umsatzsteuer auf die Inkassokosten', verlangt: ust, hoechstens: null, farbe: mehr ? 'rot' : 'gelb', zuviel: mehr, klaeren: ust - mehr,
        text: (mehr ? 'Die Umsatzsteuer ist höher als 19 % der Inkassokosten. ' : '') + 'Umsatzsteuer {schuldest du|schulden Sie} nur, wenn der Gläubiger sie nicht als Vorsteuer vom Finanzamt zurückbekommt. Bei Unternehmen als Gläubiger ist das selten. {Frag|Fragen Sie} nach.'});
    }
    // 4. Mahnkosten des Gläubigers (BGH, 26.06.2019, VIII ZR 95/18)
    if (mahn){
      const anz = Math.max(1, Math.min(20, Math.round(Number(e.mahnAnz) || 1))), frei = MAHNUNG * anz;
      neu(mahn <= frei + T ? {id: 'mahn', name: 'Mahnkosten des Gläubigers', verlangt: mahn, hoechstens: null, anz, farbe: 'gruen', text: 'Nicht mehr als 2,50 € je Mahnung. Verlangt werden dürfen nur die tatsächlichen Sachkosten wie Papier, Druck und Porto.'}
        : {id: 'mahn', name: 'Mahnkosten des Gläubigers', verlangt: mahn, hoechstens: frei, anz, farbe: 'rot', zuviel: mahn - frei, text: 'Für eine Mahnung darf der Gläubiger nur die tatsächlichen Sachkosten verlangen, also Papier, Druck und Porto. Der Bundesgerichtshof hat 2019 schon eine Pauschale von 2,50 € nicht gelten lassen. {Verlang|Verlangen Sie} einen Nachweis.'});
    }
    // 5. Gebühr für Ratenzahlung oder Vergleich (Nr. 1000 VV RVG, § 31b RVG)
    if (einigung){
      const g = mitSatz(volleGebuehr(Math.round(haupt / 2), false), 0.7), grenze = g.geb + g.aus;
      neu(einigung <= grenze + T ? {id: 'einigung', name: 'Gebühr für die Zahlungsvereinbarung', verlangt: einigung, hoechstens: grenze, farbe: 'gruen', text: 'Für eine Zahlungsvereinbarung ist höchstens eine 0,7-Gebühr aus der Hälfte der Forderung vorgesehen, dazu die Auslagenpauschale. Das ist eingehalten.'}
        : {id: 'einigung', name: 'Gebühr für die Zahlungsvereinbarung', verlangt: einigung, hoechstens: grenze, einigGeb: g.geb, farbe: 'rot', zuviel: einigung - grenze, text: 'Für eine Zahlungsvereinbarung ist höchstens eine 0,7-Gebühr aus der Hälfte der Forderung vorgesehen, dazu die Auslagenpauschale. Verlangt wird mehr.'});
    }
    // 6. Posten ohne hinterlegte Regel
    const offen = 'Für diesen Posten ist keine feste Regel hinterlegt. {Lass ihn dir|Lassen Sie ihn sich} erklären und belegen.';
    if (konto) neu({id: 'konto', name: 'Kontoführungsgebühr', verlangt: konto, farbe: 'gelb', klaeren: konto, text: offen});
    if (auskunft) neu({id: 'auskunft', name: 'Kosten für Auskünfte oder Adressermittlung', verlangt: auskunft, farbe: 'gelb', klaeren: auskunft, text: offen});
    if (zinsen) neu({id: 'zinsen', name: 'Zinsen', verlangt: zinsen, farbe: 'grau', text: 'Zinsen prüft der Kostenprüfer nicht. Gesetzlich sind es bei Verbrauchern 5 Prozentpunkte über dem Basiszinssatz im Jahr. Zinssatz und Zeitraum müssen in der Aufstellung stehen.'});
    // 7. Gesamtbetrag: was nicht aufgeschlüsselt ist
    const einzeln = gebSum + aus + ust + mahn + einigung + konto + auskunft + zinsen;
    if (gesamt && gesamt > haupt){
      const neben = gesamt - haupt;
      if (!einzeln){ const grenze = regel.geb + regel.aus;
        neu(neben <= grenze + T ? {id: 'neben', name: 'Zinsen und Kosten zusammen', verlangt: neben, hoechstens: grenze, farbe: 'gruen', text: 'Zinsen und Kosten zusammen liegen nicht über der üblichen Inkassovergütung von ' + euro(grenze) + '.'}
          : {id: 'neben', name: 'Zinsen und Kosten zusammen', verlangt: neben, hoechstens: grenze, farbe: 'gelb', klaeren: neben - grenze, text: 'Zinsen und Kosten zusammen liegen über der üblichen Inkassovergütung von ' + euro(grenze) + '. Darin können Zinsen und Mahnkosten stecken. Genauer wird die Prüfung, wenn {du|Sie} die einzelnen Beträge {einträgst|eintragen}.'}); }
      else if (neben - einzeln > 100) neu({id: 'rest', name: 'Nicht aufgeschlüsselt', verlangt: neben - einzeln, farbe: 'gelb', klaeren: neben - einzeln, text: 'Dieser Teil des Gesamtbetrags taucht in {deinen|Ihren} Angaben nicht auf. {Verlang|Verlangen Sie} eine Aufstellung aller Posten.'});
    }
    if (!posten.length) return {stand: STAND, basis, posten, zuviel: 0, klaeren: 0, verlangt: 0, farbe: 'grau'};
    const zuviel = posten.reduce((s, p) => s + p.zuviel, 0), klaeren = posten.reduce((s, p) => s + p.klaeren, 0);
    return {stand: STAND, basis, posten, zuviel, klaeren, verlangt: posten.reduce((s, p) => s + p.verlangt, 0), farbe: zuviel ? 'rot' : klaeren ? 'gelb' : 'gruen'};
  }

  /* Absätze für den Brief „Inkassokosten beanstanden“: je beanstandetem Posten ein Absatz.
     ton: 'sachlich' | 'bestimmt' | 'scharf'; recht: Vorschriften und Rechtsprechung nennen */
  function absaetze(kp, ton, recht){
    if (!kp) return [];
    const b = kp.basis, sachlich = ton === 'sachlich', aus = [];
    const zurueck = betrag => sachlich ? ' Ich bitte Sie, den Betrag entsprechend zu berichtigen.' : ' Den Mehrbetrag von ' + euro(betrag) + ' weise ich zurück.';
    const beleg = sachlich ? ' Ich bitte um Erläuterung und einen Nachweis.' : ' Erläutern und belegen Sie diesen Posten. Ohne Nachweis erkenne ich ihn nicht an.';
    kp.posten.filter(p => p.farbe === 'rot' || p.farbe === 'gelb').forEach(p => {
      let t = '';
      if (p.id === 'gebuehr'){
        t = (p.anwalt ? 'Inkasso- und Anwaltsvergütung: Sie berechnen zusammen ' : 'Inkassovergütung: Sie berechnen ') + euro(p.verlangt) + '.';
        if (recht) t += ' Inkassokosten sind höchstens in der Höhe zu erstatten, die einem Rechtsanwalt nach dem Rechtsanwaltsvergütungsgesetz zustünde (§ 13e Abs. 1 RDG).';
        if (p.anwalt) t += ' Sind ein Inkassodienstleister und ein Rechtsanwalt tätig geworden, sind die Kosten zusammen nur bis zu der Höhe zu erstatten, die bei Beauftragung allein eines Rechtsanwalts entstanden wäre' + (recht ? ' (§ 13f RDG).' : '.');
        const grund = recht ? ' (§ 13 RVG)' : '';
        if (b.lage === 'erst') t += ' Ich habe auf Ihre erste Zahlungsaufforderung hin gezahlt. In einem solchen einfachen Fall darf nur eine 0,5-Geschäftsgebühr gefordert werden' + (recht ? ' (Nr. 2300 VV RVG, Anmerkung Abs. 2)' : '') + '. Bei einer Hauptforderung von ' + euro(b.haupt) + ' beträgt die volle Gebühr ' + euro(b.voll) + grund + ', die 0,5-Gebühr also ' + euro(b.regelGeb) + '.';
        else if (b.lage === 'bestritten') t += ' Eine Gebühr über 1,3 kann nur gefordert werden, wenn die Tätigkeit umfangreich oder schwierig war' + (recht ? ' (Nr. 2300 VV RVG, Anmerkung Abs. 1)' : '') + '. Bei einer Hauptforderung von ' + euro(b.haupt) + ' beträgt die volle Gebühr ' + euro(b.voll) + grund + ', die 1,3-Gebühr also ' + euro(b.hochGeb) + '. Dazu, dass die Tätigkeit umfangreich oder schwierig war, haben Sie nichts dargelegt.';
        else t += ' Für eine unbestrittene Forderung ist das eine 0,9-Geschäftsgebühr' + (recht ? ' (Nr. 2300 VV RVG, Anmerkung Abs. 2)' : '') + '. Bei einer Hauptforderung von ' + euro(b.haupt) + ' beträgt die volle Gebühr ' + euro(b.voll) + grund + ', die 0,9-Gebühr also ' + euro(b.regelGeb) + '.'
          + (p.farbe === 'rot' ? ' Ihre Forderung übersteigt sogar den Höchstsatz von 1,3 (' + euro(b.hochGeb) + ').' : '') + ' Eine höhere Gebühr setzt voraus, dass die Tätigkeit besonders umfangreich oder besonders schwierig war. Dazu haben Sie nichts dargelegt.';
        t += zurueck(p.verlangt - b.regelGeb);
      } else if (p.id === 'auslagen') t = 'Auslagenpauschale: Sie berechnen ' + euro(p.verlangt) + '. Die Pauschale für Post und Telekommunikation beträgt 20 % der Gebühr, höchstens 20 €' + (recht ? ' (Nr. 7002 VV RVG)' : '') + ', hier also höchstens ' + euro(p.hoechstens) + '.' + zurueck(p.zuviel);
      else if (p.id === 'ust') t = 'Umsatzsteuer: Sie berechnen ' + euro(p.verlangt) + ' Umsatzsteuer auf die Inkassokosten.' + (p.zuviel ? ' Das ist mehr als 19 % dieser Kosten.' : '') + ' Ist Ihr Auftraggeber zum Vorsteuerabzug berechtigt, entsteht ihm durch die Umsatzsteuer kein Schaden, den ich ersetzen müsste' + (recht ? ' (§ 249 BGB). Enthalten Inkassokosten Umsatzsteuer, müssen Sie erklären, dass Ihr Auftraggeber sie nicht als Vorsteuer abziehen kann (§ 13a Abs. 1 Nr. 6 RDG)' : '') + '. ' + (sachlich ? 'Bitte teilen Sie mir mit, ob Ihr Auftraggeber zum Vorsteuerabzug berechtigt ist.' : 'Teilen Sie mir mit, ob Ihr Auftraggeber zum Vorsteuerabzug berechtigt ist. Bis dahin erkenne ich diesen Posten nicht an.');
      else if (p.id === 'mahn') t = 'Mahnkosten Ihres Auftraggebers: Sie berechnen ' + euro(p.verlangt) + (p.anz > 1 ? ' für ' + p.anz + ' Mahnungen' : '') + '. Zu ersetzen sind nur die tatsächlichen Sachkosten einer Mahnung wie Papier, Druck und Porto, nicht der allgemeine Verwaltungs- und Personalaufwand' + (recht ? ' (BGH, Urteil vom 26.06.2019, VIII ZR 95/18)' : '') + '.' + (sachlich ? ' Ich bitte um einen Nachweis der tatsächlich entstandenen Kosten.' : ' Weisen Sie die tatsächlich entstandenen Kosten nach. Bis dahin weise ich diesen Posten zurück.');
      else if (p.id === 'einigung') t = 'Gebühr für die Zahlungsvereinbarung: Sie berechnen ' + euro(p.verlangt) + '. Für eine Zahlungsvereinbarung fällt höchstens eine 0,7-Einigungsgebühr an' + (recht ? ' (Nr. 1000 VV RVG)' : '') + ', berechnet aus 50 % des Anspruchs' + (recht ? ' (§ 31b RVG)' : '') + '. Das sind hier ' + euro(p.einigGeb) + ', mit Auslagenpauschale höchstens ' + euro(p.hoechstens) + '.' + zurueck(p.zuviel);
      else if (p.id === 'konto') t = 'Kontoführungsgebühr: Sie berechnen ' + euro(p.verlangt) + '.' + beleg;
      else if (p.id === 'auskunft') t = 'Kosten für Auskünfte oder Adressermittlung: Sie berechnen ' + euro(p.verlangt) + '.' + beleg;
      else if (p.id === 'neben') t = 'Zinsen und Kosten: Über die Hauptforderung von ' + euro(b.haupt) + ' hinaus verlangen Sie ' + euro(p.verlangt) + ', ohne die Beträge aufzuschlüsseln. ' + (recht ? 'Inkassokosten sind höchstens in der Höhe zu erstatten, die einem Rechtsanwalt nach dem Rechtsanwaltsvergütungsgesetz zustünde (§ 13e Abs. 1 RDG). Für eine unbestrittene Forderung ist das eine 0,9-Geschäftsgebühr (Nr. 2300 VV RVG, Anmerkung Abs. 2) zuzüglich Auslagenpauschale (Nr. 7002 VV RVG), hier zusammen ' : 'Als Inkassovergütung sind hier höchstens ') + euro(p.hoechstens) + (recht ? '.' : ' angemessen.') + (sachlich ? ' Ich bitte Sie, den darüber hinausgehenden Betrag zu erläutern.' : ' Den darüber hinausgehenden Betrag kann ich nicht nachvollziehen.');
      else if (p.id === 'rest') t = 'Nicht aufgeschlüsselter Betrag: ' + euro(p.verlangt) + ' Ihres Gesamtbetrags sind keinem Posten zugeordnet.' + beleg;
      if (t) aus.push(t);
    });
    return aus;
  }

  const api = {STAND, euro, volleGebuehr, mitSatz, pruefe, absaetze};
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else wurzel.fnKosten = api;
})(typeof window !== 'undefined' ? window : globalThis);
