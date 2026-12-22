// INKASSO-Check: die Regeln der Auswertung. Geladen vom Check (/inkassohelp/) und von „Meine Akte“,
// damit beide aus denselben Angaben dasselbe Ergebnis zeigen. Texte mit {du-Form|Sie-Form}.
(function (welt) {
  const zeig = d => d.toLocaleDateString('de-DE', {day: '2-digit', month: '2-digit', year: 'numeric'});
  const euro = c => (c / 100).toLocaleString('de-DE', {minimumFractionDigits: 2, maximumFractionDigits: 2}) + ' €';
  const tagAus = s => { if (!s) return null; if (s instanceof Date) return s; const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s)); return m ? new Date(+m[1], +m[2] - 1, +m[3], 12) : null; };
  const FARBEN = {rot: 'Rot', gelb: 'Gelb', gruen: 'Grün'};
  const BEDEUTUNG = {rot: 'jetzt handeln', gelb: 'prüfen und klären', gruen: 'in Ordnung'};

  // Gebührentabelle und Kostenprüfer: gemeinsamer Baustein /kosten.js (muss vorher geladen sein)
  const KOSTEN = typeof module !== 'undefined' && module.exports ? require('./kosten.js') : welt.fnKosten;

  // Die einzelnen Punkte der Auswertung. f: Angaben aus dem Schreiben (Beträge in Cent, datum und frist als Date), a: Antworten auf die vier Fragen.
  function auswerten(f, a, heute) {
    const k = [], wert = f.haupt || f.gesamt, wer = f.inkasso || 'das Inkassobüro';
    // Post vom Gericht
    if (a.titel === 'mb') k.push({farbe: 'rot', art: 'gericht', thema: 'Mahnbescheid', z: 'Widerspruch innerhalb von zwei Wochen ab Zustellung', weil: 'ein Mahnbescheid vorliegt und die Frist für den Widerspruch nur zwei Wochen beträgt',
      jetzt: 'Jetzt handeln: Widerspruch gegen den Mahnbescheid, mit dem beiliegenden Formular beim Mahngericht.',
      text: 'Gegen einen Mahnbescheid {kannst du|können Sie} innerhalb von zwei Wochen ab Zustellung Widerspruch einlegen, mit dem beiliegenden Formular beim Mahngericht. Ein Brief an ' + wer + ' ersetzt den Widerspruch nicht.'});
    if (a.titel === 'vb') k.push({farbe: 'rot', art: 'gericht', thema: 'Vollstreckungsbescheid oder Urteil', z: 'Einspruch prüfen, Frist zwei Wochen ab Zustellung', weil: 'ein Vollstreckungsbescheid oder ein Urteil vorliegt und die Frist für den Einspruch nur zwei Wochen beträgt',
      jetzt: 'Jetzt handeln: Einspruch prüfen und anwaltlichen Rat oder eine Schuldnerberatung einschalten.',
      text: 'Gegen einen Vollstreckungsbescheid ist innerhalb von zwei Wochen ab Zustellung Einspruch möglich. Danach kann vollstreckt werden. {Hol dir|Holen Sie sich} jetzt anwaltlichen Rat oder {geh|gehen Sie} zu einer Schuldnerberatung. Der Brief aus diesem Check reicht dafür nicht.'});
    // Die Forderung selbst
    if (a.kennen === 'nein') k.push({farbe: 'rot', art: 'forderung', thema: 'Forderung', z: 'unbekannt: bestreiten und Nachweise verlangen', weil: '{du|Sie} angegeben {hast|haben}, dass {du|Sie} die Forderung nicht {kennst|kennen}',
      text: 'Nach {deinen|Ihren} Angaben {kennst du|kennen Sie} die Forderung nicht. Dann {bestreitest du|bestreiten Sie} sie schriftlich und {verlangst|verlangen} die Nachweise: Vertrag oder Bestellung, Rechnung, Mahnungen und eine Aufstellung aller Beträge. Eine bestrittene Forderung darf nicht ohne Weiteres an Auskunfteien gemeldet werden.'});
    else if (a.kennen === 'hoehe') k.push({farbe: 'gelb', art: 'forderung', thema: 'Forderung', z: 'Betrag stimmt nicht: Aufstellung verlangen', weil: '{du|Sie} angegeben {hast|haben}, dass der Betrag nicht stimmt',
      text: 'Nach {deinen|Ihren} Angaben stimmt der Betrag nicht. Dann {bestreitest du|bestreiten Sie} die Höhe schriftlich und {verlangst|verlangen} eine Aufstellung, getrennt nach Hauptforderung, Zinsen und Kosten.'});
    else if (a.kennen === 'bezahlt') k.push({farbe: 'rot', art: 'forderung', thema: 'Forderung', z: 'schon bezahlt: Beleg schicken', weil: '{du|Sie} angegeben {hast|haben}, dass die Forderung schon bezahlt ist',
      text: 'Nach {deinen|Ihren} Angaben ist die Forderung bezahlt. Dann {schickst du|schicken Sie} den Zahlungsbeleg an ' + wer + ' und {verlangst|verlangen} die schriftliche Bestätigung, dass die Sache erledigt ist.'});
    else k.push({farbe: 'gruen', art: 'forderung', thema: 'Forderung', z: 'stimmt nach {deinen|Ihren} Angaben',
      text: 'Nach {deinen|Ihren} Angaben besteht die Forderung. Dann geht es noch darum, ob die Kosten stimmen und wie {du zahlst|Sie zahlen}. {Kannst du|Können Sie} nicht alles auf einmal zahlen, ist ein Vorschlag für Raten oder einen Vergleich möglich.'});
    // Zahlungsfrist
    if (f.frist && a.titel === 'nein') {
      const tage = Math.round((f.frist - heute) / 864e5), st = tage < 0 ? 'seit ' + (-tage === 1 ? 'einem Tag' : -tage + ' Tagen') + ' abgelaufen' : tage === 0 ? 'endet heute' : 'noch ' + (tage === 1 ? 'ein Tag' : tage + ' Tage');
      k.push({farbe: tage <= 3 ? 'rot' : 'gelb', art: 'frist', thema: 'Zahlungsfrist', z: zeig(f.frist) + ', ' + st, weil: tage < 0 ? 'die Zahlungsfrist aus dem Schreiben am ' + zeig(f.frist) + ' abgelaufen ist' : 'die Zahlungsfrist aus dem Schreiben am ' + zeig(f.frist) + ' endet',
        text: a.kennen === 'ja' ? 'Bis zu diesem Tag verlangt ' + wer + ' die Zahlung.' : 'Bis zu diesem Tag verlangt ' + wer + ' die Zahlung. {Antworte|Antworten Sie} vorher schriftlich und so, dass {du|Sie} den Versand nachweisen {kannst|können}, am besten per Einschreiben.'});
    }
    // Kosten: der Kostenprüfer rechnet Posten für Posten
    if (wert) {
      const lage = (a.kennen === 'nein' || a.kennen === 'hoehe') ? 'bestritten' : f.erst ? 'erst' : 'normal';
      const kp = KOSTEN.pruefe({haupt: wert, gesamt: f.haupt ? f.gesamt : 0, gebuehr: f.gebuehr, auslagen: f.auslagen, ust: f.ust, mahn: f.mahn, mahnAnz: f.mahnAnz, konto: f.konto, auskunft: f.auskunft, einigung: f.einigung, anwalt: f.anwalt, zinsen: f.zinsen, lage});
      const regel = KOSTEN.mitSatz(kp.basis.voll, kp.basis.satz), grenze = regel.geb + regel.aus, satzText = String(kp.basis.satz).replace('.', ',');
      const r = !kp.posten.length ? {farbe: 'grau', z: 'übliche Obergrenze ' + euro(grenze), text: 'So viel dürfte ' + wer + ' hier höchstens an Gebühr und Auslagen verlangen. Für die Prüfung {trag|tragen Sie} bei den Angaben den Gesamtbetrag oder die einzelnen Kosten ein.'}
        : kp.zuviel ? {farbe: 'rot', z: euro(kp.zuviel) + ' zu viel verlangt' + (kp.klaeren ? ', weitere ' + euro(kp.klaeren) + ' zu klären' : ''), weil: 'nach den festen Regeln ' + euro(kp.zuviel) + ' zu viel an Kosten verlangt werden', text: 'Nach den festen Regeln werden ' + euro(kp.zuviel) + ' zu viel verlangt.' + (kp.klaeren ? ' Weitere ' + euro(kp.klaeren) + ' sind zu klären.' : '') + ' {Beanstande|Beanstanden Sie} die Kosten schriftlich.'}
        : kp.klaeren ? {farbe: 'gelb', z: euro(kp.klaeren) + ' zu klären', weil: 'bei ' + euro(kp.klaeren) + ' an Kosten offen ist, ob {du|Sie} sie {schuldest|schulden}', text: 'Bei ' + euro(kp.klaeren) + ' ist offen, ob {du|Sie} sie {schuldest|schulden}. {Lass dir|Lassen Sie sich} diese Posten erklären und belegen.'}
        : {farbe: 'gruen', z: euro(kp.verlangt) + ' verlangt, im üblichen Rahmen', text: 'Die eingetragenen Kosten liegen im üblichen Rahmen. Geschuldet sind sie nur, wenn die Forderung besteht und {du|Sie} in Verzug {warst|waren}.'};
      if (lage === 'bestritten' && kp.posten.length) r.text += ' Weil {du|Sie} die Forderung {bestreitest|bestreiten}, gilt die niedrigere 0,9-Grenze nicht; geprüft wird gegen die 1,3-Gebühr.';
      r.art = 'kosten'; r.thema = 'Inkassokosten'; r.kosten = kp; r.lage = lage; r.zusatz = 'Kostenprüfer, Regeln Stand ' + KOSTEN.STAND;
      r.zeilen = [['Hauptforderung als Grundlage', euro(wert)], ['Volle Gebühr nach § 13 RVG', euro(kp.basis.voll)], ['Obergrenze hier: ' + satzText + '-Gebühr plus Auslagen', euro(grenze)]]; k.push(r);
    }
    // Verzug
    if (a.mahnung === 'nein' && a.titel === 'nein') k.push({farbe: 'gelb', art: 'verzug', thema: 'Mahnung', z: 'keine Mahnung erhalten: Nachweis verlangen', weil: '{du|Sie} nach {deinen|Ihren} Angaben keine Mahnung des Gläubigers erhalten {hast|haben}',
      text: 'Inkassokosten {schuldest du|schulden Sie} nur, wenn {du|Sie} in Verzug {warst|waren}. Verzug tritt meist durch eine Mahnung ein oder 30 Tage nach einer Rechnung, die darauf hinweist. {Verlang|Verlangen Sie} den Nachweis der Rechnung und der Mahnungen.'});
    // Verjährung
    if (f.jahr && a.titel === 'nein') {
      const ende = new Date(f.jahr + 3, 11, 31, 12);
      if (heute > ende) k.push({farbe: 'gelb', art: 'verjaehrung', thema: 'Verjährung', z: 'könnte seit ' + zeig(ende) + ' verjährt sein', weil: 'die Forderung aus ' + f.jahr + ' verjährt sein könnte',
        text: 'Forderungen aus Rechnungen verjähren in der Regel drei Jahre nach dem Ende des Jahres, in dem sie fällig wurden. Diese Frist wäre abgelaufen. Sie kann aber unterbrochen worden sein, etwa durch ein Anerkenntnis, eine Teilzahlung oder einen Mahnbescheid. Die Verjährung zählt nur, wenn {du dich|Sie sich} ausdrücklich darauf {berufst|berufen}.'});
      else k.push({farbe: 'grau', art: 'verjaehrung', thema: 'Verjährung', z: 'frühestens nach dem ' + zeig(ende), text: 'Forderungen aus Rechnungen verjähren in der Regel drei Jahre nach dem Ende des Jahres, in dem sie fällig wurden. Bis dahin ist die Forderung nicht verjährt.'});
    }
    const rang = {rot: 0, gelb: 1, gruen: 2, grau: 3};
    return k.map((x, i) => [x, i]).sort((p, q) => rang[p[0].farbe] - rang[q[0].farbe] || p[1] - q[1]).map(p => p[0]);
  }

  // Gespeicherte Form eines Checks: nur die Angaben, Daten als JJJJ-MM-TT. Das Ergebnis wird daraus immer neu gerechnet.
  function ergebnis(c, heute) {
    if (!c || !c.f || !c.a) return null;
    heute = heute || new Date(); heute = new Date(heute.getFullYear(), heute.getMonth(), heute.getDate(), 12);
    const f = Object.assign({}, c.f, {datum: tagAus(c.f.datum), frist: tagAus(c.f.frist)}), a = c.a, alle = auswerten(f, a, heute), nur = c.nur === true, karten = nur ? alle.filter(x => x.art === 'kosten') : alle;   // nur: allein der Kostenprüfer, ohne die vier Fragen
    const farbe = karten.some(x => x.farbe === 'rot') ? 'rot' : karten.some(x => x.farbe === 'gelb') ? 'gelb' : 'gruen';
    const grund = karten.find(x => x.farbe === farbe && x.weil), gericht = karten.find(x => x.art === 'gericht'), kosten = karten.find(x => x.art === 'kosten');
    // Ein Brief für alles: Die Antwort auf „Kennen Sie die Forderung?“ bestimmt den Brief, alles Weitere kommt als Absatz hinein.
    let brief = null;
    if (!gericht) {
      const kHoch = !!kosten && !!kosten.kosten && (kosten.kosten.zuviel > 0 || kosten.kosten.klaeren > 0), verzug = karten.some(x => x.art === 'verzug'), verj = a.kennen !== 'bezahlt' && karten.some(x => x.art === 'verjaehrung' && x.farbe === 'gelb');
      const art = nur ? (kHoch ? 'kosten' : '') : a.kennen === 'nein' ? 'bestreiten' : a.kennen === 'hoehe' ? 'hoehe' : a.kennen === 'bezahlt' ? 'bezahlt' : (kHoch || verzug || verj) ? 'kosten' : '';
      if (art) {
        const titel = art === 'bestreiten' ? 'Forderung bestreiten und Nachweise verlangen' : art === 'hoehe' ? 'Höhe bestreiten und Forderungsaufstellung verlangen' : art === 'bezahlt' ? 'Zahlung nachweisen und Erledigung bestätigen lassen'
          : (kHoch || verzug) ? 'Inkassokosten beanstanden' : 'Einrede der Verjährung erheben';
        const inhalt = [];
        if (art === 'bestreiten' || art === 'hoehe') inhalt.push('die Aufstellung aller Beträge');
        if (kHoch && art !== 'kosten') inhalt.push('die Berichtigung der Kosten');
        if (verzug) inhalt.push('den Nachweis von Rechnung und Mahnungen');
        inhalt.push('die Auskunft über {deine|Ihre} Daten und darüber, wohin gemeldet wurde');
        brief = {art, titel, kosten: kHoch, verzug, verj, inhalt, auchVerj: verj && titel !== 'Einrede der Verjährung erheben', lage: kosten ? kosten.lage : 'normal', jahr: f.jahr || null};
      }
    }
    const bisFrist = f.frist && f.frist >= heute ? ' Am besten vor dem ' + zeig(f.frist) + '.' : '';
    const jetzt = gericht ? gericht.jetzt : brief ? '{Schick|Schicken Sie} jetzt den Brief „' + brief.titel + '“.' + bisFrist
      : farbe === 'gruen' ? 'Nach {deinen|Ihren} Angaben ist nichts zu beanstanden.' : 'Es gibt ' + (karten.filter(x => x.farbe === farbe).length === 1 ? 'einen Punkt' : 'mehrere Punkte') + ', den {du|Sie} klären {solltest|sollten}.';
    const titel = {rot:'Jetzt handeln', gelb:'Das ist noch zu klären', gruen:'Das sieht in Ordnung aus'}[farbe];
    const warum = grund && grund.weil ? 'Warum? Weil ' + grund.weil + '.' : '';
    return {farbe, titel, warum, name: FARBEN[farbe], bedeutung: BEDEUTUNG[farbe], weil: grund ? grund.weil : '', jetzt, karten, brief, gericht: !!gericht, nur, kosten: kosten ? kosten.kosten : null};
  }

  // Die Ampel als Bild. farbe: rot, gelb, gruen oder leer (aus)
  function ampelBild(farbe, h) {
    const f = {rot: '#e5332a', gelb: '#f5c400', gruen: '#35b34a'};
    return '<svg class="amp" viewBox="0 0 30 78" height="' + h + '" width="' + Math.round(h * 30 / 78) + '" role="img" aria-label="Ampel: ' + (FARBEN[farbe] || 'aus') + '"><rect x="1" y="1" width="28" height="76" rx="5" fill="#55595f" stroke="#1d1f22" stroke-width="2"/>'
      + ['rot', 'gelb', 'gruen'].map((c, i) => '<circle cx="15" cy="' + (15 + i * 24) + '" r="9.5" fill="' + (c === farbe ? f[c] : '#8b9199') + '" stroke="#1d1f22" stroke-width="2"/>' + (c === farbe ? '<ellipse cx="12" cy="' + (11 + i * 24) + '" rx="4" ry="2.6" fill="#fff" opacity=".45"/>' : '')).join('') + '</svg>';
  }

  const api = {auswerten, ergebnis, ampelBild, FARBEN, BEDEUTUNG};
  if (typeof module !== 'undefined') module.exports = api; else welt.InkassoCheck = api;
})(typeof window !== 'undefined' ? window : this);
