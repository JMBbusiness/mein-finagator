// Kopf für Angemeldete auf den Check-Seiten: derselbe Kopf wie im Bereich, mit Foto, „Mein Konto“ und der Reiterzeile.
window.fnKopf = function(k, aktiv){
  if (!k || !k.angemeldet || document.getElementById('ich')) return;
  const neu = (tag, attr, text) => { const e = document.createElement(tag); for (const n in (attr || {})) e.setAttribute(n, attr[n]); if (text != null) e.textContent = text; return e; };
  const kopf = document.querySelector('header.kopf'); if (!kopf) return;
  const post = (pfad, daten) => fetch('/konto/' + pfad, {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(daten)}).catch(() => null);
  // Kopf wie im Bereich
  kopf.classList.remove('hell'); document.body.classList.add('angemeldet'); const am = kopf.querySelector('.zum-anmelden'); if (am) am.remove();
  const bild = kopf.querySelector('img'); if (bild){ bild.src = '/logo/financial-navigator-emblem-dunkel.svg'; bild.alt = 'FinaGator'; }
  const marke = kopf.querySelector('.marke'); if (marke) marke.textContent = 'FinaGator';
  const h1 = kopf.querySelector('h1'), titel = h1 ? h1.textContent : '';
  if (h1) h1.id = 'kopf-titel';
  const ich = neu('div', {class: 'ich', id: 'ich'});
  const knopf = neu('button', {type: 'button', class: 'ich-knopf', id: 'ich-knopf', 'aria-haspopup': 'true', 'aria-expanded': 'false', 'aria-controls': 'ich-menue', 'aria-label': 'Mein Konto: Menü öffnen'});
  if (k.bild){ knopf.append(neu('img', {src: '/konto/bild?s=' + encodeURIComponent(k.bild), alt: ''})); }
  else knopf.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="8.2" r="4.2" fill="currentColor"/><path d="M3.5 21c0-4.7 3.8-7.6 8.5-7.6s8.5 2.9 8.5 7.6z" fill="currentColor"/></svg>';
  const wort = neu('button', {type: 'button', class: 'ich-wort', tabindex: '-1', 'aria-hidden': 'true'}, 'Mein Konto');
  const menue = neu('nav', {class: 'ich-menue', id: 'ich-menue', 'aria-label': 'Mein Konto', hidden: ''});
  menue.append(neu('div', {class: 'wer'}, k.vertretung ? 'Kundenkonto: ' + (k.vorname + ' ' + k.nachname).trim() : 'Angemeldet: ' + k.email));
  menue.append(neu('a', {href: '/#daten'}, 'Meine Daten'));
  const mg = neu('a', {href: '/#verein'}, 'Verein'); mg.append(neu('small', null, k.mitglied ? (k.mitglied_nr || 'Mitglied') : 'noch kein Mitglied')); menue.append(mg);
  if (k.admin) menue.append(neu('a', {href: '/#kunden'}, 'Kunden verwalten'), neu('a', {href: '/#impressum'}, 'Impressum bearbeiten'));
  menue.append(neu('a', {href: '/hinweise.html'}, 'Rechtliche Hinweise'));
  const ab = neu('button', {type: 'button'}, 'Abmelden'); ab.addEventListener('click', async () => { await post('abmelden', {}); location.href = '/'; }); menue.append(ab);
  const auf = offen => { menue.hidden = !offen; knopf.setAttribute('aria-expanded', String(offen)); };
  knopf.addEventListener('click', () => auf(menue.hidden)); wort.addEventListener('click', () => auf(menue.hidden));
  document.addEventListener('click', ev => { if (!ich.contains(ev.target)) auf(false); });
  document.addEventListener('keydown', ev => { if (ev.key === 'Escape' && !menue.hidden){ auf(false); knopf.focus(); } });
  ich.append(knopf, wort, menue); kopf.append(ich);
  // Reiterzeile
  const reiter = neu('nav', {class: 'reiter', 'aria-label': 'Bereiche'});
  [['uebersicht', 'Übersicht'], ['schufa', 'SCHUFA & Co.'], ['inkasso', 'INKASSO'], ['akte', 'Akte & Fristen'], ['wissen', 'Wissen']].forEach(([id, name]) => {
    const a = neu('a', {href: '/#' + id}, name); if (id === aktiv) a.setAttribute('aria-current', 'page'); reiter.append(a); });
  kopf.after(reiter);
  // Support: Knopf unten rechts, öffnet das Support-Fenster im Konto
  const sup = neu('a', {class: 'sup-knopf', href: '/#support'}); sup.append(neu('span', {'aria-hidden': 'true'}, '?'), ' Support'); document.body.append(sup);
  let nach = reiter;
  // Arbeit im Kundenkonto
  if (k.vertretung){
    const leiste = neu('div', {class: 'adminleiste vertretung', role: 'group', 'aria-label': 'Arbeit im Kundenkonto'}), text = neu('span');
    text.append(neu('b', null, 'Kundenkonto: ' + (k.vorname + ' ' + k.nachname).trim() + '.'), ' Alles, was Sie hier eintragen, liegt im Konto dieses Kunden.');
    const zurueck = neu('button', {type: 'button'}, 'Zurück zu meinem Konto'); zurueck.addEventListener('click', async () => { await post('kunden', {aktion: 'zurueck'}); location.href = '/#kunden'; });
    leiste.append(text, zurueck); nach.after(leiste); nach = leiste;
  }
  if (titel) nach.after(neu('p', {class: 'seitentitel', 'aria-hidden': 'true'}, titel));
  // Die alte Zeile „Angemeldet … Zurück zu Mein Bereich“ entfällt, der Speicherhinweis bleibt.
  const alt = document.getElementById('konto-leiste');
  if (alt){ const wer = document.getElementById('konto-wer'); if (wer) wer.hidden = true; const l = alt.querySelector('a'); if (l) l.hidden = true; }
};
