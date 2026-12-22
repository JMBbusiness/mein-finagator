// Vor dem Ergebnis: Name und E-Mail-Adresse. Das Ergebnis erscheint nicht auf der Seite, der Link dazu kommt per E-Mail.
// o: {art, an, anrede(), setzeAnrede(a), daten(), gesendet(email), offen(), zurueck:{text, tun}}
window.fnTor = function(wo, o){
  const an = o.an, $ = n => wo.querySelector('[data-n="' + n + '"]'); let email = '', laeuft = false, wahl = '';
  const neu = (t, k, txt) => { const e = document.createElement(t); if (k) e.className = k; if (txt) e.textContent = txt; return e; };
  function formular(){
    const alt = {}; ['vor','nach','mail'].forEach(n => { alt[n] = $(n) ? $(n).value : ''; }); const tippsAlt = $('tipps') ? $('tipps').checked : false;
    if (!wahl) wahl = o.anrede() || '';
    wo.innerHTML = '<h2 id="h-tor"></h2><form novalidate><div class="inhalt"><p data-n="text"></p><div class="reihe3">'
      + '<div class="f" role="radiogroup" aria-labelledby="t-tor-anrede"><span class="etikett" id="t-tor-anrede">Anrede</span><div class="wahl"><label><input type="radio" name="tor-anrede" value="du">Du</label><label><input type="radio" name="tor-anrede" value="sie">Sie</label></div></div>'
      + '<label>Vorname<input data-n="vor" type="text" autocomplete="given-name" maxlength="40"></label><label>Nachname<input data-n="nach" type="text" autocomplete="family-name" maxlength="60"></label></div>'
      + '<label class="tor-mail">E-Mail-Adresse<input data-n="mail" type="email" autocomplete="email" inputmode="email" maxlength="200" placeholder="name@beispiel.de"></label>'
      + '<label class="haken"><input data-n="tipps" type="checkbox"> <span data-n="tipps-text"></span></label><p class="klein" data-n="klein"></p></div>'
      + '<div class="aktionen"><p class="fehler" data-n="fehler" role="alert"></p>' + (o.zurueck ? '<button type="button" class="zweit" data-n="zurueck"></button>' : '') + '<button type="submit" data-n="los"></button></div></form>';
    ['vor','nach','mail'].forEach(n => { $(n).value = alt[n] || (n === 'mail' ? email : ''); }); $('tipps').checked = tippsAlt;
    wo.querySelectorAll('[name="tor-anrede"]').forEach(r => { r.checked = r.value === wahl; r.addEventListener('change', () => { wahl = r.value; o.setzeAnrede(wahl); texte(); }); });
    wo.querySelector('form').addEventListener('submit', ev => { ev.preventDefault(); senden(); });
    if (o.zurueck) $('zurueck').addEventListener('click', o.zurueck.tun);
    texte();
  }
  // Bis zum Absenden steht die Anrede nicht fest: Dieses Formular spricht immer per Sie an.
  const sie = s => s.replace(/\{([^|{}]*)\|([^|{}]*)\}/g, '$2');
  function texte(){
    wo.querySelector('h2').textContent = sie('Wohin geht {dein|Ihr} Ergebnis?');
    $('text').textContent = sie('{Du bekommst|Sie bekommen} einen Link per E-Mail. Damit {öffnest du dein|öffnen Sie Ihr} Ergebnis. Das ist kostenlos.');
    $('tipps-text').textContent = sie('Senden Sie mir auch Tipps zu SCHUFA und INKASSO per E-Mail. Abmelden geht jederzeit. (freiwillig)');
    $('klein').textContent = ''; $('klein').append(sie('Damit der Link funktioniert, speichern wir {deine|Ihre} Angaben und das Ergebnis 30 Tage. Mehr dazu unter '));
    const l = neu('a', '', 'Datenschutz'); l.href = '/datenschutz.html'; $('klein').append(l, '.');
    if (o.zurueck) $('zurueck').textContent = sie(o.zurueck.text); $('los').textContent = 'Ergebnis per E-Mail schicken';
  }
  const fehler = t => { $('fehler').textContent = sie(t); };
  async function senden(){
    if (laeuft) return; const vor = $('vor').value.trim(), nach = $('nach').value.trim(), mail = $('mail').value.trim();
    if (!wahl) return fehler('{Wähl|Wählen Sie} bitte „Du“ oder „Sie“.');
    if (!vor) return fehler('{Trag|Tragen Sie} bitte {deinen|Ihren} Vornamen ein.');
    if (wahl === 'sie' && !nach) return fehler('Für die Anrede per Sie tragen Sie bitte auch Ihren Nachnamen ein.');
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(mail)) return fehler('{Trag|Tragen Sie} bitte eine gültige E-Mail-Adresse ein, zum Beispiel name@beispiel.de.');
    fehler(''); laeuft = true; $('los').disabled = true; $('los').textContent = 'Wird verschickt …';
    const a = await fetch('/konto/ergebnis', {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json'}, body: JSON.stringify({art:o.art, anrede:wahl, vorname:vor, nachname:nach, email:mail, tipps:$('tipps').checked, check:o.daten()})})
      .then(async r => ({ok:r.ok, d: await r.json().catch(() => ({}))})).catch(() => ({ok:false, d:{}}));
    laeuft = false; $('los').disabled = false; $('los').textContent = 'Ergebnis per E-Mail schicken';
    if (!a.ok) return fehler({zuviel:'Das waren gerade zu viele Versuche. {Warte|Warten Sie} bitte eine Stunde.', email:'Diese E-Mail-Adresse können wir nicht verwenden. {Prüf|Prüfen Sie} sie bitte noch einmal.', name:'{Trag|Tragen Sie} bitte nur {deinen|Ihren} Namen ein, ohne Zahlen und Sonderzeichen.'}[a.d.fehler]
      || 'Die E-Mail ließ sich gerade nicht verschicken. {Versuch|Versuchen Sie} es bitte in ein paar Minuten noch einmal.');
    email = mail; const form = wo.querySelector('form'); form.hidden = true; if ($('fertig')) $('fertig').remove();
    const box = neu('div'), i = neu('div', 'inhalt'), k = neu('div', 'aktionen'), b = neu('button', 'zweit', 'Adresse ändern oder noch einmal senden'); box.dataset.n = 'fertig'; b.type = 'button';
    wo.querySelector('h2').textContent = 'Nichts angekommen?';
    i.append(neu('p', '', an('Die E-Mail kommt von service@finagator.com und ist meist nach einer Minute da. {Sieh|Sehen Sie} bitte auch im Spam-Ordner nach.')));
    b.addEventListener('click', () => { box.remove(); form.hidden = false; texte(); o.offen(); $('mail').focus(); }); k.append(b); box.append(i, k); wo.append(box); o.gesendet(mail);
  }
  return {zeig(){ if (!wo.querySelector('form')) formular(); wo.hidden = false; }, weg(){ wo.hidden = true; }, neu(){ wo.textContent = ''; }};
};
// Link aus der E-Mail: holt das gespeicherte Ergebnis. Gibt {da:false} zurück, wenn kein Link vorliegt.
window.fnErgebnisLink = async function(){
  addEventListener('hashchange', () => { if (location.hash.startsWith('#ergebnis=')) location.reload(); });
  const m = /^#ergebnis=([\w-]{20,})$/.exec(location.hash); if (!m) return {da:false};
  const a = await fetch('/konto/ergebnis-lesen', {method:'POST', cache:'no-store', credentials:'same-origin', headers:{'Content-Type':'application/json'}, body: JSON.stringify({token:m[1]})}).then(async r => ({s:r.status, d: await r.json().catch(() => null)})).catch(() => ({s:0, d:null}));
  return {da:true, ok:a.s === 200 && !!a.d, abgelaufen:a.s === 404, d:a.d};
};
