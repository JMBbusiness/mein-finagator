#!/bin/bash
# Richtet den Einlese-Dienst auf dem Server ein. Aufruf als root:
#   bash /srv/mein-finagator/server/einrichten.sh          (fragt beim ersten Mal nach dem Token)
#   bash /srv/mein-finagator/server/einrichten.sh --token  (Token neu setzen)
set -e
export DEBIAN_FRONTEND=noninteractive
echo "1/4 Hilfsprogramm für PDF installieren ..."
apt-get install -y -q poppler-utils >/dev/null
install -d -m 700 /etc/mein-finagator
if [ ! -s /etc/mein-finagator/einlesen.env ] || [ "$1" = "--token" ]; then
  echo "2/4 Token hinterlegen"
  read -r -s -p "Hetzner-Inference-Token einfügen und Enter drücken (die Eingabe bleibt unsichtbar): " T; echo
  [ -n "$T" ] || { echo "Kein Token eingegeben, Abbruch."; exit 1; }
  ( umask 077; printf 'HETZNER_INFERENCE_TOKEN=%s\n' "$T" > /etc/mein-finagator/einlesen.env )
  unset T
else
  echo "2/4 Token ist schon hinterlegt."
fi
echo "3/4 Dienst einrichten ..."
cat > /etc/systemd/system/einlesen.service <<'EOF'
[Unit]
Description=SCHUFA-Auskunft einlesen
After=network-online.target
[Service]
EnvironmentFile=/etc/mein-finagator/einlesen.env
ExecStart=/usr/bin/python3 /srv/mein-finagator/server/einlesen.py
DynamicUser=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
NoNewPrivileges=yes
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/einlesen-neu.path <<'EOF'
[Unit]
Description=Einlese-Dienst bei neuer Fassung neu starten
[Path]
PathChanged=/srv/mein-finagator/server/einlesen.py
Unit=einlesen-neu.service
[Install]
WantedBy=multi-user.target
EOF
cat > /etc/systemd/system/einlesen-neu.service <<'EOF'
[Unit]
Description=Einlese-Dienst neu starten
[Service]
Type=oneshot
ExecStart=/usr/bin/systemctl restart einlesen.service
EOF
systemctl daemon-reload
systemctl enable -q einlesen.service einlesen-neu.path
systemctl restart einlesen.service
systemctl start einlesen-neu.path
echo "4/4 Webserver anbinden ..."
if ! grep -q 'reverse_proxy /api/\*' /etc/caddy/Caddyfile; then
  sed -i 's|encode gzip|encode gzip\n  reverse_proxy /api/* 127.0.0.1:8081|' /etc/caddy/Caddyfile
  systemctl reload caddy
fi
sleep 2
echo -n "Ergebnis: "; curl -s http://127.0.0.1:8081/api/bereit || echo "Dienst antwortet nicht"; echo
