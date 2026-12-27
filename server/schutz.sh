#!/bin/bash
# Schaltet den Passwortschutz für den Check wieder ein. Impressum und Datenschutz bleiben offen.
# Aufruf als root:  bash /srv/mein-finagator/server/schutz.sh
set -e
if grep -q 'basicauth' /etc/caddy/Caddyfile; then echo "Der Passwortschutz ist schon eingeschaltet."; exit 0; fi
read -r -p "Benutzername für die Testseite: " NAME
read -r -s -p "Passwort für die Testseite (die Eingabe bleibt unsichtbar): " PW; echo
[ -n "$NAME" ] && [ -n "$PW" ] || { echo "Name oder Passwort fehlt, Abbruch."; exit 1; }
HASH=$(caddy hash-password --plaintext "$PW"); unset PW
python3 - "$NAME" "$HASH" <<'EOF'
import sys
name, hash_ = sys.argv[1], sys.argv[2]
p = '/etc/caddy/Caddyfile'; s = open(p).read()
block = ('encode gzip\n  @privat not path /impressum.html /konto/impressum /datenschutz.html /seite.css /fonts/* /logo/* /favicon.svg\n'
         '  basicauth @privat {\n    %s %s\n  }' % (name, hash_))
assert s.count('encode gzip') == 1
open(p, 'w').write(s.replace('encode gzip', block))
EOF
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || { echo "Die Einstellung ist fehlerhaft, bitte melden."; exit 1; }
systemctl reload caddy; sleep 2
echo -n "Check: "; curl -sI https://mein.finagator.com/ | head -1
echo -n "Impressum: "; curl -sI https://mein.finagator.com/impressum.html | head -1
