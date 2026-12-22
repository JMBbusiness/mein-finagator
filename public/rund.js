// Runder Einstieg: das Logo als großer Knopf, während der Auswertung mit Sanduhr in der Mitte, danach mit der Ampel als Ring.
// Das Logo steht dabei immer still, nur die Sanduhr kippt. Der dünne Strich außen läuft in einer Minute einmal herum und beginnt dann neu.
window.fnRund = function(wo, art){
  const UMFANG = 716.3, MINUTE = 60, SAND = 4.8, KIPP = 1.2, TAKT = SAND + KIPP;
  const AMPEL = {rot:'#d8434a', gelb:'#e9b437', gruen:'#2e8b57'};
  const ring = (a, m, k) => '<img class="r-ring r-' + a + ' ' + k + '" src="/logo/ring-' + a + 'help-' + m + '.svg" alt="" width="300" height="300">';
  wo.innerHTML = '<span class="r-scheibe"></span>'
    + '<svg class="r-minute" viewBox="0 0 240 240"><circle class="r-spur" cx="120" cy="120" r="114"/><circle class="r-lauf" cx="120" cy="120" r="114" transform="rotate(-90 120 120)" stroke-dasharray="1 ' + UMFANG + '"/></svg>'
    + '<svg class="r-ampelring" viewBox="0 0 240 240"></svg>'
    + '<span class="r-band">' + ['schufa','inkasso'].map(a => ring(a, 'hell', 'nur-hell') + ring(a, 'dunkel', 'nur-dunkel')).join('') + '</span>'
    + '<svg class="r-mitte r-figur" viewBox="0 0 200 200"><g transform="translate(57 35.5) scale(.86)"><g fill="none" stroke-linecap="round" stroke-linejoin="round"><path class="r-g" d="M18 54V124" stroke-width="15"/><path class="r-b" d="M82 54V124" stroke-width="15"/><path class="r-g" d="M18 74L58 82" stroke-width="13"/><path class="r-b" d="M82 74L44 82" stroke-width="13"/><path class="r-g" d="M40 73L52 72" stroke-width="6.5"/><path class="r-g" d="M51 77L50 87.5M57 76.4L56 87" stroke-width="2"/></g><circle class="r-gf" cx="18" cy="30" r="11.5"/><circle class="r-bf" cx="82" cy="30" r="11.5"/></g></svg>'
    + '<svg class="r-mitte r-plus" viewBox="0 0 200 200"><g fill="none" stroke-linejoin="round" stroke-linecap="round"><path class="r-b" d="M80 62H108L126 80V134A5 5 0 0 1 121 139H80A5 5 0 0 1 75 134V67A5 5 0 0 1 80 62ZM107 62V76A5 5 0 0 0 112 81H126" stroke-width="5"/><path class="r-g" d="M100.5 94V122M86.5 108H114.5" stroke-width="6"/></g></svg>'
    + '<svg class="r-mitte r-uhr" viewBox="0 0 200 200"><defs><clipPath id="r-oben"><path d="M100 99C97 92 76 90 76 72A24 24 0 0 1 124 72C124 90 103 92 100 99Z"/></clipPath><clipPath id="r-unten"><path d="M100 101C97 108 76 110 76 128A24 24 0 0 0 124 128C124 110 103 108 100 101Z"/></clipPath></defs>'
    + '<g clip-path="url(#r-oben)"><rect class="r-gf" x="70" y="58" width="60" height="42"/></g><g clip-path="url(#r-unten)"><rect class="r-gf" x="70" y="154" width="60" height="0"/></g><path class="r-g r-strahl" d="M100 97V151" stroke-width="2"/>'
    + '<path class="r-b" d="M98 100C96 92 74 90 74 71A26 26 0 0 1 126 71C126 90 104 92 102 100C104 108 126 110 126 129A26 26 0 0 1 74 129C74 110 96 108 98 100Z" fill="none" stroke-width="4.5" stroke-linejoin="round"/></svg>';
  wo.querySelectorAll('svg,.r-scheibe,.r-band').forEach(x => x.setAttribute('aria-hidden', 'true'));
  const q = s => wo.querySelector(s), band = q('.r-band'), uhr = q('.r-uhr'), lauf = q('.r-lauf'), strahl = q('.r-strahl'), sand = uhr.querySelectorAll('rect');
  const ruhig = matchMedia('(prefers-reduced-motion: reduce)');
  let bild = 0;
  const setz = (e, y, h) => { e.setAttribute('y', y); e.setAttribute('height', Math.max(0, h)); };
  // p: wie viel Sand durch ist, e: wie weit die Uhr gekippt ist, kopf: die Uhr steht gerade andersherum
  function rinnt(kopf, p, e){
    if (!kopf){ setz(sand[0], 58 + 42*p, 42 - 42*p); setz(sand[1], 154 - 42*p - 12*e, 42*p); }
    else { setz(sand[1], 100, 42 - 42*p); setz(sand[0], 46 + 12*e, 42*p); }
    strahl.setAttribute('d', kopf ? 'M100 103V49' : 'M100 97V151'); strahl.style.opacity = p > .01 && p < .97 ? 1 : 0;
  }
  const weich = k => k < .5 ? 4*k*k*k : 1 - Math.pow(-2*k + 2, 3)/2;
  const R = {
    art(a){ wo.dataset.art = a; },
    // Mitte: 'figur', 'plus' oder 'uhr'
    zeig(m){ wo.dataset.mitte = m; if (m !== 'uhr'){ cancelAnimationFrame(bild); bild = 0; } },
    // Ring als Ampel: je Farbe ein Stück, ohne Farben kein Ring
    ampel(farben){
      const s = q('.r-ampelring'), n = farben.length; s.textContent = ''; wo.classList.toggle('mit-ampel', n > 0);
      const stueck = 360/n, luecke = n > 1 ? Math.min(8, stueck*.28) : 0;
      farben.forEach((f, i) => { const c = document.createElementNS('http://www.w3.org/2000/svg', 'circle'), lang = UMFANG*(stueck - luecke)/360;
        for (const [k, v] of [['cx',120],['cy',120],['r',114],['stroke', AMPEL[f] || '#8b9199'],['stroke-dasharray', n > 1 ? lang + ' ' + (UMFANG - lang) : 'none'],['transform','rotate(' + (-90 + i*stueck + luecke/2) + ' 120 120)']]) c.setAttribute(k, v); s.append(c); });
    },
    // Sanduhr läuft, bis zeig() etwas anderes setzt
    laeuft(){
      R.ampel([]); R.zeig('uhr'); cancelAnimationFrame(bild); const t0 = performance.now();
      const schritt = jetzt => { const t = Math.max(0, jetzt - t0)/1000, n = Math.floor(t/TAKT), x = t - n*TAKT, e = weich(Math.max(0, x - SAND)/KIPP), still = ruhig.matches, kopf = n%2===1 && !still;
        uhr.style.transform = still ? '' : 'rotate(' + 180*((n%2) + e) + 'deg)'; rinnt(kopf, Math.min(1, x/SAND), still ? 0 : e);
        lauf.setAttribute('stroke-dasharray', Math.max(1, UMFANG*(t%MINUTE)/MINUTE) + ' ' + UMFANG); bild = requestAnimationFrame(schritt); };
      schritt(t0);
    },
    // eine ganze Drehung des Logos beim Start, danach steht die Schrift wieder gerade
    drehe(){ return ruhig.matches || !band.animate ? Promise.resolve() : band.animate([{transform:'rotate(0deg)'}, {transform:'rotate(360deg)'}], {duration:750, easing:'cubic-bezier(.65,0,.35,1)'}).finished.catch(() => {}); }
  };
  R.art(art); R.zeig('figur'); return R;
};
// Waagerechte Ampel: drei Lampen mit Anzahl oder, bei einem einzelnen Ergebnis, nur eine leuchtet
window.fnLampen = function(zahlen, namen, an){
  const d = document.createElement('div'), k = document.createElement('div'); d.className = 'r-lampen'; k.className = 'r-kasten'; d.append(k);
  ['rot','gelb','gruen'].forEach((f, i) => { const l = document.createElement('span'), t = document.createElement('small'), leer = zahlen ? !zahlen[f] : an !== f;
    l.className = 'r-lampe ' + f + (leer ? ' aus' : ''); if (zahlen) l.textContent = zahlen[f]; else l.setAttribute('aria-hidden', 'true'); if (!leer) t.className = 'an'; t.textContent = namen[i]; k.append(l); d.append(t); });
  return d;
};
