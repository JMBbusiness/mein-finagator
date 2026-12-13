#!/usr/bin/env python3
"""Setzt in allen Seiten die Kennung des Stylesheets neu. Nach jeder Änderung an public/seite.css ausführen,
damit Browser die neue Fassung laden und nicht die zwischengespeicherte alte."""
import hashlib, re
v = hashlib.sha256(open('public/seite.css', 'rb').read()).hexdigest()[:10]
for p in ('public/index.html', 'public/schufahelp/index.html', 'public/inkassohelp/index.html', 'public/impressum.html', 'public/datenschutz.html', 'public/hinweise.html'):
    s = open(p, encoding='utf-8').read()
    open(p, 'w', encoding='utf-8').write(re.sub(r'href="/seite\.css(\?v=\w+)?"', 'href="/seite.css?v=%s"' % v, s))
print('Stylesheet-Kennung:', v)
