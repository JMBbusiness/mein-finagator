#!/bin/bash
# Richtet die Anmeldung (Konto-Dienst) auf dem Server ein. Aufruf als root:
#   bash /srv/mein-finagator/server/konto-einrichten.sh           (fragt beim ersten Mal nach dem Postfach)
#   bash /srv/mein-finagator/server/konto-einrichten.sh --post    (Postfach-Daten neu setzen)
# Danach gibt es den Befehl  fn-konto  (anlegen, liste, loeschen, testmail).
set -e
ENV=/etc/mein-finagator/konto.env
PW=/etc/mein-finagator/smtp-passwort
echo "1/5 Benutzer und Ablage anlegen ..."
id finagator >/dev/null 2>&1 || useradd --system --home-dir /var/lib/mein-finagator --shell /usr/sbin/nologin finagator
install -d -m 755 /etc/mein-finagator
install -d -m 700 -o finagator -g finagator /var/lib/mein-finagator
wert() { [ -s "$ENV" ] && sed -n "s/^$1=//p" "$ENV" | head -1 | sed 's/^"//; s/"$//'; }
ist_adresse() { [[ "$1" =~ ^[^[:space:]@]+@[^[:space:]@]+\.[^[:space:]@]+$ ]]; }
ALT_VON=$(wert MAIL_VON); ist_adresse "$ALT_VON" || ALT_VON=""
if [ ! -s "$ENV" ] || [ ! -s "$PW" ] || [ -z "$ALT_VON" ] || [ "$1" = "--post" ]; then
  echo "2/5 Postfach für den Versand hinterlegen (Enter übernimmt den Vorschlag in eckigen Klammern)"
  V=$(wert SMTP_HOST); V=${V:-mail.premiumail.org}
  read -r -p "Postausgangsserver (SMTP) [$V]: " HOST; HOST=${HOST:-$V}
  V=$(wert SMTP_PORT); V=${V:-587}
  read -r -p "Port [$V]: " PORT; PORT=${PORT:-$V}
  V=$(wert SMTP_USER); V=${V:-service@finagator.com}
  read -r -p "Benutzername des Postfachs [$V]: " NUTZER; NUTZER=${NUTZER:-$V}
  V=${ALT_VON:-service@finagator.com}
  while :; do
    read -r -p "Absender, als E-Mail-Adresse [$V]: " VON; VON=${VON:-$V}
    ist_adresse "$VON" && break
    echo "Das ist keine E-Mail-Adresse. Bitte eine Adresse wie service@finagator.com eintragen."
  done
  V=$(wert MAIL_NAME); V=${V:-Financial Navigator}
  read -r -p "Name, der beim Empfänger als Absender erscheint [$V]: " NAME; NAME=${NAME:-$V}; NAME=${NAME//\"/}
  if [ -s "$PW" ]; then
    read -r -s -p "Passwort des Postfachs (Enter behält das bisherige, die Eingabe bleibt unsichtbar): " P; echo
  else
    read -r -s -p "Passwort des Postfachs einfügen und Enter drücken (die Eingabe bleibt unsichtbar): " P; echo
    [ -n "$P" ] || { echo "Kein Passwort eingegeben, Abbruch."; exit 1; }
  fi
  printf 'SMTP_HOST="%s"\nSMTP_PORT="%s"\nSMTP_USER="%s"\nMAIL_VON="%s"\nMAIL_NAME="%s"\n' "$HOST" "$PORT" "$NUTZER" "$VON" "$NAME" > "$ENV"
  chmod 644 "$ENV"
  if [ -n "$P" ]; then ( umask 077; printf '%s\n' "$P" > "$PW" ); fi
  chown finagator:finagator "$PW"; chmod 600 "$PW"
  unset P
else
  echo "2/5 Postfach ist schon hinterlegt."
fi
echo "3/5 Dienst einrichten ..."
cat > /etc/systemd/system/konto.service <<'EOF'
[Unit]
Description=Anmeldung mein.finagator.com
After=network-online.target
[Service]
EnvironmentFile=/etc/mein-finagator/konto.env
ExecStart=/usr/bin/python3 /srv/mein-finagator/server/konto.py
User=finagator
Group=finagator
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths=/var/lib/mein-finagator
ProtectHome=yes
NoNewPrivileges=yes
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/konto-neu.path <<'EOF'
[Unit]
Description=Konto-Dienst bei neuer Fassung neu starten
[Path]
PathChanged=/srv/mein-finagator/server/konto.py
Unit=konto-neu.service
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/konto-neu.service <<'EOF'
[Unit]
Description=Konto-Dienst neu starten
[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl restart konto.service
EOF
cat > /usr/local/bin/fn-konto <<'EOF'
#!/bin/bash
# Verwaltung der Konten: fn-konto anlegen <email> <vorname> <nachname> <du|sie> [briefpaket 0|1] [mitglied 0|1] | liste | loeschen <email> | testmail <email>
set -a; . /etc/mein-finagator/konto.env; set +a
exec runuser -u finagator -- /usr/bin/python3 /srv/mein-finagator/server/konto.py "$@"
EOF
chmod 755 /usr/local/bin/fn-konto
systemctl daemon-reload
systemctl enable -q konto.service konto-neu.path
systemctl restart konto.service
systemctl start konto-neu.path
echo "4/5 Webserver anbinden ..."
if ! grep -q 'reverse_proxy /konto/\*' /etc/caddy/Caddyfile; then
  sed -i 's|encode gzip|encode gzip\n  reverse_proxy /konto/* 127.0.0.1:8082|' /etc/caddy/Caddyfile
  caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null 2>&1 || { echo "Die Webserver-Einstellung ist fehlerhaft, bitte melden."; exit 1; }
  systemctl reload caddy
fi
sleep 2
echo -n "Dienst: "; curl -s http://127.0.0.1:8082/konto/ich || echo "antwortet nicht"; echo
echo "5/5 Versand prüfen und erstes Konto anlegen"
read -r -p "Eigene E-Mail-Adresse für Test und erstes Konto (leer lassen zum Überspringen): " ICH
if [ -n "$ICH" ]; then
  if fn-konto testmail "$ICH"; then
    read -r -p "Vorname: " VOR
    read -r -p "Nachname: " NACH
    read -r -p "Anrede (du oder sie) [sie]: " ANR; ANR=${ANR:-sie}
    fn-konto anlegen "$ICH" "$VOR" "$NACH" "$ANR" 1 0
    echo "Fertig. Jetzt auf https://mein.finagator.com mit dieser Adresse anmelden."
  else
    echo "Der Versand hat nicht funktioniert. Server, Port, Benutzername und Passwort prüfen und mit --post neu eintragen."
  fi
fi
