#!/usr/bin/env python3
"""Konto-Dienst fuer mein.finagator.com: Anmeldung per E-Mail-Link oder Code, ohne Passwort.

Laeuft hinter Caddy auf 127.0.0.1 (Pfad /konto/*). Nur Standardbibliothek.
Protokolliert keine E-Mail-Adressen, Codes oder Links, nur Schritt und Fehlerart.

Aufruf als Dienst:   konto.py
Verwaltung:          konto.py anlegen <email> <vorname> <nachname> <du|sie> [briefpaket] [mitglied]
                     konto.py liste
                     konto.py loeschen <email>
                     konto.py testmail <email>
"""
import hashlib, hmac, json, os, re, secrets, smtplib, sqlite3, ssl, sys, time
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get('KONTO_PORT', '8082'))
DATEN = os.environ.get('KONTO_DATEN', '/var/lib/mein-finagator')
SEITE = os.environ.get('KONTO_SEITE', 'https://mein.finagator.com').rstrip('/')
SMTP_HOST = os.environ.get('SMTP_HOST', '')
SMTP_PORT = int(os.environ.get('SMTP_PORT', '587'))
SMTP_USER = os.environ.get('SMTP_USER', '')
SMTP_PASS_DATEI = os.environ.get('SMTP_PASS_DATEI', '/etc/mein-finagator/smtp-passwort')
MAIL_VON = os.environ.get('MAIL_VON', SMTP_USER)
MAIL_NAME = os.environ.get('MAIL_NAME', 'Financial Navigator')
MAIL_ABLAGE = os.environ.get('KONTO_MAIL_ABLAGE', '')   # nur fuer Tests: Mails in diese Datei statt versenden
SICHER = os.environ.get('KONTO_COOKIE_SICHER', '1') == '1'

ZUGANG_MINUTEN = 15
SITZUNG_TAGE = 90
MAX_VERSUCHE = 5
MAX_ANFRAGEN_JE_KONTO = 3      # je ZUGANG_MINUTEN
JE_STUNDE = {'anfordern': 10, 'einloesen': 40}
MAIL_RE = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
COOKIE = 'fn_sitzung'


def db():
    v = sqlite3.connect(os.path.join(DATEN, 'konten.sqlite'), timeout=10)
    v.row_factory = sqlite3.Row
    v.execute('PRAGMA journal_mode=WAL')
    v.execute('PRAGMA foreign_keys=ON')
    return v


def einrichten():
    os.makedirs(DATEN, exist_ok=True)
    with db() as v:
        v.executescript('''
        CREATE TABLE IF NOT EXISTS konten(id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, vorname TEXT NOT NULL,
          nachname TEXT NOT NULL DEFAULT '', anrede TEXT NOT NULL DEFAULT 'sie', briefpaket INTEGER NOT NULL DEFAULT 0,
          mitglied INTEGER NOT NULL DEFAULT 0, angelegt INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS zugaenge(id INTEGER PRIMARY KEY, konto_id INTEGER NOT NULL REFERENCES konten(id) ON DELETE CASCADE,
          token_hash TEXT NOT NULL, code_hash TEXT NOT NULL, ablauf INTEGER NOT NULL, versuche INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS sitzungen(hash TEXT PRIMARY KEY, konto_id INTEGER NOT NULL REFERENCES konten(id) ON DELETE CASCADE,
          ablauf INTEGER NOT NULL);
        ''')


def geheimnis():
    pfad = os.path.join(DATEN, 'geheimnis')
    if not os.path.exists(pfad):
        fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(secrets.token_hex(32))
    with open(pfad) as f:
        return f.read().strip().encode()


def h(wert, schluessel):
    return hmac.new(schluessel, wert.encode(), hashlib.sha256).hexdigest()


def mail_text(konto, link, code):
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    zeilen = [
        gruss, '',
        ('hier ist dein Zugang zu Mein Financial Navigator.' if du else 'hier ist Ihr Zugang zu Mein Financial Navigator.'), '',
        'Direkt anmelden:', link, '',
        ('Oder diesen Code auf der Seite eintragen: %s' % code), '',
        'Link und Code gelten %d Minuten und nur einmal.' % ZUGANG_MINUTEN,
        ('Wenn du das nicht angefordert hast, kannst du diese E-Mail ignorieren.' if du
         else 'Wenn Sie das nicht angefordert haben, können Sie diese E-Mail ignorieren.'), '',
        'Financial Navigator', SEITE,
    ]
    betreff = ('Dein Zugang zu Mein Financial Navigator' if du else 'Ihr Zugang zu Mein Financial Navigator')
    return betreff, '\n'.join(zeilen) + '\n'


def sende(an, betreff, text):
    m = EmailMessage()
    m['From'] = formataddr((MAIL_NAME, MAIL_VON))
    m['To'] = an
    m['Subject'] = betreff
    m['Date'] = formatdate(localtime=True)
    m['Message-ID'] = make_msgid(domain=(MAIL_VON.split('@')[-1] or 'localhost'))
    m['Auto-Submitted'] = 'auto-generated'
    m.set_content(text)
    if MAIL_ABLAGE:
        with open(MAIL_ABLAGE, 'a', encoding='utf-8') as f:
            f.write(m.as_string() + '\n=====\n')
        return
    with open(SMTP_PASS_DATEI, encoding='utf-8') as f:
        passwort = f.read().rstrip('\n')
    kontext = ssl.create_default_context()
    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=kontext, timeout=20) as s:
            s.login(SMTP_USER, passwort); s.send_message(m)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
            s.starttls(context=kontext); s.login(SMTP_USER, passwort); s.send_message(m)


def mail_bereit():
    return bool(MAIL_ABLAGE) or bool(SMTP_HOST and SMTP_USER and MAIL_VON and os.path.exists(SMTP_PASS_DATEI))


class Bremse:
    def __init__(self): self.t = {}
    def frei(self, art, ip):
        jetzt = time.time(); k = (art, ip)
        alt = [x for x in self.t.get(k, []) if jetzt - x < 3600]
        if len(alt) >= JE_STUNDE[art]:
            self.t[k] = alt; return False
        alt.append(jetzt); self.t[k] = alt
        if len(self.t) > 5000: self.t.clear()
        return True


BREMSE = Bremse()


def log(schritt, art=''):
    print('konto %s %s' % (schritt, art), file=sys.stderr, flush=True)


class Dienst(BaseHTTPRequestHandler):
    server_version = 'konto'
    def log_message(self, *a): pass

    def ip(self):
        return (self.headers.get('X-Forwarded-For', '') or self.client_address[0]).split(',')[-1].strip()

    def antwort(self, status, daten, cookie=None):
        roh = json.dumps(daten, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(roh)))
        self.send_header('Cache-Control', 'no-store')
        if cookie is not None: self.send_header('Set-Cookie', cookie)
        self.end_headers(); self.wfile.write(roh)

    def cookie(self, wert, dauer):
        teile = ['%s=%s' % (COOKIE, wert), 'Path=/', 'HttpOnly', 'SameSite=Lax', 'Max-Age=%d' % dauer]
        if SICHER: teile.append('Secure')
        return '; '.join(teile)

    def sitzung(self):
        for teil in self.headers.get('Cookie', '').split(';'):
            n, _, w = teil.strip().partition('=')
            if n == COOKIE and w: return w
        return None

    def konto(self, v):
        s = self.sitzung()
        if not s: return None
        return v.execute('SELECT k.* FROM sitzungen s JOIN konten k ON k.id=s.konto_id WHERE s.hash=? AND s.ablauf>?',
                         (h(s, GEHEIM), int(time.time()))).fetchone()

    def koerper(self):
        if 'application/json' not in self.headers.get('Content-Type', ''): return None
        herkunft = self.headers.get('Origin')
        if herkunft and herkunft.rstrip('/') != SEITE: return None
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0 or n > 4096: return None
        try:
            d = json.loads(self.rfile.read(n))
            return d if isinstance(d, dict) else None
        except Exception:
            return None

    def do_GET(self):
        if self.path.split('?')[0] != '/konto/ich':
            return self.antwort(404, {'fehler': 'unbekannt'})
        with db() as v:
            k = self.konto(v)
        if not k: return self.antwort(200, {'angemeldet': False, 'bereit': mail_bereit()})
        self.antwort(200, {'angemeldet': True, 'vorname': k['vorname'], 'nachname': k['nachname'], 'anrede': k['anrede'],
                           'email': k['email'], 'briefpaket': bool(k['briefpaket']), 'mitglied': bool(k['mitglied'])})

    def do_POST(self):
        pfad = self.path.split('?')[0]
        try:
            if pfad == '/konto/abmelden':
                s = self.sitzung()
                if s:
                    with db() as v: v.execute('DELETE FROM sitzungen WHERE hash=?', (h(s, GEHEIM),))
                return self.antwort(200, {'ok': True}, self.cookie('', 0))
            d = self.koerper()
            if d is None: return self.antwort(400, {'fehler': 'anfrage'})
            if pfad == '/konto/anfordern': return self.anfordern(d)
            if pfad == '/konto/einloesen': return self.einloesen(d)
            self.antwort(404, {'fehler': 'unbekannt'})
        except Exception as e:
            log(pfad, type(e).__name__)
            self.antwort(500, {'fehler': 'dienst'})

    def anfordern(self, d):
        email = str(d.get('email', '')).strip().lower()
        if not MAIL_RE.match(email) or len(email) > 200: return self.antwort(400, {'fehler': 'email'})
        if not BREMSE.frei('anfordern', self.ip()): return self.antwort(429, {'fehler': 'zuviel'})
        if not mail_bereit(): return self.antwort(503, {'fehler': 'mail'})
        jetzt = int(time.time())
        with db() as v:
            v.execute('DELETE FROM zugaenge WHERE ablauf<?', (jetzt,))
            v.execute('DELETE FROM sitzungen WHERE ablauf<?', (jetzt,))
            k = v.execute('SELECT * FROM konten WHERE email=?', (email,)).fetchone()
            offen = v.execute('SELECT COUNT(*) FROM zugaenge WHERE konto_id=?', (k['id'],)).fetchone()[0] if k else 0
            if k and offen < MAX_ANFRAGEN_JE_KONTO:
                token = secrets.token_urlsafe(32); code = '%06d' % secrets.randbelow(1000000)
                v.execute('INSERT INTO zugaenge(konto_id, token_hash, code_hash, ablauf) VALUES(?,?,?,?)',
                          (k['id'], h(token, GEHEIM), h('%d:%s' % (k['id'], code), GEHEIM), jetzt + ZUGANG_MINUTEN * 60))
            else:
                token = None
        if token:
            betreff, text = mail_text(k, '%s/#zugang=%s' % (SEITE, token), code)
            try:
                sende(k['email'], betreff, text)
            except Exception as e:
                log('versand', type(e).__name__)
                return self.antwort(502, {'fehler': 'versand'})
        # Gleiche Antwort, ob es das Konto gibt oder nicht.
        self.antwort(200, {'ok': True, 'minuten': ZUGANG_MINUTEN})

    def einloesen(self, d):
        if not BREMSE.frei('einloesen', self.ip()): return self.antwort(429, {'fehler': 'zuviel'})
        jetzt = int(time.time()); token = str(d.get('token', '')); kid = None
        with db() as v:
            if token:
                z = v.execute('SELECT * FROM zugaenge WHERE token_hash=? AND ablauf>?', (h(token, GEHEIM), jetzt)).fetchone()
                if z: kid = z['konto_id']
            else:
                email = str(d.get('email', '')).strip().lower(); code = re.sub(r'\D', '', str(d.get('code', '')))
                k = v.execute('SELECT id FROM konten WHERE email=?', (email,)).fetchone()
                if k and len(code) == 6:
                    soll = h('%d:%s' % (k['id'], code), GEHEIM)
                    for z in v.execute('SELECT * FROM zugaenge WHERE konto_id=? AND ablauf>?', (k['id'], jetzt)).fetchall():
                        if hmac.compare_digest(z['code_hash'], soll): kid = k['id']
                    if kid is None:
                        v.execute('UPDATE zugaenge SET versuche=versuche+1 WHERE konto_id=?', (k['id'],))
                        v.execute('DELETE FROM zugaenge WHERE konto_id=? AND versuche>=?', (k['id'], MAX_VERSUCHE))
            if kid is None:
                return self.antwort(403, {'fehler': 'ungueltig'})
            v.execute('DELETE FROM zugaenge WHERE konto_id=?', (kid,))
            s = secrets.token_urlsafe(32)
            v.execute('INSERT INTO sitzungen(hash, konto_id, ablauf) VALUES(?,?,?)', (h(s, GEHEIM), kid, jetzt + SITZUNG_TAGE * 86400))
        self.antwort(200, {'ok': True}, self.cookie(s, SITZUNG_TAGE * 86400))


def verwaltung(arg):
    was = arg[0]
    with db() as v:
        if was == 'anlegen' and len(arg) >= 5:
            email, vor, nach, anrede = arg[1].strip().lower(), arg[2], arg[3], arg[4].lower()
            if not MAIL_RE.match(email) or anrede not in ('du', 'sie'): sys.exit('E-Mail oder Anrede (du|sie) ungültig.')
            paket = int(arg[5]) if len(arg) > 5 else 0; mitglied = int(arg[6]) if len(arg) > 6 else 0
            v.execute('''INSERT INTO konten(email, vorname, nachname, anrede, briefpaket, mitglied, angelegt) VALUES(?,?,?,?,?,?,?)
                         ON CONFLICT(email) DO UPDATE SET vorname=excluded.vorname, nachname=excluded.nachname, anrede=excluded.anrede,
                         briefpaket=excluded.briefpaket, mitglied=excluded.mitglied''', (email, vor, nach, anrede, paket, mitglied, int(time.time())))
            print('Konto gespeichert:', email)
        elif was == 'liste':
            for k in v.execute('SELECT * FROM konten ORDER BY id'):
                print('%d  %s  %s %s  %s  Briefpaket=%d  Mitglied=%d' % (k['id'], k['email'], k['vorname'], k['nachname'], k['anrede'], k['briefpaket'], k['mitglied']))
        elif was == 'loeschen' and len(arg) == 2:
            n = v.execute('DELETE FROM konten WHERE email=?', (arg[1].strip().lower(),)).rowcount
            print('Gelöscht:' if n else 'Kein Konto mit dieser Adresse:', arg[1])
        elif was == 'testmail' and len(arg) == 2:
            sende(arg[1], 'Test: Mein Financial Navigator', 'Diese E-Mail bestätigt, dass der Versand vom Server funktioniert.\n')
            print('Test-E-Mail verschickt an', arg[1])
        else:
            sys.exit(__doc__)


if __name__ == '__main__':
    einrichten()
    GEHEIM = geheimnis()
    if len(sys.argv) > 1:
        verwaltung(sys.argv[1:])
    else:
        log('start', 'mail=%s' % ('ja' if mail_bereit() else 'nein'))
        ThreadingHTTPServer(('127.0.0.1', PORT), Dienst).serve_forever()
