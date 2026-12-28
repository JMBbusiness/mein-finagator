#!/usr/bin/env python3
"""Konto-Dienst fuer mein.finagator.com: Anmeldung per E-Mail-Link oder Code, ohne Passwort.

Laeuft hinter Caddy auf 127.0.0.1 (Pfad /konto/*). Nur Standardbibliothek.
Protokolliert keine E-Mail-Adressen, Codes oder Links, nur Schritt und Fehlerart.

Aufruf als Dienst:   konto.py
Verwaltung:          konto.py anlegen <email> <vorname> <nachname> <du|sie> [briefpaket] [verwaltung] [mitglied]
                     konto.py mitglied <email> <0|1>     (ebenso: briefpaket, verwaltung, admin)
                     konto.py erinnern                   (Erinnerungen zu abgelaufenen Fristen jetzt verschicken)
                     konto.py liste
                     konto.py loeschen <email>
                     konto.py testmail <email>
"""
import base64, datetime, hashlib, hmac, json, os, re, secrets, smtplib, sqlite3, ssl, sys, threading, time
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
MAIL_NAME = os.environ.get('MAIL_NAME', 'FinaGator')
ERSTE_MITGLIEDSNR = 1001


def nummern_vergeben(v):
    """Fortlaufende Mitgliedsnummer (MG1001, MG1002, ...) für jedes Mitglied, das noch keine hat. Eine vergebene Nummer bleibt beim Konto."""
    for z in v.execute('SELECT id FROM konten WHERE mitglied=1 AND mitglied_nr IS NULL ORDER BY id').fetchall():
        naechste = max(ERSTE_MITGLIEDSNR, (v.execute('SELECT MAX(mitglied_nr) FROM konten').fetchone()[0] or 0) + 1)
        v.execute('UPDATE konten SET mitglied_nr=? WHERE id=?', (naechste, z['id']))


def mg(nr):
    return 'MG%d' % nr if nr else ''

MAIL_ABLAGE = os.environ.get('KONTO_MAIL_ABLAGE', '')   # nur fuer Tests: Mails in diese Datei statt versenden
SICHER = os.environ.get('KONTO_COOKIE_SICHER', '1') == '1'

ZUGANG_MINUTEN = 15
EINLADUNG_TAGE = 14
FREIGABE_TAGE = 14     # so lange darf der Support nach einer Freigabe längstens ins Konto sehen
MAX_TICKETS_OFFEN = 5
OHNE_MAIL = '@ohne.invalid'   # Platzhalter für Konten, die der Verwalter angelegt und noch nicht eingeladen hat

# Preise des Betreibers der App in Euro: das Briefpaket und die Aufstockung mit Verwaltung (Akte und Fristen).
# Überschreibbar in DATEN/preise.json, Felder "briefpaket" und "verwaltung".
PREISE_STD = {'briefpaket': 27, 'verwaltung': 47}


def preise():
    try:
        with open(os.path.join(DATEN, 'preise.json'), encoding='utf-8') as f: d = json.load(f)
        aus = {}
        for name, std in PREISE_STD.items():
            w = float(d.get(name, std))
            aus[name] = int(w) if 0 < w < 10000 else std
        return aus if aus['verwaltung'] > aus['briefpaket'] else dict(PREISE_STD)
    except Exception:
        return dict(PREISE_STD)
SITZUNG_TAGE = 90
MAX_VERSUCHE = 5
MAX_ANFRAGEN_JE_KONTO = 3      # je ZUGANG_MINUTEN
JE_STUNDE = {'anfordern': 10, 'einloesen': 40, 'email': 10, 'ergebnis': 10, 'ergebnis_an': 4, 'ergebnis_lesen': 60}
ERGEBNIS_TAGE = 30   # so lange gilt der Link zum Ergebnis eines Checks ohne Konto
MAX_BILD = 300 * 1024
MAX_CHECK = 120 * 1024
MAX_DATEI = 8 * 1024 * 1024
MAX_VORGAENGE = 100
MAX_FAELLE = 60
MAX_DATEIEN = 40     # je Fall
MAX_ANHANG = 3       # Dateien je Support-Nachricht
MAX_ANHANG_TICKET = 15
MAX_EREIGNISSE = 200  # je Fall
EREIGNIS_ARTEN = ('rechnung', 'eingang', 'gericht', 'zahlung', 'erstattung', 'ausgang', 'nachweis')   # erstattung: Geld zurückerhalten
ROLLEN = ('Gläubiger', 'Inkassobüro', 'Kanzlei', 'Gericht', 'Gerichtsvollzieher', 'Auskunftei', 'Sonstige')
DATEI_ARTEN = {'application/pdf': b'%PDF', 'image/jpeg': b'\xff\xd8\xff', 'image/png': b'\x89PNG'}
ERGEBNISSE = ('', 'erledigt', 'teilweise', 'abgelehnt', 'rueckfrage', 'bestaetigt')   # bestaetigt: nur der Eingang ist bestätigt, die Entscheidung steht aus
ISO_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
MAIL_RE = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
COOKIE = 'fn_sitzung'


def db():
    v = sqlite3.connect(os.path.join(DATEN, 'konten.sqlite'), timeout=10)
    v.row_factory = sqlite3.Row
    v.execute('PRAGMA journal_mode=WAL')
    v.execute('PRAGMA foreign_keys=ON')
    return v


def schritt_angleichen(v, s, f):
    """Überträgt die Angaben eines Checks auf den Eintrag desselben Schreibens."""
    v.execute('UPDATE ereignis SET datum=?, von=?, betrag=?, haupt=?, frist=?, angaben=? WHERE id=?',
              (f.get('datum') or s['datum'], f.get('inkasso') or s['von'], f.get('gesamt') or f.get('haupt') or s['betrag'], f.get('haupt') or s['haupt'], f.get('frist') or s['frist'], json.dumps(f, ensure_ascii=False), s['id']))

def fristen_nachtragen(v):
    """Bis 28.12.2026 bekam eine abgelegte Erinnerung einen Monat Frist, obwohl im Brief zwei Wochen stehen. Die Frist aus dem Brief gilt."""
    for z in v.execute("SELECT id, text, verschickt, frist FROM akte WHERE kurz LIKE 'Erinnerung%' AND antwort_am='' AND ergebnis='' AND frist_vor=''").fetchall():
        if z['frist'] != Dienst.plus_monat(z['verschickt']): continue
        m = re.search(r'bis (?:zum|spätestens) (\d\d)\.(\d\d)\.(\d{4})', z['text'] or '')
        neu = '%s-%s-%s' % (m.group(3), m.group(2), m.group(1)) if m else ''
        if neu and z['verschickt'] < neu < z['frist']: v.execute('UPDATE akte SET frist=?, erinnert=0 WHERE id=?', (neu, z['id']))

def checks_nachtragen(v):
    """Bis 27.12.2026 stand beim Schreiben der Tag des Hochladens, wenn das Datum nicht gelesen wurde. Hat der Check inzwischen das richtige Datum, wird der Eintrag berichtigt.
    Nur bei gleicher Frist oder gleichem Zeichen und nur, wenn der Eintrag das Datum seiner Anlage trägt."""
    if 'pruefung' not in {z['name'] for z in v.execute('PRAGMA table_info(fall)')}: return
    zeichen = lambda t: re.sub(r'[^0-9a-z]', '', str(t or '').lower())
    for z in v.execute("SELECT id, pruefung FROM fall WHERE bereich='inkasso' AND pruefung IS NOT NULL AND pruefung<>''").fetchall():
        try: f = json.loads(z['pruefung'])['f']
        except Exception: continue
        if not f.get('datum'): continue
        alle = v.execute("SELECT * FROM ereignis WHERE fall_id=? AND art='eingang' ORDER BY datum, id", (z['id'],)).fetchall()
        if any(e['datum'] == f['datum'] for e in alle): continue
        for e in reversed(alle):
            tage = {time.strftime('%Y-%m-%d', time.localtime(e['angelegt'] + n * 3600)) for n in (0, 2)}
            nr = zeichen(f.get('az'))
            if e['datum'] in tage and f['datum'] < e['datum'] and ((f.get('frist') and f['frist'] == e['frist']) or (len(nr) >= 4 and nr in zeichen(e['az']))):
                schritt_angleichen(v, e, f); break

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
        v.executescript('''
        CREATE TABLE IF NOT EXISTS akte(id INTEGER PRIMARY KEY, konto_id INTEGER NOT NULL REFERENCES konten(id) ON DELETE CASCADE,
          titel TEXT NOT NULL, kurz TEXT NOT NULL DEFAULT '', empfaenger TEXT NOT NULL DEFAULT '', text TEXT NOT NULL DEFAULT '',
          verschickt TEXT NOT NULL, art TEXT NOT NULL DEFAULT '', frist TEXT NOT NULL, antwort_am TEXT NOT NULL DEFAULT '',
          ergebnis TEXT NOT NULL DEFAULT '', notiz TEXT NOT NULL DEFAULT '', angelegt INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS akte_datei(id INTEGER PRIMARY KEY, akte_id INTEGER NOT NULL REFERENCES akte(id) ON DELETE CASCADE,
          konto_id INTEGER NOT NULL REFERENCES konten(id) ON DELETE CASCADE, name TEXT NOT NULL, typ TEXT NOT NULL, daten BLOB NOT NULL, angelegt INTEGER NOT NULL);
        ''')
        v.execute('''CREATE TABLE IF NOT EXISTS fall(id INTEGER PRIMARY KEY, konto_id INTEGER NOT NULL REFERENCES konten(id) ON DELETE CASCADE,
          titel TEXT NOT NULL, bereich TEXT NOT NULL DEFAULT 'schufa', gegenueber TEXT NOT NULL DEFAULT '', notiz TEXT NOT NULL DEFAULT '',
          abgeschlossen INTEGER NOT NULL DEFAULT 0, angelegt INTEGER NOT NULL)''')
        spalten = {z['name'] for z in v.execute('PRAGMA table_info(akte)')}
        if 'erinnert' not in spalten: v.execute('ALTER TABLE akte ADD COLUMN erinnert INTEGER NOT NULL DEFAULT 0')
        if 'fall_id' not in spalten: v.execute('ALTER TABLE akte ADD COLUMN fall_id INTEGER NOT NULL DEFAULT 0')
        if 'fall_id' not in {z['name'] for z in v.execute('PRAGMA table_info(akte_datei)')}: v.execute('ALTER TABLE akte_datei ADD COLUMN fall_id INTEGER NOT NULL DEFAULT 0')
        # Umzug: Briefe ohne Fall bekommen einen. Folgebriefe ("Erinnerung zu: X") kommen zum Fall ihres ersten Briefs.
        vorsilben = ('Erinnerung zu: ', 'Nachfrage zu: ', 'Nachreichung zu: ', 'Offener Rest zu: ', 'Beschwerde zu: ')
        for z in v.execute('SELECT * FROM akte WHERE fall_id=0 ORDER BY verschickt, id').fetchall():
            kern = z['titel']
            for vs in vorsilben:
                if kern.startswith(vs): kern = kern[len(vs):]
            ziel = v.execute('SELECT fall_id FROM akte WHERE konto_id=? AND titel=? AND fall_id>0 ORDER BY id LIMIT 1', (z['konto_id'], kern)).fetchone() if kern != z['titel'] else None
            if ziel: fid = ziel['fall_id']
            else: fid = v.execute('INSERT INTO fall(konto_id, titel, gegenueber, notiz, angelegt) VALUES(?,?,?,?,?)', (z['konto_id'], re.sub(r'^S\d ', '', kern), z['empfaenger'], z['notiz'], z['angelegt'])).lastrowid
            v.execute('UPDATE akte SET fall_id=? WHERE id=?', (fid, z['id']))
            v.execute('UPDATE akte_datei SET fall_id=? WHERE akte_id=?', (fid, z['id']))
        # Fall: Beteiligte mit Aktenzeichen, Forderung, Stufe (Gericht/Vollstreckung)
        fs = {z['name'] for z in v.execute('PRAGMA table_info(fall)')}
        # Laufende Nummer je Konto: Fall 1, Fall 2, ...
        if 'nr' not in fs: v.execute('ALTER TABLE fall ADD COLUMN nr INTEGER')
        # Gespeicherte Briefentwürfe je Fall: Betrag, Frist, Ton und Textbausteine, noch nicht verschickt
        if 'entwurf' not in fs: v.execute("ALTER TABLE fall ADD COLUMN entwurf TEXT NOT NULL DEFAULT ''")
        v.execute('''CREATE TRIGGER IF NOT EXISTS fall_nummer AFTER INSERT ON fall WHEN NEW.nr IS NULL BEGIN
          UPDATE fall SET nr = (SELECT COALESCE(MAX(nr), 0) + 1 FROM fall WHERE konto_id = NEW.konto_id) WHERE id = NEW.id; END''')
        for z in v.execute('SELECT id, konto_id FROM fall WHERE nr IS NULL ORDER BY id').fetchall():
            v.execute('UPDATE fall SET nr = (SELECT COALESCE(MAX(nr), 0) + 1 FROM fall WHERE konto_id = ?) WHERE id = ?', (z['konto_id'], z['id']))
        for name, art in (('beteiligte', "TEXT NOT NULL DEFAULT '[]'"), ('forderung', 'INTEGER'), ('stufe', "TEXT NOT NULL DEFAULT ''"), ('schufa_stand', 'INTEGER NOT NULL DEFAULT 0'),
                          ('pruefung', "TEXT NOT NULL DEFAULT ''"),   # Angaben aus dem INKASSO-Check, der zu diesem Fall gehört
                          ('rate_json', "TEXT NOT NULL DEFAULT ''"), ('rate_erinnert', "TEXT NOT NULL DEFAULT ''")):   # Ratenplan: Betrag und erster Termin; für welchen Termin schon erinnert wurde
            if name not in fs: v.execute('ALTER TABLE fall ADD COLUMN %s %s' % (name, art))
        # Fälle, die aus dem SCHUFA-Check übernommen wurden: Tag des Checks merken (ältere Fälle tragen ihn nur in der Notiz)
        for z in v.execute("SELECT id, notiz FROM fall WHERE schufa_stand=0 AND notiz LIKE 'Aus dem SCHUFA-Check vom %'").fetchall():
            m = re.match(r'Aus dem SCHUFA-Check vom (\d{2})\.(\d{2})\.(\d{4})', z['notiz'])
            if m:
                try: v.execute('UPDATE fall SET schufa_stand=? WHERE id=?', (int(datetime.datetime(int(m.group(3)), int(m.group(2)), int(m.group(1)), 12).timestamp()), z['id']))
                except ValueError: pass
        # Eingänge, Zahlungen und von Hand eingetragene eigene Schreiben
        v.execute('''CREATE TABLE IF NOT EXISTS ereignis(id INTEGER PRIMARY KEY, konto_id INTEGER NOT NULL REFERENCES konten(id) ON DELETE CASCADE,
          fall_id INTEGER NOT NULL, art TEXT NOT NULL, datum TEXT NOT NULL, titel TEXT NOT NULL DEFAULT '', von TEXT NOT NULL DEFAULT '',
          an TEXT NOT NULL DEFAULT '', betrag INTEGER, az TEXT NOT NULL DEFAULT '', frist TEXT NOT NULL DEFAULT '', konto TEXT NOT NULL DEFAULT '',
          zweck TEXT NOT NULL DEFAULT '', erledigt INTEGER NOT NULL DEFAULT 0, erinnert INTEGER NOT NULL DEFAULT 0, angelegt INTEGER NOT NULL)''')
        es = {z['name'] for z in v.execute('PRAGMA table_info(ereignis)')}
        # zahlart: bei Zahlungen 'rate' (Ratenzahlung) oder 'teil' (Teilzahlung), sonst leer
        for name, art in (('rechnung', "TEXT NOT NULL DEFAULT ''"), ('haupt', 'INTEGER'), ('bezug', "TEXT NOT NULL DEFAULT ''"), ('bezug_datum', "TEXT NOT NULL DEFAULT ''"), ('zahlart', "TEXT NOT NULL DEFAULT ''"), ('angaben', "TEXT NOT NULL DEFAULT ''")):   # angaben: die einzelnen Posten eines gelesenen Inkasso-Schreibens als JSON
            if name not in es: v.execute('ALTER TABLE ereignis ADD COLUMN %s %s' % (name, art))
        # Einlieferungsbeleg am Brief: der Nachweis merkt sich seinen Brief, der Brief seine Frist vor der Verschiebung auf den Tag der Einlieferung.
        if 'zu_brief' not in es: v.execute('ALTER TABLE ereignis ADD COLUMN zu_brief INTEGER NOT NULL DEFAULT 0')
        # wieder: Termin zum Nachfragen, wenn bisher nur der Eingang bestätigt ist
        if 'verrechnet' not in {z['name'] for z in v.execute('PRAGMA table_info(ereignis)')}: v.execute("ALTER TABLE ereignis ADD COLUMN verrechnet TEXT NOT NULL DEFAULT ''")   # Zahlung im späteren Schreiben schon abgezogen? ja, nein oder leer
        if 'wieder' not in {z['name'] for z in v.execute('PRAGMA table_info(akte)')}: v.execute("ALTER TABLE akte ADD COLUMN wieder TEXT NOT NULL DEFAULT ''")
        if 'frist_vor' not in {z['name'] for z in v.execute('PRAGMA table_info(akte)')}: v.execute("ALTER TABLE akte ADD COLUMN frist_vor TEXT NOT NULL DEFAULT ''")
        # Ein Beleg kann zu mehreren Einträgen gehören (Rechnung und Zahlung in einer Datei): der Eintrag merkt sich seine Datei.
        if 'beleg' not in {z['name'] for z in v.execute('PRAGMA table_info(ereignis)')}:
            v.execute('ALTER TABLE ereignis ADD COLUMN beleg INTEGER NOT NULL DEFAULT 0'); belege_nachtragen = True
        else: belege_nachtragen = False
        # Ablage: Dateien hängen am Fall, wahlweise an einem Eintrag. Die alte Tabelle hing fest an einem Brief.
        if 'ereignis_id' not in {z['name'] for z in v.execute('PRAGMA table_info(akte_datei)')}:
            v.execute('''CREATE TABLE akte_datei_neu(id INTEGER PRIMARY KEY, fall_id INTEGER NOT NULL DEFAULT 0,
              konto_id INTEGER NOT NULL REFERENCES konten(id) ON DELETE CASCADE, akte_id INTEGER NOT NULL DEFAULT 0, ereignis_id INTEGER NOT NULL DEFAULT 0,
              name TEXT NOT NULL, typ TEXT NOT NULL, daten BLOB NOT NULL, angelegt INTEGER NOT NULL)''')
            v.execute('INSERT INTO akte_datei_neu(id, fall_id, konto_id, akte_id, name, typ, daten, angelegt) SELECT id, fall_id, konto_id, akte_id, name, typ, daten, angelegt FROM akte_datei')
            v.execute('DROP TABLE akte_datei'); v.execute('ALTER TABLE akte_datei_neu RENAME TO akte_datei')
        # Betreute Konten: vom Verwalter angelegt, er darf darin arbeiten, bis die Betreuung endet.
        ks = {z['name'] for z in v.execute('PRAGMA table_info(konten)')}
        for name in ('betreuer', 'eingeladen'):
            if name not in ks: v.execute('ALTER TABLE konten ADD COLUMN %s INTEGER NOT NULL DEFAULT 0' % name)
        if 'als' not in {z['name'] for z in v.execute('PRAGMA table_info(sitzungen)')}: v.execute('ALTER TABLE sitzungen ADD COLUMN als INTEGER NOT NULL DEFAULT 0')
        if 'freigabe_bis' not in ks: v.execute('ALTER TABLE konten ADD COLUMN freigabe_bis INTEGER NOT NULL DEFAULT 0')
        v.execute('''CREATE TABLE IF NOT EXISTS ticket(id INTEGER PRIMARY KEY, konto_id INTEGER NOT NULL REFERENCES konten(id) ON DELETE CASCADE,
          betreff TEXT NOT NULL, freigabe INTEGER NOT NULL DEFAULT 0, offen INTEGER NOT NULL DEFAULT 1, angelegt INTEGER NOT NULL, geaendert INTEGER NOT NULL)''')
        v.execute('''CREATE TABLE IF NOT EXISTS ticket_text(id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES ticket(id) ON DELETE CASCADE,
          von TEXT NOT NULL, text TEXT NOT NULL, zeit INTEGER NOT NULL)''')
        v.execute('''CREATE TABLE IF NOT EXISTS ticket_datei(id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL REFERENCES ticket(id) ON DELETE CASCADE,
          text_id INTEGER NOT NULL, name TEXT NOT NULL, typ TEXT NOT NULL, daten BLOB NOT NULL, angelegt INTEGER NOT NULL)''')
        checks_nachtragen(v); fristen_nachtragen(v)
        if belege_nachtragen: v.execute('UPDATE ereignis SET beleg = COALESCE((SELECT MIN(id) FROM akte_datei WHERE ereignis_id = ereignis.id), 0)')
        vorhanden = {z['name'] for z in v.execute('PRAGMA table_info(konten)')}
        for name, art in (('bild', 'BLOB'), ('bild_stand', 'INTEGER NOT NULL DEFAULT 0'), ('check_json', 'TEXT'), ('check_stand', 'INTEGER NOT NULL DEFAULT 0'),
                          ('neu_email', 'TEXT'), ('neu_code_hash', 'TEXT'), ('neu_ablauf', 'INTEGER NOT NULL DEFAULT 0'), ('neu_versuche', 'INTEGER NOT NULL DEFAULT 0'), ('brief_json', 'TEXT'), ('schulden_json', 'TEXT'), ('vormerkung', 'INTEGER NOT NULL DEFAULT 0'), ('admin', 'INTEGER NOT NULL DEFAULT 0'), ('mitglied_nr', 'INTEGER')):
            if name not in vorhanden: v.execute('ALTER TABLE konten ADD COLUMN %s %s' % (name, art))
        # Beitritt zum Verein: Antrag mit Betrag, Kaufdatum des Briefpakets, Beginn der Mitgliedschaft.
        # verwaltung: Zugang zu Akte und Fristen. Er kommt mit dem aufgestockten Briefpaket, nicht mit der Mitgliedschaft.
        # Checks ohne Konto: Das Ergebnis gibt es nur über den Link aus der E-Mail.
        v.execute('''CREATE TABLE IF NOT EXISTS ergebnis(id INTEGER PRIMARY KEY, art TEXT NOT NULL, email TEXT NOT NULL, vorname TEXT NOT NULL, nachname TEXT NOT NULL DEFAULT '',
          anrede TEXT NOT NULL DEFAULT 'sie', daten TEXT NOT NULL DEFAULT '', token_hash TEXT NOT NULL DEFAULT '', tipps INTEGER NOT NULL DEFAULT 0,
          angelegt INTEGER NOT NULL, geoeffnet INTEGER NOT NULL DEFAULT 0, ablauf INTEGER NOT NULL)''')
        for name in ('antrag', 'antrag_betrag', 'briefpaket_seit', 'mitglied_seit', 'verwaltung'):
            if name not in vorhanden: v.execute('ALTER TABLE konten ADD COLUMN %s INTEGER NOT NULL DEFAULT 0' % name)
        if 'verwaltung' not in vorhanden:
            # Bestandskonten: Wer die Akte als Mitglied hatte, behält sie.
            v.execute('UPDATE konten SET verwaltung=1 WHERE mitglied=1')
        v.execute("CREATE TRIGGER IF NOT EXISTS paket_neu AFTER INSERT ON konten WHEN NEW.briefpaket=1 AND NEW.briefpaket_seit=0 BEGIN UPDATE konten SET briefpaket_seit=CAST(strftime('%s','now') AS INTEGER) WHERE id=NEW.id; END")
        v.execute("CREATE TRIGGER IF NOT EXISTS paket_dazu AFTER UPDATE OF briefpaket ON konten WHEN NEW.briefpaket=1 AND OLD.briefpaket=0 BEGIN UPDATE konten SET briefpaket_seit=CAST(strftime('%s','now') AS INTEGER) WHERE id=NEW.id; END")
        v.execute("CREATE TRIGGER IF NOT EXISTS mitglied_dazu AFTER UPDATE OF mitglied ON konten WHEN NEW.mitglied=1 AND OLD.mitglied=0 BEGIN UPDATE konten SET mitglied_seit=CAST(strftime('%s','now') AS INTEGER), antrag=0 WHERE id=NEW.id; END")
        nummern_vergeben(v)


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


def mail_einladung(konto, link, wer):
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    zeilen = [gruss, '',
        ('%s hat für dich ein Konto bei Mein FinaGator angelegt. Dort liegen deine Unterlagen und Fälle.' if du
         else '%s hat für Sie ein Konto bei Mein FinaGator angelegt. Dort liegen Ihre Unterlagen und Fälle.') % wer, '',
        'Zum Konto:', link, '',
        ('Der Link gilt %d Tage und nur einmal. Danach meldest du dich auf der Seite mit deiner E-Mail-Adresse an: Du bekommst einen neuen Link oder Code, ein Passwort gibt es nicht.' if du
         else 'Der Link gilt %d Tage und nur einmal. Danach melden Sie sich auf der Seite mit Ihrer E-Mail-Adresse an: Sie bekommen einen neuen Link oder Code, ein Passwort gibt es nicht.') % EINLADUNG_TAGE, '',
        ('Unter „Mein Konto“ bei „Meine Daten“ siehst du, wer dein Konto mitbetreut, und kannst das jederzeit beenden.' if du
         else 'Unter „Mein Konto“ bei „Meine Daten“ sehen Sie, wer Ihr Konto mitbetreut, und können das jederzeit beenden.'),
        ('Wenn du damit nichts anfangen kannst, ignoriere diese E-Mail bitte.' if du else 'Wenn Sie damit nichts anfangen können, ignorieren Sie diese E-Mail bitte.'), '',
        'FinaGator', SEITE]
    return ('Dein Konto bei Mein FinaGator' if du else 'Ihr Konto bei Mein FinaGator'), '\n'.join(zeilen) + '\n'


def verein():
    """Angaben des Vereins aus DATEN/verein.json. Ohne Datei oder ohne IBAN gibt es keinen Beitritt, nur die Vormerkung.
    Felder: name, inhaber, iban, bic, bank, beitrag (Euro im Jahr), erstbeitrag (Euro, freiwillig), erstbeitrag_tage, satzung (Adresse, freiwillig)."""
    try:
        with open(os.path.join(DATEN, 'verein.json'), encoding='utf-8') as f: d = json.load(f)
        iban = re.sub(r'\s', '', str(d.get('iban', ''))).upper()
        if not re.match(r'^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$', iban): return None
        beitrag = int(round(float(d.get('beitrag', 97)) * 100)); erst = int(round(float(d.get('erstbeitrag') or 0) * 100))
        if beitrag <= 0: return None
        satzung = str(d.get('satzung', '')).strip()[:300]
        return {'name': str(d.get('name', '')).strip()[:120] or 'FinaGator', 'inhaber': str(d.get('inhaber', '')).strip()[:120] or str(d.get('name', '')).strip()[:120] or 'FinaGator',
                'iban': iban, 'bic': str(d.get('bic', '')).strip()[:20], 'bank': str(d.get('bank', '')).strip()[:80], 'beitrag': beitrag,
                'erstbeitrag': erst if 0 < erst < beitrag else 0, 'tage': max(1, min(365, int(d.get('erstbeitrag_tage', 30)))), 'satzung': satzung if satzung.startswith(('https://', '/')) else ''}
    except Exception:
        return None


IMPRESSUM_STD = {
    'firma': 'LIQUELL GmbH', 'strasse': 'Burckhardtstraße 1, Suite 24', 'ort': '30163 Hannover',
    'zusatz': 'Die Gesellschaft hat die Umbenennung in Proteus GmbH beschlossen. Die Eintragung im Handelsregister steht noch aus.',
    'vertreten': 'den Geschäftsführer Gary Sutherland', 'email': 'email@finagator.com', 'telefon': '0800 32 32 32 8',
    'gericht': 'Amtsgericht Hannover', 'nummer': 'HRB 230465', 'ustid': '', 'verantwortlich': 'Jörg Braunsdorf, Anschrift wie oben',
    'rechtsberatung': 'Der Check rechnet mit allgemein veröffentlichten Speicherfristen aus {deinen|Ihren} Angaben. Er prüft keinen Einzelfall und ersetzt keine Rechtsberatung.',
    'streit': 'Wir sind nicht bereit und nicht verpflichtet, an Streitbeilegungsverfahren vor einer Verbraucherschlichtungsstelle teilzunehmen.',
    'entwurf': True, 'abschnitte': [], 'stand': 0}
IMPRESSUM_LAENGE = {'firma': 120, 'strasse': 120, 'ort': 120, 'zusatz': 600, 'vertreten': 200, 'email': 200, 'telefon': 40, 'gericht': 120, 'nummer': 60,
                    'ustid': 40, 'verantwortlich': 300, 'rechtsberatung': 1500, 'streit': 1500}
IMPRESSUM_MEHRZEILIG = ('zusatz', 'verantwortlich', 'rechtsberatung', 'streit')
MAX_ABSCHNITTE = 8


def impressum_text(wert, laenge, mehrzeilig):
    t = str(wert if wert is not None else '').replace('\r\n', '\n').replace('\r', '\n')
    t = re.sub(r'[\x00-\x09\x0b-\x1f\x7f]', ' ', t)
    if not mehrzeilig: t = re.sub(r'\s+', ' ', t)
    else: t = re.sub(r'\n{3,}', '\n\n', '\n'.join(z.rstrip() for z in t.split('\n')))
    return t.strip()[:laenge]


def impressum_sauber(d):
    """Angaben fürs Impressum auf das Erlaubte kürzen. Gibt (Angaben, Fehler) zurück."""
    aus = {n: impressum_text(d.get(n), l, n in IMPRESSUM_MEHRZEILIG) for n, l in IMPRESSUM_LAENGE.items()}
    if not (aus['firma'] and aus['strasse'] and aus['ort']): return None, 'pflicht'
    if not MAIL_RE.match(aus['email']) or re.search(r'[\s,;<>"]', aus['email']): return None, 'email'
    aus['entwurf'] = d.get('entwurf') is True
    aus['abschnitte'] = []
    roh = d.get('abschnitte') if isinstance(d.get('abschnitte'), list) else []
    for a in roh[:MAX_ABSCHNITTE]:
        if not isinstance(a, dict): continue
        titel, text = impressum_text(a.get('titel'), 120, False), impressum_text(a.get('text'), 3000, True)
        if titel and text: aus['abschnitte'].append({'titel': titel, 'text': text})
    return aus, None


def impressum():
    """Angaben fürs Impressum: DATEN/impressum.json, sonst der Stand aus dem Code. Der Verwalter ändert sie in der App."""
    try:
        with open(os.path.join(DATEN, 'impressum.json'), encoding='utf-8') as f: d = json.load(f)
        aus, falsch = impressum_sauber(d)
        if falsch: return dict(IMPRESSUM_STD)
        aus['stand'] = int(d.get('stand') or 0)
        return aus
    except Exception:
        return dict(IMPRESSUM_STD)


def beitrag_fuer(ve, k, jetzt):
    """Beitrag in Cent. Für alle Mitglieder gleich, unabhängig von einem Kauf beim Betreiber der App."""
    return (ve['beitrag'], 0)


def zweck(k):
    return 'Beitritt %06d %s' % (k['id'], (k['nachname'] or k['vorname'])[:40])


def euro(cent):
    return ('%.2f' % (cent / 100)).replace('.', ',') + ' €'


def iban_schoen(iban):
    return ' '.join(iban[i:i + 4] for i in range(0, len(iban), 4))


def mail_beitritt(konto, ve, betrag, art):
    """art: antrag (an den Kunden, mit Bankverbindung), neu (an die Verwalter), aufnahme (an den Kunden nach Zahlungseingang)."""
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    if art == 'neu':
        return 'Neuer Beitrittsantrag', '\n'.join([gruss, '', 'es gibt einen neuen Beitrittsantrag.', '', 'Zur Übersicht:', SEITE + '/#kunden', '', 'FinaGator', SEITE]) + '\n'
    if art == 'aufnahme':
        zeilen = [gruss, '', ('dein Beitrag ist eingegangen. Du bist jetzt Mitglied im Verein %s.' if du else 'Ihr Beitrag ist eingegangen. Sie sind jetzt Mitglied im Verein %s.') % ve['name'],
                  ('Deine Mitgliedsnummer: %s' if du else 'Ihre Mitgliedsnummer: %s') % mg(konto['mitglied_nr']), '',
                  ('Was du als Mitglied bekommst:' if du else 'Was Sie als Mitglied bekommen:'), '',
                  '- Den Rundbrief mit neuen Urteilen, einfach erklärt.',
                  '- Die Wissensdatenbank des Vereins, vollständig.',
                  '- Einladungen zu den Infoabenden und zur Mitgliederversammlung.',
                  ('- Den Zusatz „Mitglied im Verein“ mit deiner Mitgliedsnummer in deinen Briefen.' if du
                   else '- Den Zusatz „Mitglied im Verein“ mit Ihrer Mitgliedsnummer in Ihren Briefen.'), '',
                  ('Den nächsten Rundbrief bekommst du an diese Adresse.' if du else 'Den nächsten Rundbrief bekommen Sie an diese Adresse.'), '', 'Zum Vereinsbereich:', SEITE + '/#verein']
        return ('Willkommen im Verein %s' % ve['name']), '\n'.join(zeilen + ['', 'FinaGator', SEITE]) + '\n'
    zeilen = [gruss, '', ('dein Antrag auf Mitgliedschaft im Verein %s ist eingegangen.' if du else 'Ihr Antrag auf Mitgliedschaft im Verein %s ist eingegangen.') % ve['name'],
              ('Bitte überweise den Beitrag für das erste Jahr:' if du else 'Bitte überweisen Sie den Beitrag für das erste Jahr:'), '',
              'Betrag: ' + euro(betrag), 'Empfänger: ' + ve['inhaber'], 'IBAN: ' + iban_schoen(ve['iban'])] + (['BIC: ' + ve['bic']] if ve['bic'] else []) + (['Bank: ' + ve['bank']] if ve['bank'] else []) + [
              'Verwendungszweck: ' + zweck(konto), '',
              ('Sobald der Beitrag eingegangen ist, schalten wir die Mitgliedschaft frei. Das dauert nach der Überweisung in der Regel ein bis drei Werktage. Du bekommst dann eine E-Mail.' if du
               else 'Sobald der Beitrag eingegangen ist, schalten wir die Mitgliedschaft frei. Das dauert nach der Überweisung in der Regel ein bis drei Werktage. Sie bekommen dann eine E-Mail.'),
              ('Bitte gib den Verwendungszweck genau so an, damit wir die Zahlung zuordnen können.' if du else 'Bitte geben Sie den Verwendungszweck genau so an, damit wir die Zahlung zuordnen können.')]
    return ('Dein Antrag auf Mitgliedschaft' if du else 'Ihr Antrag auf Mitgliedschaft'), '\n'.join(zeilen + ['', 'FinaGator', SEITE]) + '\n'


def mail_support(konto, neu):
    """Nur der Hinweis, dass es etwas gibt. Der Inhalt der Anfrage steht nicht in der E-Mail."""
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    if neu: zeilen = [gruss, '', 'es gibt eine neue Support-Anfrage.', '', 'Zur Übersicht:', SEITE + '/#kunden']
    else: zeilen = [gruss, '', ('der Support hat auf deine Anfrage geantwortet.' if du else 'der Support hat auf Ihre Anfrage geantwortet.'), '', 'Zur Antwort:', SEITE + '/#support']
    return ('Neue Support-Anfrage' if neu else 'Antwort vom Support'), '\n'.join(zeilen + ['', 'FinaGator', SEITE]) + '\n'


def mail_text(konto, link, code):
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    zeilen = [
        gruss, '',
        ('hier ist dein Zugang zu Mein FinaGator.' if du else 'hier ist Ihr Zugang zu Mein FinaGator.'), '',
        'Direkt anmelden:', link, '',
        (('Oder trag diesen Code auf der Seite ein: %s' if du else 'Oder tragen Sie diesen Code auf der Seite ein: %s') % code), '',
        'Link und Code gelten %d Minuten und nur einmal.' % ZUGANG_MINUTEN,
        ('Wenn du das nicht angefordert hast, kannst du diese E-Mail ignorieren.' if du
         else 'Wenn Sie das nicht angefordert haben, können Sie diese E-Mail ignorieren.'), '',
        'FinaGator', SEITE,
    ]
    betreff = ('Dein Zugang zu Mein FinaGator' if du else 'Ihr Zugang zu Mein FinaGator')
    return betreff, '\n'.join(zeilen) + '\n'


def mail_ergebnis(k, link, tipps):
    du = k['anrede'] == 'du'; name = 'SCHUFA-Check' if k['art'] == 'schufa' else 'INKASSO-Check'
    gruss = ('Hallo %s,' % k['vorname']) if du else ('Guten Tag %s %s,' % (k['vorname'], k['nachname']))
    zeilen = [gruss, '', ('dein %s ist ausgewertet.' if du else 'Ihr %s ist ausgewertet.') % name, '',
        'Zum Ergebnis:', link, '',
        'Der Link gilt %d Tage. %s' % (ERGEBNIS_TAGE, 'Gib ihn bitte nicht weiter, denn er öffnet dein Ergebnis ohne Anmeldung.' if du else 'Geben Sie ihn bitte nicht weiter, denn er öffnet Ihr Ergebnis ohne Anmeldung.'), '']
    if tipps: zeilen += [('Du hast angekreuzt, dass du auch Tipps zu SCHUFA und INKASSO per E-Mail bekommen möchtest. Mit dem Klick auf den Link bestätigst du das. Abmelden kannst du dich jederzeit mit einer kurzen Antwort auf diese E-Mail.' if du
        else 'Sie haben angekreuzt, dass Sie auch Tipps zu SCHUFA und INKASSO per E-Mail bekommen möchten. Mit dem Klick auf den Link bestätigen Sie das. Abmelden können Sie sich jederzeit mit einer kurzen Antwort auf diese E-Mail.'), '']
    zeilen += [('Wenn du keinen Check gemacht hast, ignoriere diese E-Mail bitte.' if du else 'Wenn Sie keinen Check gemacht haben, ignorieren Sie diese E-Mail bitte.'), '',
        'FinaGator', SEITE, 'Impressum: %s/impressum.html' % SEITE]
    return ('Dein Ergebnis aus dem %s' if du else 'Ihr Ergebnis aus dem %s') % name, '\n'.join(zeilen) + '\n'


def ergebnisse_aufraeumen(v):
    """Nach Ablauf verschwindet das Ergebnis. Die Adresse bleibt nur, wenn Tipps gewünscht und über den Link bestätigt sind."""
    jetzt = int(time.time())
    v.execute('DELETE FROM ergebnis WHERE ablauf<? AND NOT (tipps=1 AND geoeffnet>0)', (jetzt,))
    v.execute("UPDATE ergebnis SET daten='', token_hash='' WHERE ablauf<? AND daten<>''", (jetzt,))


def mail_wechsel(konto, code):
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    zeilen = [gruss, '',
        ('diese Adresse soll deine neue E-Mail-Adresse bei Mein FinaGator werden.' if du
         else 'diese Adresse soll Ihre neue E-Mail-Adresse bei Mein FinaGator werden.'), '',
        ('Trag zum Bestätigen diesen Code auf der Seite ein: %s' if du else 'Tragen Sie zum Bestätigen diesen Code auf der Seite ein: %s') % code, '',
        'Der Code gilt %d Minuten.' % ZUGANG_MINUTEN,
        ('Wenn du das nicht angefordert hast, kannst du diese E-Mail ignorieren.' if du
         else 'Wenn Sie das nicht angefordert haben, können Sie diese E-Mail ignorieren.'), '',
        'FinaGator', SEITE]
    return 'Neue E-Mail-Adresse bestätigen', '\n'.join(zeilen) + '\n'


def mail_frist(konto, anzahl):
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    was = ('bei einem Brief in deiner Akte' if du else 'bei einem Brief in Ihrer Akte') if anzahl == 1 else (('bei %d Briefen in deiner Akte' if du else 'bei %d Briefen in Ihrer Akte') % anzahl)
    zeilen = [gruss, '', was + ' ist die Antwortfrist abgelaufen, ohne dass eine Antwort eingetragen ist.', '',
        ('In der Akte steht, wie es weitergehen kann: zum Beispiel mit einem Folgebrief oder mit der Übergabe der ganzen Akte als PDF an eine Anwältin oder einen Anwalt. Ist inzwischen eine Antwort gekommen, trag sie dort bitte ein.' if du
         else 'In der Akte steht, wie es weitergehen kann: zum Beispiel mit einem Folgebrief oder mit der Übergabe der ganzen Akte als PDF an eine Anwältin oder einen Anwalt. Ist inzwischen eine Antwort gekommen, tragen Sie sie dort bitte ein.'), '',
        'Zur Akte:', SEITE + '/#briefe', '',
        ('Diese Erinnerung kannst du unter „Mein Konto“ bei „Meine Daten“ abschalten.' if du else 'Diese Erinnerung können Sie unter „Mein Konto“ bei „Meine Daten“ abschalten.'), '',
        'FinaGator', SEITE]
    return 'Antwortfrist abgelaufen', '\n'.join(zeilen) + '\n'


def mail_termin(konto, anzahl):
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    was = ('bei einem Schreiben in deiner Akte' if du else 'bei einem Schreiben in Ihrer Akte') if anzahl == 1 else (('bei %d Schreiben in deiner Akte' if du else 'bei %d Schreiben in Ihrer Akte') % anzahl)
    zeilen = [gruss, '', was + ' läuft in den nächsten Tagen eine Frist ab oder steht ein Termin an.', '',
        ('Bitte sieh in der Akte nach, was bis wann zu tun ist.' if du else 'Bitte sehen Sie in der Akte nach, was bis wann zu tun ist.'), '',
        'Zur Akte:', SEITE + '/#akte', '',
        ('Diese Erinnerung kannst du unter „Mein Konto“ bei „Meine Daten“ abschalten.' if du else 'Diese Erinnerung können Sie unter „Mein Konto“ bei „Meine Daten“ abschalten.'), '',
        'FinaGator', SEITE]
    return 'Eine Frist läuft ab', '\n'.join(zeilen) + '\n'


def mail_rate(konto, anzahl):
    du = konto['anrede'] == 'du'
    gruss = ('Hallo %s,' % konto['vorname']) if du else ('Guten Tag %s %s,' % (konto['vorname'], konto['nachname']))
    was = ('in einem Fall deiner Akte' if du else 'in einem Fall Ihrer Akte') if anzahl == 1 else (('in %d Fällen deiner Akte' if du else 'in %d Fällen Ihrer Akte') % anzahl)
    zeilen = [gruss, '', was + ' steht nach dem eingetragenen Ratenplan in den nächsten Tagen eine Rate an.', '',
        ('Betrag und Tag stehen im Fall unter „Zahlungen und Raten“. Hast du gezahlt, lade den Zahlungsbeleg dort hoch oder trag die Zahlung ein.' if du
         else 'Betrag und Tag stehen im Fall unter „Zahlungen und Raten“. Haben Sie gezahlt, laden Sie den Zahlungsbeleg dort hoch oder tragen Sie die Zahlung ein.'), '',
        'Zur Akte:', SEITE + '/#akte', '',
        ('Diese Erinnerung kannst du unter „Mein Konto“ bei „Meine Daten“ abschalten.' if du else 'Diese Erinnerung können Sie unter „Mein Konto“ bei „Meine Daten“ abschalten.'), '',
        'FinaGator', SEITE]
    return 'Eine Rate steht an', '\n'.join(zeilen) + '\n'


def rate_termin(plan, zahlungen):
    """Nächster Termin für eine Rate: vier Wochen nach der letzten Ratenzahlung. Ein von Hand eingetragener Termin gilt, bis dafür eine Ratenzahlung eingetragen ist.
    plan: {'betrag': Cent, 'ab': 'JJJJ-MM-TT'} oder {'aus': True} oder None, zahlungen: [(datum, zahlart)]. Dieselbe Regel steht in public/index.html (rateTermin)."""
    plan = plan if isinstance(plan, dict) else {}
    if plan.get('aus'): return ''
    raten = sorted(d for d, art in zahlungen if d and art == 'rate'); letzte = raten[-1] if raten else ''
    ab = plan.get('ab') if isinstance(plan.get('ab'), str) and ISO_RE.match(plan.get('ab')) else ''
    try:
        tag = lambda t: datetime.date(*(int(x) for x in t.split('-')))
        # Der eingetragene Termin gilt, bis dafür gezahlt ist: eine Ratenzahlung in den 20 Tagen davor oder danach löst ihn ab
        if ab and (not letzte or (tag(ab) - tag(letzte)).days > 20): return ab
        return (tag(letzte) + datetime.timedelta(days=28)).isoformat() if letzte else ''
    except ValueError:
        return ''


def erinnern():
    """Ein Durchlauf: je Mitglied eine E-Mail, wenn bei Vorgängen die Frist abgelaufen ist und noch nicht erinnert wurde. Je Fall zählt der jeweils letzte Brief an jeden Empfänger."""
    if not mail_bereit(): return 0
    heute = time.strftime('%Y-%m-%d'); verschickt = 0
    with db() as v:
        offen = {}
        for z in v.execute("""SELECT a.id, a.konto_id FROM akte a JOIN konten k ON k.id=a.konto_id JOIN fall f ON f.id=a.fall_id
                              WHERE k.verwaltung=1 AND f.abgeschlossen=0 AND a.erinnert=0 AND ((a.antwort_am='' AND a.ergebnis='' AND a.frist<?) OR (a.ergebnis='bestaetigt' AND a.wieder<>'' AND a.wieder<=?))
                              AND a.id=(SELECT b.id FROM akte b WHERE b.fall_id=a.fall_id AND b.empfaenger=a.empfaenger ORDER BY b.verschickt DESC, b.id DESC LIMIT 1)""", (heute, heute)):
            offen.setdefault(z['konto_id'], []).append(z['id'])
        for kid, ids in offen.items():
            k = v.execute('SELECT * FROM konten WHERE id=?', (kid,)).fetchone()
            try:
                an = json.loads(k['brief_json']) if k['brief_json'] else {}
            except Exception:
                an = {}
            if not an.get('erinnern', True): continue
            betreff, text = mail_frist(k, len(ids))
            try:
                sende(k['email'], betreff, text)
            except Exception as e:
                log('erinnerung', type(e).__name__); continue
            v.execute('UPDATE akte SET erinnert=? WHERE id IN (%s)' % ','.join('?' * len(ids)), [int(time.time())] + ids)
            v.commit(); verschickt += 1
        # Fristen und Termine aus erhaltenen Schreiben: drei Tage vorher, einmal
        bald = time.strftime('%Y-%m-%d', time.localtime(time.time() + 3 * 86400)); nah = {}
        for z in v.execute("""SELECT e.id, e.konto_id FROM ereignis e JOIN konten k ON k.id=e.konto_id JOIN fall f ON f.id=e.fall_id
                              WHERE k.verwaltung=1 AND f.abgeschlossen=0 AND e.art IN ('eingang','gericht') AND e.frist<>'' AND e.erledigt=0
                              AND e.erinnert=0 AND e.frist>=? AND e.frist<=?""", (heute, bald)):
            nah.setdefault(z['konto_id'], []).append(z['id'])
        for kid, ids in nah.items():
            k = v.execute('SELECT * FROM konten WHERE id=?', (kid,)).fetchone()
            try:
                an = json.loads(k['brief_json']) if k['brief_json'] else {}
            except Exception:
                an = {}
            if not an.get('erinnern', True): continue
            betreff, text = mail_termin(k, len(ids))
            try:
                sende(k['email'], betreff, text)
            except Exception as e:
                log('erinnerung', type(e).__name__); continue
            v.execute('UPDATE ereignis SET erinnert=? WHERE id IN (%s)' % ','.join('?' * len(ids)), [int(time.time())] + ids)
            v.commit(); verschickt += 1
        # Ratenplan: drei Tage vor der nächsten Rate, je Termin einmal
        raten = {}
        for z in v.execute("""SELECT f.id, f.konto_id, f.rate_json, f.rate_erinnert FROM fall f JOIN konten k ON k.id=f.konto_id
                              WHERE k.verwaltung=1 AND f.abgeschlossen=0 AND (f.rate_json<>'' OR EXISTS (SELECT 1 FROM ereignis e WHERE e.fall_id=f.id AND e.zahlart='rate'))""").fetchall():
            try:
                plan = json.loads(z['rate_json']) if z['rate_json'] else None
            except Exception:
                plan = None
            termin = rate_termin(plan, [(e['datum'], e['zahlart']) for e in v.execute("SELECT datum, zahlart FROM ereignis WHERE fall_id=? AND art='zahlung'", (z['id'],))])
            if termin and heute <= termin <= bald and z['rate_erinnert'] != termin: raten.setdefault(z['konto_id'], []).append((z['id'], termin))
        for kid, liste in raten.items():
            k = v.execute('SELECT * FROM konten WHERE id=?', (kid,)).fetchone()
            try:
                an = json.loads(k['brief_json']) if k['brief_json'] else {}
            except Exception:
                an = {}
            if not an.get('erinnern', True): continue
            betreff, text = mail_rate(k, len(liste))
            try:
                sende(k['email'], betreff, text)
            except Exception as e:
                log('erinnerung', type(e).__name__); continue
            for fid, termin in liste: v.execute('UPDATE fall SET rate_erinnert=? WHERE id=?', (termin, fid))
            v.commit(); verschickt += 1
    return verschickt


def erinnerer():
    while True:
        time.sleep(1800)
        try:
            with db() as v: ergebnisse_aufraeumen(v)
            if 8 <= time.localtime().tm_hour < 20: erinnern()
        except Exception as e:
            log('erinnerer', type(e).__name__)


def sende(an, betreff, text):
    if an.endswith(OHNE_MAIL): return   # Konto ohne Adresse: nichts zu verschicken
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
    verwalter = None   # gesetzt, solange ein Verwalter im Konto eines Kunden arbeitet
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
        self.verwalter = None
        z = v.execute('SELECT s.als, k.* FROM sitzungen s JOIN konten k ON k.id=s.konto_id WHERE s.hash=? AND s.ablauf>?', (h(s, GEHEIM), int(time.time()))).fetchone()
        if z and z['als'] and z['admin']:
            # Der Verwalter arbeitet im Konto eines Kunden, den er selbst angelegt hat und dessen Betreuung noch läuft.
            kunde = v.execute('SELECT * FROM konten WHERE id=? AND admin=0 AND (betreuer=? OR freigabe_bis>?)', (z['als'], z['id'], int(time.time()))).fetchone()
            if kunde:
                self.verwalter = z; return kunde
            v.execute('UPDATE sitzungen SET als=0 WHERE hash=?', (h(s, GEHEIM),))
        return z

    def koerper(self, grenze=4096):
        if 'application/json' not in self.headers.get('Content-Type', ''): return None
        herkunft = self.headers.get('Origin')
        if herkunft and herkunft.rstrip('/') != SEITE: return None
        n = int(self.headers.get('Content-Length') or 0)
        if n <= 0 or n > grenze: return None
        try:
            d = json.loads(self.rfile.read(n))
            return d if isinstance(d, dict) else None
        except Exception:
            return None

    def roh(self, status, art, daten):
        self.send_response(status)
        self.send_header('Content-Type', art)
        self.send_header('Content-Length', str(len(daten)))
        self.send_header('Cache-Control', 'private, no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers(); self.wfile.write(daten)

    def profil(self, k):
        try:
            angaben = json.loads(k['brief_json']) if k['brief_json'] else {}
        except Exception:
            angaben = {}
        vertritt = getattr(self, 'verwalter', None)
        return {'vertretung': bool(vertritt), 'betreut': bool(k['betreuer']), 'freigabe_bis': k['freigabe_bis'] if k['freigabe_bis'] > time.time() else 0, 'admin': bool(k['admin']) and not vertritt, 'briefdaten': angaben, 'vorgemerkt': bool(k['vormerkung']), 'angemeldet': True, 'vorname': k['vorname'], 'nachname': k['nachname'], 'anrede': k['anrede'], 'email': '' if k['email'].endswith(OHNE_MAIL) else k['email'],
                'briefpaket': bool(k['briefpaket']), 'verwaltung': bool(k['verwaltung']), 'preise': preise(),
                'mitglied': bool(k['mitglied']), 'mitglied_nr': mg(k['mitglied_nr']) if k['mitglied'] else '', 'bild': k['bild_stand'] if k['bild'] else 0,
                'check_stand': k['check_stand'] if k['check_json'] else 0,
                'neu_email': k['neu_email'] if k['neu_email'] and k['neu_ablauf'] > time.time() else '', 'beitritt': self.beitritt_stand(k)}

    @staticmethod
    def beitritt_stand(k):
        # Was der Nutzer zum Beitritt sieht. None: Verein noch nicht eingerichtet, es bleibt bei der Vormerkung.
        ve, jetzt = verein(), int(time.time())
        if not ve: return None
        betrag, bis = beitrag_fuer(ve, k, jetzt)
        aus = {'verein': ve['name'], 'beitrag': ve['beitrag'], 'betrag': betrag, 'ermaessigt_bis': bis, 'satzung': ve['satzung'], 'antrag': k['antrag'], 'seit': k['mitglied_seit'] if k['mitglied'] else 0}
        if k['antrag'] and not k['mitglied']:
            aus.update({'betrag': k['antrag_betrag'] or betrag, 'inhaber': ve['inhaber'], 'iban': iban_schoen(ve['iban']), 'bic': ve['bic'], 'bank': ve['bank'], 'zweck': zweck(k)})
        return aus

    def beitritt(self, v, k, d):
        """Beitrittsantrag stellen oder zurücknehmen. Freigeschaltet wird erst nach Zahlungseingang durch den Verwalter."""
        ve, jetzt, aktion = verein(), int(time.time()), d.get('aktion')
        if not ve: return self.antwort(409, {'fehler': 'verein'})
        if k['mitglied']: return self.antwort(409, {'fehler': 'mitglied'})
        if aktion == 'zurueck':
            v.execute('UPDATE konten SET antrag=0, antrag_betrag=0 WHERE id=?', (k['id'],)); return self.fertig(v, k)
        if aktion != 'stellen': return self.antwort(400, {'fehler': 'angaben'})
        if not d.get('einverstanden'): return self.antwort(400, {'fehler': 'einverstanden'})
        try: bd = json.loads(k['brief_json']) if k['brief_json'] else {}
        except Exception: bd = {}
        if not (k['nachname'] and bd.get('strasse') and bd.get('plz') and bd.get('ort') and bd.get('geburtsdatum')): return self.antwort(400, {'fehler': 'anschrift'})
        if k['email'].endswith(OHNE_MAIL): return self.antwort(400, {'fehler': 'email'})
        if not k['antrag']:
            betrag, _ = beitrag_fuer(ve, k, jetzt)
            v.execute('UPDATE konten SET antrag=?, antrag_betrag=?, vormerkung=0 WHERE id=?', (jetzt, betrag, k['id']))
            k = v.execute('SELECT * FROM konten WHERE id=?', (k['id'],)).fetchone()
            try:
                betreff, text = mail_beitritt(k, ve, betrag, 'antrag'); sende(k['email'], betreff, text)
                for a in v.execute('SELECT * FROM konten WHERE admin=1').fetchall():
                    betreff, text = mail_beitritt(a, ve, betrag, 'neu'); sende(a['email'], betreff, text)
            except Exception as e:
                log('beitritt-mail', type(e).__name__)
        self.fertig(v, k)

    def do_GET(self):
        pfad = self.path.split('?')[0]
        if pfad == '/konto/impressum': return self.antwort(200, impressum())   # öffentlich: die Seite Impressum liest hier
        if pfad not in ('/konto/ich', '/konto/bild', '/konto/check', '/konto/akte', '/konto/akte-datei', '/konto/wissen', '/konto/bausteine', '/konto/anleitungen', '/konto/support-datei'):
            return self.antwort(404, {'fehler': 'unbekannt'})
        with db() as v:
            k = self.konto(v)
        if pfad == '/konto/ich':
            if not k: return self.antwort(200, {'angemeldet': False, 'bereit': mail_bereit()})
            return self.antwort(200, self.profil(k))
        if not k: return self.antwort(401, {'fehler': 'anmelden'})
        if pfad == '/konto/wissen': return self.antwort(200, {'themen': wissen(bool(k['mitglied']))})
        if pfad == '/konto/bausteine': return self.antwort(200, {'bausteine': bausteine(bool(k['mitglied']))})
        if pfad == '/konto/anleitungen': return self.antwort(200, anleitungen(bool(k['mitglied'])))
        if pfad == '/konto/support-datei':
            # Anhang einer Support-Anfrage: für das Konto, dem die Anfrage gehört, und für den Verwalter
            m = re.search(r'[?&]id=(\d+)', self.path)
            with db() as v:
                z = v.execute('SELECT d.*, t.konto_id FROM ticket_datei d JOIN ticket t ON t.id=d.ticket_id WHERE d.id=?', (int(m.group(1)) if m else 0,)).fetchone()
            if not z or not (z['konto_id'] == k['id'] or (k['admin'] and not self.verwalter)): return self.antwort(404, {'fehler': 'keins'})
            daten = bytes(z['daten']); sicher = re.sub(r'[^A-Za-z0-9._ -]', '_', z['name'])[:80] or 'datei'
            self.send_response(200)
            self.send_header('Content-Type', z['typ']); self.send_header('Content-Length', str(len(daten)))
            self.send_header('Content-Disposition', 'inline; filename="%s"' % sicher)
            self.send_header('Cache-Control', 'private, no-store'); self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers(); self.wfile.write(daten); return
        if pfad in ('/konto/akte', '/konto/akte-datei'):
            if not k['verwaltung']: return self.antwort(403, {'fehler': 'verwaltung'})
            with db() as v:
                if pfad == '/konto/akte': return self.antwort(200, {'faelle': self.faelle(v, k), 'schulden': json.loads(k['schulden_json']) if k['schulden_json'] else None})
                m = re.search(r'[?&]id=(\d+)', self.path)
                z = v.execute('SELECT * FROM akte_datei WHERE id=? AND konto_id=?', (int(m.group(1)) if m else 0, k['id'])).fetchone()
            if not z: return self.antwort(404, {'fehler': 'keins'})
            daten = bytes(z['daten']); sicher = re.sub(r'[^A-Za-z0-9._ -]', '_', z['name'])[:80] or 'datei'
            self.send_response(200)
            self.send_header('Content-Type', z['typ']); self.send_header('Content-Length', str(len(daten)))
            self.send_header('Content-Disposition', 'attachment; filename="%s"' % sicher)
            self.send_header('Cache-Control', 'private, no-store'); self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers(); self.wfile.write(daten); return
        if pfad == '/konto/bild':
            if not k['bild']: return self.antwort(404, {'fehler': 'keins'})
            return self.roh(200, 'image/jpeg', bytes(k['bild']))
        try:
            daten = json.loads(k['check_json']) if k['check_json'] else None
        except Exception:
            daten = None
        self.antwort(200, {'check': daten, 'stand': k['check_stand'] if daten else 0})

    def do_POST(self):
        pfad = self.path.split('?')[0]
        try:
            if pfad == '/konto/abmelden':
                s = self.sitzung()
                if s:
                    with db() as v: v.execute('DELETE FROM sitzungen WHERE hash=?', (h(s, GEHEIM),))
                return self.antwort(200, {'ok': True}, self.cookie('', 0))
            grenze = {'/konto/bild': MAX_BILD * 2, '/konto/check': MAX_CHECK, '/konto/ergebnis': MAX_CHECK, '/konto/akte': 64 * 1024, '/konto/akte-datei': MAX_DATEI * 2, '/konto/akte-eintrag': MAX_DATEI * 2, '/konto/support': MAX_DATEI * 5, '/konto/kunden': MAX_DATEI * 5, '/konto/impressum': 64 * 1024}.get(pfad, 4096)
            d = self.koerper(grenze)
            if d is None: return self.antwort(400, {'fehler': 'anfrage'})
            if pfad == '/konto/anfordern': return self.anfordern(d)
            if pfad == '/konto/einloesen': return self.einloesen(d)
            if pfad == '/konto/ergebnis': return self.ergebnis(d)
            if pfad == '/konto/ergebnis-lesen': return self.ergebnis_lesen(d)
            eigene = {'/konto/daten': self.daten, '/konto/email': self.email, '/konto/email-code': self.email_code,
                      '/konto/bild': self.bild, '/konto/check': self.check, '/konto/briefdaten': self.briefdaten, '/konto/vormerken': self.vormerken,
                      '/konto/akte': self.akte, '/konto/schulden': self.schulden, '/konto/akte-datei': self.akte_datei, '/konto/akte-eintrag': self.akte_eintrag, '/konto/ansicht': self.ansicht, '/konto/kunden': self.kunden, '/konto/betreuung': self.betreuung, '/konto/support': self.support, '/konto/beitritt': self.beitritt, '/konto/impressum': self.impressum_speichern}
            if pfad not in eigene: return self.antwort(404, {'fehler': 'unbekannt'})
            with db() as v:
                k = self.konto(v)
                if not k: return self.antwort(401, {'fehler': 'anmelden'})
                # In Vertretung bleiben Zugang und Verwalter-Schalter des Kunden unberührt.
                if self.verwalter and pfad in ('/konto/email', '/konto/email-code', '/konto/ansicht', '/konto/betreuung', '/konto/support', '/konto/beitritt'): return self.antwort(403, {'fehler': 'vertretung'})
                eigene[pfad](v, k, d)
        except Exception as e:
            log(pfad, type(e).__name__)
            self.antwort(500, {'fehler': 'dienst'})

    @staticmethod
    def schufa_angaben(roh):
        """Einträge eines SCHUFA-Checks auf das Erlaubte kürzen. Leer, wenn nichts Brauchbares kommt."""
        if not isinstance(roh, dict) or not isinstance(roh.get('eintraege'), list) or not 0 < len(roh['eintraege']) <= 200: return ''
        tag = lambda w: w if isinstance(w, str) and ISO_RE.match(w) else None
        aus = []
        for e in roh['eintraege']:
            if not isinstance(e, dict) or not re.match(r'^[a-z]{1,20}$', str(e.get('typ', ''))): return ''
            z = {'typ': e['typ'], 'partner': str(e.get('partner') or '')[:200], 'notiz': str(e.get('notiz') or '')[:500], 'meldung': tag(e.get('meldung')), 'stichtag': tag(e.get('stichtag'))}
            for n in ('bezahlt', 'bestritten', 'teil', 'falsch', 'unbekannt', 'pruefen'): z[n] = e.get(n) is True
            if isinstance(e.get('melde'), dict): z['melde'] = {str(n)[:20]: w for n, w in list(e['melde'].items())[:10] if isinstance(w, bool)}
            aus.append(z)
        return json.dumps({'eintraege': aus, 'kopie': tag(roh.get('kopie'))}, ensure_ascii=False)

    def ergebnis(self, d):
        """Check ohne Konto: Ergebnis ablegen und den Link dazu per E-Mail schicken."""
        art = d.get('art'); anrede = d.get('anrede'); email = str(d.get('email', '')).strip().lower()
        vor, nach = (re.sub(r'\s+', ' ', str(d.get(n) or '')).strip() for n in ('vorname', 'nachname'))
        if art not in ('schufa', 'inkasso') or anrede not in ('du', 'sie'): return self.antwort(400, {'fehler': 'angaben'})
        if not MAIL_RE.match(email) or len(email) > 200 or re.search(r'[\s,;<>"]', email) or email.endswith(OHNE_MAIL): return self.antwort(400, {'fehler': 'email'})
        # Der Name steht in der E-Mail: nur Buchstaben, damit niemand darüber fremde Texte verschickt.
        if not vor or (anrede == 'sie' and not nach) or len(vor) > 40 or len(nach) > 60 or any(not (c.isalpha() or c in " -'’.") for c in vor + nach): return self.antwort(400, {'fehler': 'name'})
        daten = self.schufa_angaben(d.get('check')) if art == 'schufa' else self.pruefung(d.get('check'))
        if not daten: return self.antwort(400, {'fehler': 'angaben'})
        if not mail_bereit(): return self.antwort(503, {'fehler': 'mail'})
        if not BREMSE.frei('ergebnis', self.ip()) or not BREMSE.frei('ergebnis_an', email): return self.antwort(429, {'fehler': 'zuviel'})
        jetzt = int(time.time()); token = secrets.token_urlsafe(32); tipps = int(d.get('tipps') is True)
        with db() as v:
            ergebnisse_aufraeumen(v)
            nr = v.execute('INSERT INTO ergebnis(art, email, vorname, nachname, anrede, daten, token_hash, tipps, angelegt, ablauf) VALUES(?,?,?,?,?,?,?,?,?,?)',
                           (art, email, vor, nach, anrede, daten, h(token, GEHEIM), tipps, jetzt, jetzt + ERGEBNIS_TAGE * 86400)).lastrowid
        betreff, text = mail_ergebnis({'art': art, 'anrede': anrede, 'vorname': vor, 'nachname': nach}, '%s/%shelp/#ergebnis=%s' % (SEITE, art, token), tipps)
        try:
            sende(email, betreff, text)
        except Exception as e:
            log('ergebnis', type(e).__name__)
            with db() as v: v.execute('DELETE FROM ergebnis WHERE id=?', (nr,))
            return self.antwort(502, {'fehler': 'versand'})
        self.antwort(200, {'ok': True, 'tage': ERGEBNIS_TAGE})

    def ergebnis_lesen(self, d):
        if not BREMSE.frei('ergebnis_lesen', self.ip()): return self.antwort(429, {'fehler': 'zuviel'})
        jetzt = int(time.time()); token = str(d.get('token', ''))
        with db() as v:
            z = v.execute("SELECT * FROM ergebnis WHERE token_hash=? AND token_hash<>'' AND ablauf>?", (h(token, GEHEIM), jetzt)).fetchone() if token else None
            if not z: return self.antwort(404, {'fehler': 'abgelaufen'})
            if not z['geoeffnet']: v.execute('UPDATE ergebnis SET geoeffnet=? WHERE id=?', (jetzt, z['id']))
        self.antwort(200, {'art': z['art'], 'vorname': z['vorname'], 'nachname': z['nachname'], 'anrede': z['anrede'], 'check': json.loads(z['daten'])})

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


    def impressum_speichern(self, v, k, d):
        """Verwalter: Angaben fürs Impressum ändern. Sie liegen in DATEN/impressum.json, nicht im Repository."""
        if self.verwalter or not k['admin']: return self.antwort(403, {'fehler': 'verwalter'})
        aus, falsch = impressum_sauber(d)
        if falsch: return self.antwort(400, {'fehler': falsch})
        aus['stand'] = int(time.time())
        ziel = os.path.join(DATEN, 'impressum.json'); neu = ziel + '.neu'
        with open(neu, 'w', encoding='utf-8') as f: json.dump(aus, f, ensure_ascii=False, indent=1)
        os.replace(neu, ziel)
        log('impressum', 'gespeichert')
        self.antwort(200, {'ok': True, 'impressum': aus})

    def fertig(self, v, k):
        self.antwort(200, self.profil(v.execute('SELECT * FROM konten WHERE id=?', (k['id'],)).fetchone()))

    def daten(self, v, k, d):
        vor = str(d.get('vorname', '')).strip()[:80]; nach = str(d.get('nachname', '')).strip()[:80]; anrede = str(d.get('anrede', ''))
        if not vor or anrede not in ('du', 'sie') or (anrede == 'sie' and not nach): return self.antwort(400, {'fehler': 'angaben'})
        v.execute('UPDATE konten SET vorname=?, nachname=?, anrede=? WHERE id=?', (vor, nach, anrede, k['id']))
        self.fertig(v, k)

    def email(self, v, k, d):
        neu = str(d.get('email', '')).strip().lower()
        if not MAIL_RE.match(neu) or len(neu) > 200: return self.antwort(400, {'fehler': 'email'})
        if neu == k['email']: return self.antwort(400, {'fehler': 'gleich'})
        if not BREMSE.frei('email', self.ip()): return self.antwort(429, {'fehler': 'zuviel'})
        if not mail_bereit(): return self.antwort(503, {'fehler': 'mail'})
        code = '%06d' % secrets.randbelow(1000000)
        v.execute('UPDATE konten SET neu_email=?, neu_code_hash=?, neu_ablauf=?, neu_versuche=0 WHERE id=?',
                  (neu, h('neu:%d:%s' % (k['id'], code), GEHEIM), int(time.time()) + ZUGANG_MINUTEN * 60, k['id']))
        v.commit()
        # Ist die Adresse schon vergeben, geht keine E-Mail hinaus; die Antwort bleibt gleich.
        if not v.execute('SELECT 1 FROM konten WHERE email=?', (neu,)).fetchone():
            betreff, text = mail_wechsel(k, code)
            try:
                sende(neu, betreff, text)
            except Exception as e:
                log('versand', type(e).__name__)
                return self.antwort(502, {'fehler': 'versand'})
        self.antwort(200, {'ok': True, 'minuten': ZUGANG_MINUTEN})

    def email_code(self, v, k, d):
        code = re.sub(r'\D', '', str(d.get('code', '')))
        offen = k['neu_email'] and k['neu_ablauf'] > time.time()
        if offen and len(code) == 6 and hmac.compare_digest(k['neu_code_hash'] or '', h('neu:%d:%s' % (k['id'], code), GEHEIM)) \
                and not v.execute('SELECT 1 FROM konten WHERE email=?', (k['neu_email'],)).fetchone():
            v.execute('UPDATE konten SET email=neu_email, neu_email=NULL, neu_code_hash=NULL, neu_ablauf=0 WHERE id=?', (k['id'],))
            return self.fertig(v, k)
        if offen:
            v.execute('UPDATE konten SET neu_versuche=neu_versuche+1 WHERE id=?', (k['id'],))
            v.execute('UPDATE konten SET neu_email=NULL, neu_code_hash=NULL, neu_ablauf=0 WHERE id=? AND neu_versuche>=?', (k['id'], MAX_VERSUCHE))
        v.commit()
        self.antwort(403, {'fehler': 'ungueltig'})

    def briefdaten(self, v, k, d):
        angaben = {}
        for feld, laenge in (('strasse', 120), ('plz', 10), ('ort', 80), ('geburtsort', 80)):
            angaben[feld] = str(d.get(feld, '')).strip()[:laenge]
        for feld in ('geburtsdatum', 'kopie'):
            wert = str(d.get(feld, '')).strip()
            angaben[feld] = wert if re.match(r'^\d{4}-\d{2}-\d{2}$', wert) else ''
        try:
            alt = json.loads(k['brief_json']) if k['brief_json'] else {}
        except Exception:
            alt = {}
        angaben['telefon'] = re.sub(r'[^0-9+ /()-]', '', str(d.get('telefon', alt.get('telefon', ''))))[:25].strip()
        angaben['erinnern'] = bool(d.get('erinnern', alt.get('erinnern', True)))
        angaben['whatsapp'] = bool(d.get('whatsapp', alt.get('whatsapp', False))) and bool(angaben['telefon'])
        # Zeitpunkt der Einwilligung festhalten, solange sie besteht
        angaben['whatsapp_seit'] = (alt.get('whatsapp_seit') or int(time.time())) if angaben['whatsapp'] else 0
        v.execute('UPDATE konten SET brief_json=? WHERE id=?', (json.dumps(angaben, ensure_ascii=False), k['id']))
        self.fertig(v, k)

    def ansicht(self, v, k, d):
        # Nur für Konten mit Verwalter-Kennzeichen: die eigene Ansicht umschalten
        # (ohne Kauf, mit Briefpaket, mit Verwaltung, zusätzlich als Mitglied).
        if not k['admin']: return self.antwort(403, {'fehler': 'verwalter'})
        stufe = d.get('stufe')
        if stufe not in ('ohne', 'paket', 'verwaltung', 'mitglied'): return self.antwort(400, {'fehler': 'angaben'})
        v.execute('UPDATE konten SET briefpaket=?, verwaltung=?, mitglied=? WHERE id=?',
                  (int(stufe != 'ohne'), int(stufe in ('verwaltung', 'mitglied')), int(stufe == 'mitglied'), k['id'])); nummern_vergeben(v)
        self.fertig(v, k)

    def betreuung(self, v, k, d):
        # Der Kunde selbst beendet die Mitbetreuung seines Kontos.
        if d.get('ende'): v.execute('UPDATE konten SET betreuer=0 WHERE id=?', (k['id'],))
        self.fertig(v, k)

    @staticmethod
    def tickets(v, wo, werte):
        aus = []
        for t in v.execute('SELECT t.*, k.vorname, k.nachname, k.freigabe_bis FROM ticket t JOIN konten k ON k.id=t.konto_id WHERE %s ORDER BY t.offen DESC, t.geaendert DESC LIMIT 200' % wo, werte).fetchall():
            aus.append({'id': t['id'], 'kunde': t['konto_id'], 'name': ('%s %s' % (t['vorname'], t['nachname'])).strip(), 'betreff': t['betreff'], 'freigabe': bool(t['freigabe']) and t['freigabe_bis'] > time.time(),
                        'offen': bool(t['offen']), 'angelegt': t['angelegt'], 'geaendert': t['geaendert'],
                        'texte': [{'von': x['von'], 'text': x['text'], 'zeit': x['zeit'], 'dateien': [{'id': a['id'], 'name': a['name'], 'typ': a['typ'], 'groesse': a['n']} for a in v.execute('SELECT id, name, typ, LENGTH(daten) AS n FROM ticket_datei WHERE text_id=? ORDER BY id', (x['id'],))]}
                                  for x in v.execute('SELECT id, von, text, zeit FROM ticket_text WHERE ticket_id=? ORDER BY id', (t['id'],)).fetchall()]})
        return aus

    def anhaenge(self, d):
        """Prüft die mitgeschickten Dateien einer Support-Nachricht. None: eine Datei passt nicht."""
        roh = d.get('dateien') or []
        if not isinstance(roh, list) or len(roh) > MAX_ANHANG: return None
        aus = [self.datei_pruefen(x) if isinstance(x, dict) else None for x in roh]
        return None if None in aus else aus

    @staticmethod
    def anhaenge_ablegen(v, tid, text_id, dateien, jetzt):
        frei = MAX_ANHANG_TICKET - v.execute('SELECT COUNT(*) FROM ticket_datei WHERE ticket_id=?', (tid,)).fetchone()[0]
        for name, typ, daten in dateien[:max(0, frei)]:
            v.execute('INSERT INTO ticket_datei(ticket_id, text_id, name, typ, daten, angelegt) VALUES(?,?,?,?,?,?)', (tid, text_id, name, typ, daten, jetzt))

    def support(self, v, k, d):
        """Der Kunde schreibt dem Support und kann dafür sein Konto freischalten."""
        aktion, jetzt = d.get('aktion'), int(time.time())
        if aktion == 'neu':
            betreff, text = str(d.get('betreff', '')).strip()[:160], str(d.get('text', '')).strip()[:4000]
            if not betreff or not text: return self.antwort(400, {'fehler': 'angaben'})
            dateien = self.anhaenge(d)
            if dateien is None: return self.antwort(400, {'fehler': 'datei'})
            if v.execute('SELECT COUNT(*) FROM ticket WHERE konto_id=? AND offen=1', (k['id'],)).fetchone()[0] >= MAX_TICKETS_OFFEN: return self.antwort(400, {'fehler': 'voll'})
            frei = bool(d.get('freigabe'))
            tid = v.execute('INSERT INTO ticket(konto_id, betreff, freigabe, angelegt, geaendert) VALUES(?,?,?,?,?)', (k['id'], betreff, int(frei), jetzt, jetzt)).lastrowid
            self.anhaenge_ablegen(v, tid, v.execute('INSERT INTO ticket_text(ticket_id, von, text, zeit) VALUES(?,?,?,?)', (tid, 'kunde', text, jetzt)).lastrowid, dateien, jetzt)
            if frei: v.execute('UPDATE konten SET freigabe_bis=? WHERE id=?', (jetzt + FREIGABE_TAGE * 86400, k['id']))
            self.support_melden(v, None)
        elif aktion == 'antwort':
            t = v.execute('SELECT * FROM ticket WHERE id=? AND konto_id=?', (d.get('ticket') if isinstance(d.get('ticket'), int) else 0, k['id'])).fetchone()
            text = str(d.get('text', '')).strip()[:4000]
            dateien = self.anhaenge(d)
            if dateien is None: return self.antwort(400, {'fehler': 'datei'})
            if not t or not (text or dateien): return self.antwort(400, {'fehler': 'angaben'})
            self.anhaenge_ablegen(v, t['id'], v.execute('INSERT INTO ticket_text(ticket_id, von, text, zeit) VALUES(?,?,?,?)', (t['id'], 'kunde', text, jetzt)).lastrowid, dateien, jetzt)
            v.execute('UPDATE ticket SET offen=1, geaendert=? WHERE id=?', (jetzt, t['id']))
            self.support_melden(v, None)
        elif aktion == 'freigabe_ende':
            v.execute('UPDATE konten SET freigabe_bis=0 WHERE id=?', (k['id'],))
        elif aktion != 'liste':
            return self.antwort(400, {'fehler': 'angaben'})
        bis = v.execute('SELECT freigabe_bis FROM konten WHERE id=?', (k['id'],)).fetchone()[0]
        self.antwort(200, {'tickets': self.tickets(v, 't.konto_id=?', (k['id'],)), 'freigabe_bis': bis if bis > jetzt else 0})

    @staticmethod
    def support_melden(v, kunde):
        # Neue Anfrage: Hinweis an die Verwalter. Antwort: Hinweis an den Kunden. Ohne Inhalt.
        try:
            if kunde:
                betreff, text = mail_support(kunde, False); sende(kunde['email'], betreff, text)
            else:
                for a in v.execute('SELECT * FROM konten WHERE admin=1').fetchall():
                    betreff, text = mail_support(a, True); sende(a['email'], betreff, text)
        except Exception as e:
            log('support-mail', type(e).__name__)

    @staticmethod
    def wirkung(v):
        """Anonyme Zählung über alle Konten: welcher Brief wie oft verschickt wurde und was zurückkam. Aufschlüsselung erst ab fünf Briefen einer Sorte."""
        heute = time.strftime('%Y-%m-%d'); sorten = {}
        for z in v.execute('SELECT a.kurz, a.titel, a.verschickt, a.frist, a.antwort_am, a.ergebnis, f.bereich FROM akte a JOIN fall f ON f.id=a.fall_id'):
            name = re.sub(r'^S\d ', '', z['kurz'] or z['titel'] or 'Brief')[:120]
            s = sorten.setdefault((z['bereich'], name), {'bereich': z['bereich'], 'brief': name, 'verschickt': 0, 'erledigt': 0, 'teilweise': 0, 'abgelehnt': 0, 'rueckfrage': 0, 'ohne_antwort': 0, 'offen': 0, 'tage': []})
            s['verschickt'] += 1
            if z['ergebnis'] in ('erledigt', 'teilweise', 'abgelehnt', 'rueckfrage'): s[z['ergebnis']] += 1
            elif not z['antwort_am'] and z['frist'] and z['frist'] < heute: s['ohne_antwort'] += 1
            else: s['offen'] += 1
            if z['antwort_am'] and z['verschickt'] and z['ergebnis'] != 'bestaetigt':
                try: s['tage'].append((time.mktime(time.strptime(z['antwort_am'], '%Y-%m-%d')) - time.mktime(time.strptime(z['verschickt'], '%Y-%m-%d'))) // 86400)
                except ValueError: pass
        aus = []
        for s in sorted(sorten.values(), key=lambda x: -x['verschickt']):
            t = sorted(s.pop('tage')); s['tage_mitte'] = int(t[len(t) // 2]) if len(t) >= 5 else None
            if s['verschickt'] < 5: s = {'bereich': s['bereich'], 'brief': s['brief'], 'verschickt': s['verschickt'], 'zu_wenig': True}
            aus.append(s)
        return aus

    def kunden(self, v, k, d):
        """Verwalter: Übersicht aller Kunden, Support-Anfragen, Kunden anlegen, in deren Konto arbeiten, freischalten, einladen."""
        aktion, s, jetzt = d.get('aktion'), h(self.sitzung(), GEHEIM), int(time.time())
        if self.verwalter:
            if aktion != 'zurueck': return self.antwort(403, {'fehler': 'vertretung'})
            v.execute('UPDATE sitzungen SET als=0 WHERE hash=?', (s,)); return self.antwort(200, {'ok': True})
        if not k['admin']: return self.antwort(403, {'fehler': 'verwalter'})
        kunde = None
        if aktion in ('als', 'stufe', 'einladen', 'loeschen', 'aufnehmen', 'antrag_weg'):
            kunde = v.execute('SELECT * FROM konten WHERE id=? AND admin=0', (d.get('kunde') if isinstance(d.get('kunde'), int) else 0,)).fetchone()
            if not kunde: return self.antwort(404, {'fehler': 'keins'})
            eigen, frei = kunde['betreuer'] == k['id'], kunde['freigabe_bis'] > jetzt
            # Ins Konto nur, wenn selbst angelegt oder vom Kunden freigeschaltet. Einladen und Löschen nur bei selbst angelegten.
            if (aktion == 'als' and not (eigen or frei)) or (aktion in ('einladen', 'loeschen') and not eigen): return self.antwort(403, {'fehler': 'zugriff'})
        if aktion == 'neu':
            vor = str(d.get('vorname', '')).strip()[:80]; nach = str(d.get('nachname', '')).strip()[:80]; anrede = d.get('anrede') if d.get('anrede') in ('du', 'sie') else 'sie'
            if not vor or (anrede == 'sie' and not nach): return self.antwort(400, {'fehler': 'angaben'})
            v.execute('INSERT INTO konten(email, vorname, nachname, anrede, briefpaket, verwaltung, mitglied, betreuer, angelegt) VALUES(?,?,?,?,?,?,?,?,?)',
                      ('kunde-%s%s' % (secrets.token_hex(8), OHNE_MAIL), vor, nach, anrede, int(bool(d.get('briefpaket')) or bool(d.get('verwaltung'))),
                       int(bool(d.get('verwaltung'))), int(bool(d.get('mitglied'))), k['id'], jetzt))
        elif aktion == 'als':
            v.execute('UPDATE sitzungen SET als=? WHERE hash=?', (kunde['id'], s)); return self.antwort(200, {'ok': True})
        elif aktion == 'stufe':
            v.execute('UPDATE konten SET briefpaket=?, verwaltung=?, mitglied=? WHERE id=?',
                      (int(bool(d.get('briefpaket')) or bool(d.get('verwaltung'))), int(bool(d.get('verwaltung'))), int(bool(d.get('mitglied'))), kunde['id'])); nummern_vergeben(v)
        elif aktion == 'aufnehmen':
            # Zahlung ist eingegangen: Mitgliedschaft freischalten, Nummer vergeben, Willkommens-Mail
            if not kunde['antrag'] or kunde['mitglied']: return self.antwort(409, {'fehler': 'keins'})
            v.execute('UPDATE konten SET mitglied=1 WHERE id=?', (kunde['id'],)); nummern_vergeben(v)
            ve, neu = verein(), v.execute('SELECT * FROM konten WHERE id=?', (kunde['id'],)).fetchone()
            try:
                if ve: betreff, text = mail_beitritt(neu, ve, 0, 'aufnahme'); sende(neu['email'], betreff, text)
            except Exception as e:
                log('aufnahme-mail', type(e).__name__)
        elif aktion == 'antrag_weg':
            v.execute('UPDATE konten SET antrag=0, antrag_betrag=0 WHERE id=?', (kunde['id'],))
        elif aktion == 'loeschen':
            v.execute('DELETE FROM konten WHERE id=?', (kunde['id'],))
        elif aktion == 'einladen':
            email = str(d.get('email', '')).strip().lower()
            if not MAIL_RE.match(email) or len(email) > 200 or email.endswith(OHNE_MAIL): return self.antwort(400, {'fehler': 'email'})
            if v.execute('SELECT 1 FROM konten WHERE email=? AND id<>?', (email, kunde['id'])).fetchone(): return self.antwort(409, {'fehler': 'vergeben'})
            if not mail_bereit(): return self.antwort(503, {'fehler': 'mail'})
            token = secrets.token_urlsafe(32)
            v.execute('UPDATE konten SET email=?, eingeladen=? WHERE id=?', (email, jetzt, kunde['id']))
            v.execute('DELETE FROM zugaenge WHERE konto_id=?', (kunde['id'],))
            v.execute('INSERT INTO zugaenge(konto_id, token_hash, code_hash, ablauf) VALUES(?,?,?,?)', (kunde['id'], h(token, GEHEIM), h(secrets.token_hex(16), GEHEIM), jetzt + EINLADUNG_TAGE * 86400))
            betreff, text = mail_einladung(kunde, '%s/#zugang=%s' % (SEITE, token), ('%s %s' % (k['vorname'], k['nachname'])).strip())
            try:
                sende(email, betreff, text)
            except Exception as e:
                log('einladung', type(e).__name__); return self.antwort(502, {'fehler': 'versand'})
        elif aktion in ('ticket_antwort', 'ticket_status'):
            t = v.execute('SELECT * FROM ticket WHERE id=?', (d.get('ticket') if isinstance(d.get('ticket'), int) else 0,)).fetchone()
            if not t: return self.antwort(404, {'fehler': 'keins'})
            if aktion == 'ticket_antwort':
                text = str(d.get('text', '')).strip()[:4000]
                dateien = self.anhaenge(d)
                if dateien is None: return self.antwort(400, {'fehler': 'datei'})
                if not (text or dateien): return self.antwort(400, {'fehler': 'angaben'})
                self.anhaenge_ablegen(v, t['id'], v.execute('INSERT INTO ticket_text(ticket_id, von, text, zeit) VALUES(?,?,?,?)', (t['id'], 'support', text, jetzt)).lastrowid, dateien, jetzt)
                v.execute('UPDATE ticket SET geaendert=? WHERE id=?', (jetzt, t['id']))
                self.support_melden(v, v.execute('SELECT * FROM konten WHERE id=?', (t['konto_id'],)).fetchone())
            else:
                v.execute('UPDATE ticket SET offen=?, geaendert=? WHERE id=?', (int(bool(d.get('offen'))), jetzt, t['id']))
                # Ist keine Anfrage mit Freigabe mehr offen, endet die Freigabe des Kontos.
                if not v.execute('SELECT 1 FROM ticket WHERE konto_id=? AND offen=1 AND freigabe=1', (t['konto_id'],)).fetchone():
                    v.execute('UPDATE konten SET freigabe_bis=0 WHERE id=?', (t['konto_id'],))
        elif aktion == 'interessent_weg':
            v.execute('DELETE FROM ergebnis WHERE email=?', (str(d.get('email', '')).lower(),))
        elif aktion != 'liste':
            return self.antwort(400, {'fehler': 'angaben'})
        nummern_vergeben(v); ergebnisse_aufraeumen(v)
        # Interessenten: wer einen Check ohne Konto gemacht hat. Das Ergebnis selbst sieht der Verwalter nicht.
        interessenten = [dict(z) for z in v.execute('SELECT art, email, vorname, nachname, anrede, tipps, angelegt, geoeffnet FROM ergebnis ORDER BY angelegt DESC LIMIT 5000')]
        liste = [{'id': z['id'], 'vorname': z['vorname'], 'nachname': z['nachname'], 'anrede': z['anrede'], 'email': '' if z['email'].endswith(OHNE_MAIL) else z['email'],
                  'mitglied': bool(z['mitglied']), 'mitglied_nr': mg(z['mitglied_nr']) if z['mitglied'] else '', 'briefpaket': bool(z['briefpaket']), 'verwaltung': bool(z['verwaltung']), 'eingeladen': z['eingeladen'], 'angelegt': z['angelegt'],
                  'antrag': 0 if z['mitglied'] else z['antrag'], 'antrag_betrag': z['antrag_betrag'], 'zweck': zweck(z) if z['antrag'] and not z['mitglied'] else '', 'mitglied_seit': z['mitglied_seit'] if z['mitglied'] else 0, 'eigen': z['betreuer'] == k['id'], 'freigabe_bis': z['freigabe_bis'] if z['freigabe_bis'] > jetzt else 0,
                  'faelle': v.execute('SELECT COUNT(*) FROM fall WHERE konto_id=?', (z['id'],)).fetchone()[0],
                  'tickets': v.execute('SELECT COUNT(*) FROM ticket WHERE konto_id=? AND offen=1', (z['id'],)).fetchone()[0]}
                 for z in v.execute('SELECT * FROM konten WHERE admin=0 ORDER BY nachname, vorname, id').fetchall()]
        self.antwort(200, {'kunden': liste, 'tickets': self.tickets(v, '1=1', ()), 'wirkung': self.wirkung(v), 'interessenten': interessenten})

    def schulden(self, v, k, d):
        """Schuldenübersicht speichern: Schulden ohne Fall, Auswahl je Fall, Angebot und Antworten der Gläubiger. Nur bekannte Felder in gültiger Form."""
        if not k['verwaltung']: return self.antwort(403, {'fehler': 'verwaltung'})
        roh = d.get('schulden')
        if not isinstance(roh, dict): return self.antwort(400, {'fehler': 'angaben'})
        dic = lambda w: w if isinstance(w, dict) else {}
        tag = lambda w: w if isinstance(w, str) and ISO_RE.match(w) else ''
        geld = lambda w: self.cent(w) or 0
        rh = lambda w, sonst: w if w in ('monat', '4w') else sonst
        aus = {'eigene': [], 'faelle': {}, 'angebot': {}, 'antworten': {}}
        for s in (roh.get('eigene') if isinstance(roh.get('eigene'), list) else [])[:60]:
            if not isinstance(s, dict) or not isinstance(s.get('id'), int) or isinstance(s.get('id'), bool) or not str(s.get('name') or '').strip(): continue
            t = lambda n, g: str(s.get(n) or '').strip()[:g]
            e = {'id': s['id'], 'name': t('name', 160), 'az': t('az', 80), 'anschrift': t('anschrift', 160), 'offen': geld(s.get('offen')), 'rate': geld(s.get('rate')), 'rhythmus': rh(s.get('rhythmus'), 'monat'), 'strittig': s.get('strittig') is True}
            if isinstance(s.get('rein'), bool): e['rein'] = s['rein']
            aus['eigene'].append(e)
        for n, s in list(dic(roh.get('faelle')).items())[:MAX_FAELLE * 2]:
            if not re.match(r'^\d{1,12}$', str(n)) or not isinstance(s, dict): continue
            e = {}
            if isinstance(s.get('rein'), bool): e['rein'] = s['rein']
            if s.get('rhythmus') in ('monat', '4w'): e['rhythmus'] = s['rhythmus']
            if e: aus['faelle'][n] = e
        a = dic(roh.get('angebot')); monate = a.get('monate')
        # Haushaltsrechner: Einnahmen und Ausgaben, nur wenn der Nutzer sie einträgt
        hh = dic(roh.get('haushalt')); aus['haushalt'] = {'ein': [], 'aus': []}
        for n in ('ein', 'aus'):
            for s in (hh.get(n) if isinstance(hh.get(n), list) else [])[:30]:
                if isinstance(s, dict) and str(s.get('name') or '').strip() and geld(s.get('betrag')):
                    aus['haushalt'][n].append({'name': str(s['name']).strip()[:60], 'betrag': geld(s['betrag']), 'r': s.get('r') if s.get('r') in ('monat', '4w', 'quartal', 'halbjahr', 'jahr') else 'monat'})
        aus['angebot'] = {'art': 'raten' if a.get('art') == 'raten' else 'einmal', 'summe': geld(a.get('summe')), 'rate': geld(a.get('rate')), 'monate': monate if isinstance(monate, int) and not isinstance(monate, bool) and 0 <= monate <= 120 else 0,
                          'beginn': tag(a.get('beginn')), 'zahlen': a.get('zahlen') is not False, 'alle': a.get('alle') is True}
        for n, s in list(dic(roh.get('antworten')).items())[:MAX_FAELLE * 2]:
            if re.match(r'^[ef]\d{1,12}$', str(n)) and isinstance(s, dict) and s.get('stand') in ('verschickt', 'zugestimmt', 'gegen', 'abgelehnt'):
                aus['antworten'][n] = {'stand': s['stand'], 'datum': tag(s.get('datum')), 'betrag': geld(s.get('betrag')), 'zu': geld(s.get('zu'))}
        v.execute('UPDATE konten SET schulden_json=? WHERE id=?', (json.dumps(aus, ensure_ascii=False), k['id']))
        self.antwort(200, {'schulden': aus})

    def vormerken(self, v, k, d):
        v.execute('UPDATE konten SET vormerkung=? WHERE id=?', (int(time.time()) if d.get('ja') else 0, k['id']))
        self.fertig(v, k)

    def faelle(self, v, k):
        briefe, dateien, ereignisse = {}, {}, {}
        for z in v.execute('SELECT id, fall_id, titel, kurz, empfaenger, text, verschickt, art, frist, frist_vor, antwort_am, ergebnis, wieder FROM akte WHERE konto_id=? ORDER BY verschickt, id', (k['id'],)):
            briefe.setdefault(z['fall_id'], []).append(dict(z))
        for z in v.execute('SELECT id, fall_id, akte_id, ereignis_id, name, typ, length(daten) AS groesse FROM akte_datei WHERE konto_id=? ORDER BY id', (k['id'],)):
            dateien.setdefault(z['fall_id'], []).append({'id': z['id'], 'name': z['name'], 'typ': z['typ'], 'groesse': z['groesse'], 'brief': z['akte_id'], 'eintrag': z['ereignis_id']})
        for z in v.execute('SELECT id, fall_id, art, datum, titel, von, an, betrag, az, frist, konto, zweck, erledigt, rechnung, haupt, bezug, bezug_datum, beleg, zu_brief, zahlart, angaben, verrechnet FROM ereignis WHERE konto_id=? ORDER BY datum, id', (k['id'],)):
            ereignisse.setdefault(z['fall_id'], []).append(dict(z, erledigt=bool(z['erledigt']), angaben=json.loads(z['angaben']) if z['angaben'] else None))
        aus = []
        for z in map(dict, v.execute('SELECT id, nr, titel, bereich, gegenueber, notiz, abgeschlossen, beteiligte, forderung, stufe, entwurf, schufa_stand, angelegt, pruefung, rate_json FROM fall WHERE konto_id=? ORDER BY nr, id', (k['id'],))):
            try:
                bet = json.loads(z['beteiligte'])
            except Exception:
                bet = []
            try:
                ent = json.loads(z['entwurf']) if z['entwurf'] else {}
            except Exception:
                ent = {}
            try:
                pr = json.loads(z['pruefung']) if z.get('pruefung') else None
            except Exception:
                pr = None
            z.pop('pruefung', None)
            try:
                rate = json.loads(z['rate_json']) if z.get('rate_json') else None
            except Exception:
                rate = None
            z.pop('rate_json', None); z['rate'] = rate if isinstance(rate, dict) else None
            aus.append(dict(z, abgeschlossen=bool(z['abgeschlossen']), beteiligte=bet, entwurf=ent if isinstance(ent, dict) else {}, check=pr if isinstance(pr, dict) else None, briefe=briefe.get(z['id'], []),
                            eintraege=ereignisse.get(z['id'], []), dateien=dateien.get(z['id'], [])))
        return aus

    @staticmethod
    def beteiligte(roh):
        aus = []
        for b in (roh if isinstance(roh, list) else [])[:12]:
            if not isinstance(b, dict): continue
            name, az = str(b.get('name', '')).strip()[:120], str(b.get('az', '')).strip()[:80]
            if not name and not az: continue
            aus.append({'rolle': b.get('rolle') if b.get('rolle') in ROLLEN else 'Sonstige', 'name': name, 'az': az})
        return aus

    @staticmethod
    def rate(roh):
        """Ratenplan eines Falls: Betrag je Monat in Cent und der Tag der ersten Rate. Leer, wenn er entfällt oder nicht stimmt."""
        if not isinstance(roh, dict): return ''
        if roh.get('aus') is True: return json.dumps({'aus': True})   # beendet: auch aus Ratenzahlungen entsteht kein Termin mehr
        betrag, ab = Dienst.cent(roh.get('betrag')), roh.get('ab')
        if not betrag or not isinstance(ab, str) or not ISO_RE.match(ab): return ''
        return json.dumps({'betrag': betrag, 'ab': ab})

    @staticmethod
    def pruef_angaben(f):
        """Die Angaben aus einem Inkasso-Schreiben: nur bekannte Felder in gültiger Form."""
        aus = {}
        tag = lambda w: w if isinstance(w, str) and ISO_RE.match(w) else ''
        for n in ('inkasso', 'anschrift', 'glaeubiger', 'az'):
            if isinstance(f.get(n), str) and f[n].strip(): aus[n] = f[n].strip()[:200]
        for n in ('datum', 'frist'):
            if tag(f.get(n)): aus[n] = f[n]
        for n in ('gesamt', 'haupt', 'gebuehr', 'auslagen', 'ust', 'mahn', 'konto', 'auskunft', 'einigung', 'anwalt', 'zinsen'):
            if Dienst.cent(f.get(n)) is not None: aus[n] = f[n]
        for n, von, bis in (('jahr', 1900, 2100), ('mahnAnz', 1, 20)):
            if isinstance(f.get(n), int) and not isinstance(f.get(n), bool) and von <= f[n] <= bis: aus[n] = f[n]
        if f.get('erst') is True: aus['erst'] = True
        return aus

    @staticmethod
    def posten_text(f):
        aus = Dienst.pruef_angaben(f) if isinstance(f, dict) else {}
        return json.dumps(aus, ensure_ascii=False) if aus else ''

    @staticmethod
    def pruefung(roh):
        """Angaben eines INKASSO-Checks auf das Erlaubte kürzen: kurze Texte, Beträge in Cent, Daten, Antworten. Leer, wenn nichts Brauchbares kommt."""
        if not isinstance(roh, dict) or not isinstance(roh.get('f'), dict) or not isinstance(roh.get('a'), dict): return ''
        a, aus = roh['a'], {'f': Dienst.pruef_angaben(roh['f']), 'a': {}}
        tag = lambda w: w if isinstance(w, str) and ISO_RE.match(w) else ''
        for n, erlaubt in (('kennen', ('ja', 'hoehe', 'nein', 'bezahlt')), ('titel', ('nein', 'mb', 'vb')), ('mahnung', ('ja', 'nein', 'unklar')), ('erstes', ('ja', 'nein'))):
            if a.get(n) not in erlaubt: return ''
            aus['a'][n] = a[n]
        if roh.get('nur') is True: aus['nur'] = True   # nur der Kostenprüfer, ohne die vier Fragen
        aus['am'] = tag(roh.get('am')) or time.strftime('%Y-%m-%d')
        return json.dumps(aus, ensure_ascii=False)

    @staticmethod
    def cent(w):
        return w if isinstance(w, int) and not isinstance(w, bool) and 0 <= w <= 10 ** 11 else None

    @staticmethod
    def plus_monat(iso):
        j, m, t = map(int, iso.split('-')); m += 1
        if m > 12: j, m = j + 1, 1
        import calendar
        return '%04d-%02d-%02d' % (j, m, min(t, calendar.monthrange(j, m)[1]))

    @staticmethod
    def sendung(text):
        """Sendungsnummer eines Einschreibens (z. B. RJ 7041 8197 9DE) ohne Leerzeichen, sonst ''."""
        m = re.search(r'R[A-Z]\d{9}DE', re.sub(r'[\s.\-]', '', str(text or '').upper()))
        return m.group(0) if m else ''

    @staticmethod
    def tage_plus(iso, n):
        import datetime
        return (datetime.date.fromisoformat(iso) + datetime.timedelta(days=n)).isoformat()

    def antwort_loesen(self, v, k, e):
        """Das Schreiben mit der Antwort wird entfernt: Dann ist die Antwort zum Brief wieder offen, wenn kein anderes Schreiben dazu da ist."""
        if e['art'] not in ('eingang', 'gericht') or e['zu_brief'] <= 0: return
        if not v.execute("SELECT 1 FROM ereignis WHERE zu_brief=? AND id<>? AND art IN ('eingang','gericht')", (e['zu_brief'], e['id'])).fetchone():
            v.execute("UPDATE akte SET antwort_am='', ergebnis='', wieder='', erinnert=0 WHERE id=? AND konto_id=?", (e['zu_brief'], k['id']))

    def nachweis_loesen(self, v, e):
        # Zuordnung aufheben. Hängt danach kein Nachweis mehr am Brief, gilt wieder die Frist aus dem Brief.
        if not e['zu_brief'] or e['art'] != 'nachweis': return
        v.execute('UPDATE ereignis SET zu_brief=0 WHERE id=?', (e['id'],))
        if e['zu_brief'] > 0 and not v.execute("SELECT 1 FROM ereignis WHERE zu_brief=? AND id<>? AND art='nachweis'", (e['zu_brief'], e['id'])).fetchone():
            v.execute("UPDATE akte SET frist=frist_vor, frist_vor='', erinnert=0 WHERE id=? AND frist_vor<>''", (e['zu_brief'],))

    def nachweis_zuordnen(self, v, e, brief):
        # Der Einlieferungsbeleg gehört zum Brief. Die Antwortfrist läuft ab dem Tag der Einlieferung: Sie verschiebt sich um die Tage zwischen Brief und Einlieferung.
        import datetime
        self.nachweis_loesen(v, e)
        v.execute('UPDATE ereignis SET zu_brief=? WHERE id=?', (brief['id'], e['id']))
        try: tage = (datetime.date.fromisoformat(e['datum']) - datetime.date.fromisoformat(brief['verschickt'])).days
        except Exception: tage = 0
        if tage > 0 and not brief['frist_vor'] and brief['frist']:
            v.execute('UPDATE akte SET frist_vor=frist, frist=?, erinnert=0 WHERE id=?', (self.tage_plus(brief['frist'], tage), brief['id']))

    def akte(self, v, k, d):
        if not k['verwaltung']: return self.antwort(403, {'fehler': 'verwaltung'})
        aktion = d.get('aktion'); tag = lambda w: w if isinstance(w, str) and ISO_RE.match(w) else ''
        ganz = lambda w: w if isinstance(w, int) and not isinstance(w, bool) else 0
        fall = v.execute('SELECT * FROM fall WHERE id=? AND konto_id=?', (ganz(d.get('fall')), k['id'])).fetchone()
        neu_id = 0
        if aktion == 'fall_neu':
            if v.execute('SELECT COUNT(*) FROM fall WHERE konto_id=?', (k['id'],)).fetchone()[0] >= MAX_FAELLE: return self.antwort(400, {'fehler': 'voll'})
            titel = str(d.get('titel', '')).strip()[:200]
            if not titel: return self.antwort(400, {'fehler': 'angaben'})
            neu_id = v.execute('INSERT INTO fall(konto_id, titel, bereich, gegenueber, beteiligte, forderung, angelegt) VALUES(?,?,?,?,?,?,?)',
                               (k['id'], titel, d.get('bereich') if d.get('bereich') in ('schufa', 'inkasso') else 'inkasso', str(d.get('gegenueber', '')).strip()[:200],
                                json.dumps(self.beteiligte(d.get('beteiligte')), ensure_ascii=False), self.cent(d.get('forderung')), int(time.time()))).lastrowid
            if 'check' in d: v.execute('UPDATE fall SET pruefung=? WHERE id=?', (self.pruefung(d['check']), neu_id))
            if d.get('aus_check') is True and k['check_json']:
                v.execute('UPDATE fall SET schufa_stand=? WHERE id=?', (k['check_stand'] or int(time.time()), neu_id))
        elif aktion == 'entwurf':
            # Entwurf eines Briefs merken: nur kurze Feldwerte (Betrag, Frist, Ton, Häkchen), kein Brieftext
            if not fall: return self.antwort(404, {'fehler': 'keins'})
            kurz = str(d.get('kurz', '')).strip()[:120]; werte = d.get('werte')
            if not kurz: return self.antwort(400, {'fehler': 'angaben'})
            try:
                alle = json.loads(fall['entwurf']) if fall['entwurf'] else {}
            except Exception:
                alle = {}
            if not isinstance(alle, dict): alle = {}
            if isinstance(werte, dict):
                sauber = {}
                for n, w in list(werte.items())[:30]:
                    if isinstance(w, bool): sauber[str(n)[:30]] = w
                    elif isinstance(w, (str, int, float)): sauber[str(n)[:30]] = str(w)[:600]
                alle.pop(kurz, None)
                if len(alle) >= 12: alle.pop(next(iter(alle)))
                alle[kurz] = dict(sauber, _zeit=int(time.time()))
            else:
                alle.pop(kurz, None)
            v.execute('UPDATE fall SET entwurf=? WHERE id=?', (json.dumps(alle, ensure_ascii=False), fall['id']))
        elif aktion == 'zuordnen':
            # Nachweis (Einlieferungsbeleg) an einen eigenen Brief hängen, lösen (brief: 0) oder als eigenen Schritt bestätigen (brief: -1)
            e = v.execute("SELECT * FROM ereignis WHERE id=? AND konto_id=? AND art='nachweis'", (ganz(d.get('eintrag')), k['id'])).fetchone()
            if not e: return self.antwort(404, {'fehler': 'keins'})
            ziel = d.get('brief') if isinstance(d.get('brief'), int) and not isinstance(d.get('brief'), bool) else 0
            if ziel > 0:
                b = v.execute('SELECT * FROM akte WHERE id=? AND konto_id=? AND fall_id=?', (ziel, k['id'], e['fall_id'])).fetchone()
                if not b: return self.antwort(404, {'fehler': 'keins'})
                self.nachweis_zuordnen(v, e, b)
            else:
                self.nachweis_loesen(v, e)
                if ziel == -1: v.execute('UPDATE ereignis SET zu_brief=-1 WHERE id=?', (e['id'],))
        elif aktion in ('eintrag_aendern', 'eintrag_loeschen'):
            e = v.execute('SELECT * FROM ereignis WHERE id=? AND konto_id=?', (ganz(d.get('eintrag')), k['id'])).fetchone()
            if not e: return self.antwort(404, {'fehler': 'keins'})
            if aktion == 'eintrag_loeschen':
                self.nachweis_loesen(v, e); self.antwort_loesen(v, k, e)
                v.execute('DELETE FROM ereignis WHERE id=?', (e['id'],))
                # Die Datei geht mit, wenn kein anderer Eintrag mehr auf sie zeigt.
                v.execute('DELETE FROM akte_datei WHERE konto_id=? AND (id=? OR ereignis_id=?) AND NOT EXISTS (SELECT 1 FROM ereignis WHERE beleg=akte_datei.id)', (k['id'], e['beleg'], e['id']))
            else:
                if 'erledigt' in d: v.execute('UPDATE ereignis SET erledigt=? WHERE id=?', (int(bool(d['erledigt'])), e['id']))
                if 'verrechnet' in d and e['art'] == 'zahlung': v.execute('UPDATE ereignis SET verrechnet=? WHERE id=?', (d['verrechnet'] if d['verrechnet'] in ('ja', 'nein') else '', e['id']))
                if 'zahlart' in d and e['art'] == 'zahlung':   # nur die Art der Zahlung umstellen: Zahlung, Ratenzahlung, Teilzahlung
                    v.execute('UPDATE ereignis SET zahlart=? WHERE id=?', (d['zahlart'] if d['zahlart'] in ('rate', 'teil') else '', e['id']))
                    v.execute("UPDATE fall SET rate_erinnert='' WHERE id=?", (e['fall_id'],))
                f = d.get('felder')
                if isinstance(f, dict):
                    tag = lambda w: w if isinstance(w, str) and ISO_RE.match(w) else ''
                    art, datum = f.get('art'), tag(f.get('datum'))
                    if art not in EREIGNIS_ARTEN or not datum or (art in ('zahlung', 'erstattung') and not self.cent(f.get('betrag'))): return self.antwort(400, {'fehler': 'angaben'})
                    t = lambda n, grenze: str(f.get(n, '')).strip()[:grenze]
                    v.execute('UPDATE ereignis SET art=?, datum=?, titel=?, von=?, an=?, betrag=?, az=?, frist=?, konto=?, zweck=?, rechnung=?, haupt=?, bezug=?, bezug_datum=?, zahlart=? WHERE id=?',
                              (art, datum, t('titel', 200), t('von', 160), t('an', 160), self.cent(f.get('betrag')), t('az', 200), tag(f.get('frist')), t('konto', 80), t('zweck', 300),
                               t('rechnung', 80), self.cent(f.get('haupt')), t('bezug', 80), tag(f.get('bezug_datum')), f.get('zahlart') if art == 'zahlung' and f.get('zahlart') in ('rate', 'teil') else '', e['id']))
                    if 'angaben' in f: v.execute('UPDATE ereignis SET angaben=? WHERE id=?', (self.posten_text(f['angaben']) if art in ('eingang', 'gericht') else '', e['id']))
                    v.execute("UPDATE fall SET rate_erinnert='' WHERE id=?", (e['fall_id'],))
                ziel = None
                if d.get('neuer_fall'):
                    if v.execute('SELECT COUNT(*) FROM fall WHERE konto_id=?', (k['id'],)).fetchone()[0] >= MAX_FAELLE: return self.antwort(400, {'fehler': 'voll'})
                    alt = v.execute('SELECT bereich FROM fall WHERE id=?', (e['fall_id'],)).fetchone()
                    ziel = v.execute('INSERT INTO fall(konto_id, titel, bereich, gegenueber, beteiligte, angelegt) VALUES(?,?,?,?,?,?)',
                                     (k['id'], str(d.get('titel', '')).strip()[:200] or 'Neuer Fall', alt['bereich'] if alt else 'inkasso', str(d.get('gegenueber', '')).strip()[:200],
                                      json.dumps(self.beteiligte(d.get('beteiligte')), ensure_ascii=False), int(time.time()))).lastrowid
                elif d.get('ziel'):
                    z = v.execute('SELECT id FROM fall WHERE id=? AND konto_id=?', (ganz(d.get('ziel')), k['id'])).fetchone()
                    if not z: return self.antwort(404, {'fehler': 'keins'})
                    ziel = z['id']
                if ziel:
                    self.nachweis_loesen(v, e)
                    # Die Datei wandert mit, wenn im alten Fall kein anderer Schritt mehr auf sie zeigt.
                    if e['beleg'] and not v.execute('SELECT 1 FROM ereignis WHERE beleg=? AND id<>? AND fall_id=?', (e['beleg'], e['id'], e['fall_id'])).fetchone():
                        v.execute('UPDATE akte_datei SET fall_id=? WHERE id=? AND konto_id=?', (ziel, e['beleg'], k['id']))
                    v.execute('UPDATE ereignis SET fall_id=? WHERE id=?', (ziel, e['id']))
                    v.execute('UPDATE akte_datei SET fall_id=? WHERE ereignis_id=? AND konto_id=?', (ziel, e['id'], k['id']))
                    neu_id = ziel
        elif aktion == 'neu':
            if v.execute('SELECT COUNT(*) FROM akte WHERE konto_id=?', (k['id'],)).fetchone()[0] >= MAX_VORGAENGE: return self.antwort(400, {'fehler': 'voll'})
            titel = str(d.get('titel', '')).strip()[:200]; verschickt = tag(d.get('verschickt'))
            if not titel or not verschickt: return self.antwort(400, {'fehler': 'angaben'})
            empf = str(d.get('empfaenger', ''))[:200]
            if d.get('fall') and not fall: return self.antwort(404, {'fehler': 'keins'})
            if fall: fid = fall['id']; v.execute('UPDATE fall SET abgeschlossen=0 WHERE id=?', (fid,))
            else:
                bereich = d.get('bereich') if d.get('bereich') in ('schufa', 'inkasso') else 'schufa'
                fid = v.execute('INSERT INTO fall(konto_id, titel, bereich, gegenueber, angelegt) VALUES(?,?,?,?,?)',
                                (k['id'], str(d.get('fall_titel', '')).strip()[:200] or titel, bereich, empf, int(time.time()))).lastrowid
            neu_id = fid
            v.execute('INSERT INTO akte(konto_id, fall_id, titel, kurz, empfaenger, text, verschickt, art, frist, angelegt) VALUES(?,?,?,?,?,?,?,?,?,?)',
                      (k['id'], fid, titel, str(d.get('kurz', ''))[:60], empf, str(d.get('text', ''))[:20000], verschickt,
                       str(d.get('art', ''))[:40], (tag(d.get('frist')) if tag(d.get('frist')) > verschickt else '') or self.plus_monat(verschickt), int(time.time())))
        elif aktion == 'antwort':
            # Antwort zu genau einem eigenen Brief: jeder Empfänger hat seine eigene Frist. Das eingegangene Schreiben wird mit dem Brief verbunden.
            z = v.execute('SELECT * FROM akte WHERE id=? AND konto_id=?', (ganz(d.get('brief')), k['id'])).fetchone()
            if not z: return self.antwort(404, {'fehler': 'keins'})
            am, erg, wieder = tag(d.get('am')), d.get('ergebnis'), tag(d.get('wieder'))
            if d.get('entfernen') is True: am, erg, wieder = '', '', ''
            elif not am or not erg or erg not in ERGEBNISSE or am < z['verschickt']: return self.antwort(400, {'fehler': 'angaben'})
            e = None
            if ganz(d.get('eintrag')) and am:
                e = v.execute("SELECT * FROM ereignis WHERE id=? AND konto_id=? AND fall_id=? AND art IN ('eingang','gericht')", (d['eintrag'], k['id'], z['fall_id'])).fetchone()
                if not e: return self.antwort(404, {'fehler': 'keins'})
            v.execute('UPDATE akte SET antwort_am=?, ergebnis=?, wieder=?, erinnert=0 WHERE id=?', (am, erg, wieder if erg == 'bestaetigt' else '', z['id']))
            if d.get('entfernen') is True: v.execute("UPDATE ereignis SET zu_brief=0 WHERE zu_brief=? AND konto_id=? AND art IN ('eingang','gericht')", (z['id'], k['id']))
            if e: v.execute('UPDATE ereignis SET zu_brief=? WHERE id=?', (z['id'], e['id']))
        elif aktion == 'keine_antwort':
            # Der Vorschlag „Ist das die Antwort auf …?“ wurde verneint
            v.execute("UPDATE ereignis SET zu_brief=-1 WHERE id=? AND konto_id=? AND art IN ('eingang','gericht') AND zu_brief=0", (ganz(d.get('eintrag')), k['id']))
        elif aktion in ('brief_aendern', 'brief_loeschen'):
            # Einen eigenen, schon abgelegten Brief berichtigen: Versanddatum, Frist, Bezeichnung, Empfänger, Text
            z = v.execute('SELECT * FROM akte WHERE id=? AND konto_id=?', (ganz(d.get('brief')), k['id'])).fetchone()
            if not z: return self.antwort(404, {'fehler': 'keins'})
            if aktion == 'brief_loeschen':
                v.execute('UPDATE ereignis SET zu_brief=0 WHERE zu_brief=? AND konto_id=?', (z['id'], k['id']))
                v.execute('DELETE FROM akte WHERE id=?', (z['id'],))
            else:
                verschickt = tag(d.get('verschickt')) or z['verschickt']; frist = tag(d.get('frist')) or z['frist']
                if frist < verschickt: return self.antwort(400, {'fehler': 'angaben'})
                kurz = str(d.get('kurz', z['kurz'])).strip()[:60] or z['kurz']; empf = str(d.get('empfaenger', z['empfaenger'])).strip()[:200] or z['empfaenger']
                text = str(d['text'])[:20000] if isinstance(d.get('text'), str) and d['text'].strip() else z['text']
                v.execute('UPDATE akte SET verschickt=?, frist=?, frist_vor=?, kurz=?, empfaenger=?, text=?, erinnert=? WHERE id=?',
                          (verschickt, frist, z['frist_vor'] if frist == z['frist'] else '', kurz, empf, text, z['erinnert'] if frist == z['frist'] else 0, z['id']))
        elif aktion in ('aendern', 'loeschen'):
            if not fall: return self.antwort(404, {'fehler': 'keins'})
            if aktion == 'loeschen':
                v.execute('DELETE FROM akte_datei WHERE fall_id=? AND konto_id=?', (fall['id'], k['id']))
                v.execute('DELETE FROM ereignis WHERE fall_id=? AND konto_id=?', (fall['id'], k['id']))
                v.execute('DELETE FROM akte WHERE fall_id=?', (fall['id'],))
                v.execute('DELETE FROM fall WHERE id=?', (fall['id'],))
            else:
                if 'notiz' in d: v.execute('UPDATE fall SET notiz=? WHERE id=?', (str(d['notiz'])[:2000], fall['id']))
                if 'abgeschlossen' in d: v.execute('UPDATE fall SET abgeschlossen=? WHERE id=?', (int(bool(d['abgeschlossen'])), fall['id']))
                if str(d.get('titel', '')).strip(): v.execute('UPDATE fall SET titel=? WHERE id=?', (str(d['titel']).strip()[:200], fall['id']))
                if 'gegenueber' in d: v.execute('UPDATE fall SET gegenueber=? WHERE id=?', (str(d['gegenueber']).strip()[:200], fall['id']))
                if 'beteiligte' in d: v.execute('UPDATE fall SET beteiligte=? WHERE id=?', (json.dumps(self.beteiligte(d['beteiligte']), ensure_ascii=False), fall['id']))
                if 'forderung' in d: v.execute('UPDATE fall SET forderung=? WHERE id=?', (self.cent(d['forderung']), fall['id']))
                if 'check' in d:
                    neu_check = self.pruefung(d['check']); v.execute('UPDATE fall SET pruefung=? WHERE id=?', (neu_check, fall['id']))
                    # Der Schritt, zu dem der Check gehört, bekommt dieselben Angaben. Aus ihm nehmen Briefe, Fristen und Zahlungsübersicht Datum und Betrag.
                    s = v.execute("SELECT * FROM ereignis WHERE id=? AND konto_id=? AND fall_id=? AND art='eingang'", (ganz(d.get('schritt')), k['id'], fall['id'])).fetchone()
                    if s and neu_check: schritt_angleichen(v, s, json.loads(neu_check)['f'])
                if 'rate' in d: v.execute("UPDATE fall SET rate_json=?, rate_erinnert='' WHERE id=?", (self.rate(d['rate']), fall['id']))
                if 'stufe' in d: v.execute('UPDATE fall SET stufe=? WHERE id=?', (d['stufe'] if d['stufe'] in ('gericht', 'beendet') else '', fall['id']))
                # Antwort, Frist und Versanddatum gehören zum jüngsten Brief des Falls.
                z = v.execute('SELECT * FROM akte WHERE fall_id=? ORDER BY verschickt DESC, id DESC LIMIT 1', (fall['id'],)).fetchone()
                if z and any(f in d for f in ('verschickt', 'frist', 'antwort_am', 'ergebnis')):
                    neu = dict(z)
                    if tag(d.get('verschickt')):
                        neu['verschickt'] = d['verschickt']
                        if not tag(d.get('frist')): neu['frist'] = self.plus_monat(d['verschickt'])
                    if tag(d.get('frist')): neu['frist'] = d['frist']
                    if 'antwort_am' in d: neu['antwort_am'] = tag(d['antwort_am'])
                    if 'ergebnis' in d and d['ergebnis'] in ERGEBNISSE: neu['ergebnis'] = d['ergebnis']
                    v.execute('UPDATE akte SET verschickt=?, frist=?, antwort_am=?, ergebnis=?, erinnert=? WHERE id=?',
                              (neu['verschickt'], neu['frist'], neu['antwort_am'], neu['ergebnis'], z['erinnert'] if neu['frist'] == z['frist'] else 0, z['id']))
        else:
            return self.antwort(400, {'fehler': 'anfrage'})
        self.antwort(200, {'faelle': self.faelle(v, k), 'fall': neu_id})

    def datei_pruefen(self, d):
        typ = str(d.get('typ', ''))
        try:
            daten = base64.b64decode(str(d.get('daten', '')), validate=True)
        except Exception:
            return None
        if typ not in DATEI_ARTEN or not daten.startswith(DATEI_ARTEN[typ]) or len(daten) > MAX_DATEI: return None
        return (str(d.get('name', 'Datei')).strip()[:120] or 'Datei', typ, daten)

    def akte_datei(self, v, k, d):
        if not k['verwaltung']: return self.antwort(403, {'fehler': 'verwaltung'})
        if d.get('aktion') == 'loeschen':
            v.execute('DELETE FROM akte_datei WHERE id=? AND konto_id=?', (d.get('datei') if isinstance(d.get('datei'), int) else 0, k['id']))
            return self.antwort(200, {'faelle': self.faelle(v, k)})
        fall = v.execute('SELECT id FROM fall WHERE id=? AND konto_id=?', (d.get('fall') if isinstance(d.get('fall'), int) else 0, k['id'])).fetchone()
        if not fall: return self.antwort(404, {'fehler': 'keins'})
        if v.execute('SELECT COUNT(*) FROM akte_datei WHERE fall_id=? AND konto_id=?', (fall['id'], k['id'])).fetchone()[0] >= MAX_DATEIEN: return self.antwort(400, {'fehler': 'voll'})
        datei = self.datei_pruefen(d)
        if not datei: return self.antwort(400, {'fehler': 'datei'})
        v.execute('INSERT INTO akte_datei(fall_id, konto_id, name, typ, daten, angelegt) VALUES(?,?,?,?,?,?)', (fall['id'], k['id']) + datei + (int(time.time()),))
        self.antwort(200, {'faelle': self.faelle(v, k)})

    def akte_eintrag(self, v, k, d):
        """Erhaltenes Schreiben, Zahlung oder eigenes Schreiben zum Fall legen, wahlweise mit Beleg."""
        if not k['verwaltung']: return self.antwort(403, {'fehler': 'verwaltung'})
        tag = lambda w: w if isinstance(w, str) and ISO_RE.match(w) else ''
        fall = v.execute('SELECT id FROM fall WHERE id=? AND konto_id=?', (d.get('fall') if isinstance(d.get('fall'), int) else 0, k['id'])).fetchone()
        if not fall: return self.antwort(404, {'fehler': 'keins'})
        # Beleg nachreichen: die Datei kommt zu einem Schritt, der schon von Hand eingetragen ist
        if isinstance(d.get('eintrag'), int) and not isinstance(d.get('eintrag'), bool) and d.get('eintrag'):
            alt = v.execute('SELECT id, beleg FROM ereignis WHERE id=? AND konto_id=? AND fall_id=?', (d['eintrag'], k['id'], fall['id'])).fetchone()
            if not alt: return self.antwort(404, {'fehler': 'keins'})
            if alt['beleg'] and v.execute('SELECT 1 FROM akte_datei WHERE id=? AND konto_id=?', (alt['beleg'], k['id'])).fetchone(): return self.antwort(400, {'fehler': 'angaben'})
            if v.execute('SELECT COUNT(*) FROM akte_datei WHERE fall_id=? AND konto_id=?', (fall['id'], k['id'])).fetchone()[0] >= MAX_DATEIEN: return self.antwort(400, {'fehler': 'voll'})
            datei = self.datei_pruefen(d)
            if not datei: return self.antwort(400, {'fehler': 'datei'})
            did = v.execute('INSERT INTO akte_datei(fall_id, konto_id, ereignis_id, name, typ, daten, angelegt) VALUES(?,?,?,?,?,?,?)', (fall['id'], k['id'], alt['id']) + datei + (int(time.time()),)).lastrowid
            v.execute('UPDATE ereignis SET beleg=? WHERE id=?', (did, alt['id']))
            return self.antwort(200, {'faelle': self.faelle(v, k), 'fall': fall['id'], 'eintrag': alt['id'], 'datei': did})
        art, datum = d.get('art'), tag(d.get('datum'))
        if art not in EREIGNIS_ARTEN or not datum: return self.antwort(400, {'fehler': 'angaben'})
        if art in ('zahlung', 'erstattung') and not self.cent(d.get('betrag')): return self.antwort(400, {'fehler': 'angaben'})
        if v.execute('SELECT COUNT(*) FROM ereignis WHERE fall_id=? AND konto_id=?', (fall['id'], k['id'])).fetchone()[0] >= MAX_EREIGNISSE: return self.antwort(400, {'fehler': 'voll'})
        datei, vorhanden = None, 0
        if isinstance(d.get('beleg'), int) and d.get('beleg'):
            z = v.execute('SELECT id FROM akte_datei WHERE id=? AND konto_id=? AND fall_id=?', (d['beleg'], k['id'], fall['id'])).fetchone()
            vorhanden = z['id'] if z else 0
        elif d.get('daten'):
            if v.execute('SELECT COUNT(*) FROM akte_datei WHERE fall_id=? AND konto_id=?', (fall['id'], k['id'])).fetchone()[0] >= MAX_DATEIEN: return self.antwort(400, {'fehler': 'voll'})
            datei = self.datei_pruefen(d)
            if not datei: return self.antwort(400, {'fehler': 'datei'})
        t = lambda n, grenze: str(d.get(n, '')).strip()[:grenze]
        # kommt neue Post vom Gericht, gilt die Angabe „Vollstreckung beendet“ nicht mehr ungefragt
        if art == 'gericht': v.execute("UPDATE fall SET stufe='' WHERE id=? AND stufe='beendet'", (fall['id'],))
        eid = v.execute('INSERT INTO ereignis(konto_id, fall_id, art, datum, titel, von, an, betrag, az, frist, konto, zweck, rechnung, haupt, bezug, bezug_datum, zahlart, angaben, angelegt) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (k['id'], fall['id'], art, datum, t('titel', 200), t('von', 160), t('an', 160), self.cent(d.get('betrag')), t('az', 200), tag(d.get('frist')),
                         t('konto', 80), t('zweck', 300), t('rechnung', 80), self.cent(d.get('haupt')), t('bezug', 80), tag(d.get('bezug_datum')),
                         d.get('zahlart') if art == 'zahlung' and d.get('zahlart') in ('rate', 'teil') else '',
                         self.posten_text(d.get('angaben')) if art in ('eingang', 'gericht') else '', int(time.time()))).lastrowid
        if art == 'zahlung': v.execute("UPDATE fall SET rate_erinnert='' WHERE id=?", (fall['id'],))
        if datei:
            vorhanden = v.execute('INSERT INTO akte_datei(fall_id, konto_id, ereignis_id, name, typ, daten, angelegt) VALUES(?,?,?,?,?,?,?)', (fall['id'], k['id'], eid) + datei + (int(time.time()),)).lastrowid
        if vorhanden: v.execute('UPDATE ereignis SET beleg=? WHERE id=?', (vorhanden, eid))
        if art == 'nachweis':
            nr = self.sendung(t('titel', 200) + ' ' + t('az', 200))
            passend = [b for b in v.execute('SELECT * FROM akte WHERE fall_id=? AND konto_id=? ORDER BY verschickt DESC, id DESC', (fall['id'], k['id'])).fetchall() if nr and nr in re.sub(r'[\s.\-]', '', b['text'].upper())]
            if len(passend) == 1: self.nachweis_zuordnen(v, v.execute('SELECT * FROM ereignis WHERE id=?', (eid,)).fetchone(), passend[0])
        v.execute('UPDATE fall SET abgeschlossen=0 WHERE id=?', (fall['id'],))
        self.antwort(200, {'faelle': self.faelle(v, k), 'fall': fall['id'], 'eintrag': eid, 'datei': vorhanden})

    def bild(self, v, k, d):
        roh = str(d.get('daten', ''))
        if not roh:
            v.execute('UPDATE konten SET bild=NULL, bild_stand=0 WHERE id=?', (k['id'],))
            return self.fertig(v, k)
        try:
            daten = base64.b64decode(roh, validate=True)
        except Exception:
            return self.antwort(400, {'fehler': 'bild'})
        if len(daten) > MAX_BILD or daten[:3] != b'\xff\xd8\xff': return self.antwort(400, {'fehler': 'bild'})
        v.execute('UPDATE konten SET bild=?, bild_stand=? WHERE id=?', (daten, int(time.time()), k['id']))
        self.fertig(v, k)

    def check(self, v, k, d):
        c = d.get('check')
        if c is None:
            v.execute('UPDATE konten SET check_json=NULL, check_stand=0 WHERE id=?', (k['id'],))
            return self.antwort(200, {'ok': True, 'stand': 0})
        if not isinstance(c, dict) or not isinstance(c.get('eintraege'), list) or len(c['eintraege']) > 200:
            return self.antwort(400, {'fehler': 'angaben'})
        jetzt = int(time.time())
        v.execute('UPDATE konten SET check_json=?, check_stand=? WHERE id=?', (json.dumps(c, ensure_ascii=False), jetzt, k['id']))
        self.antwort(200, {'ok': True, 'stand': jetzt})


WISSEN_FREI = 2   # so viele Erklärungen je Thema lesen auch Nichtmitglieder

def wissen(mitglied):
    """Die Wissensdatenbank: Themen mit Urteilen. Gelesen wird wissen.json aus dem Datenordner des Servers,
    ersatzweise die Fassung neben diesem Programm. Nichtmitglieder bekommen je Thema nur die ersten
    Erklärungen; von den übrigen Urteilen nur Gericht, Datum, Aktenzeichen und Titel."""
    daten = None
    for ort in (os.path.join(DATEN, 'wissen.json'), os.path.join(os.path.dirname(os.path.abspath(__file__)), 'wissen.json')):
        try:
            with open(ort, encoding='utf-8') as f: daten = json.load(f)
            break
        except Exception:
            continue
    text = lambda w, n: str(w or '').strip()[:n]
    aus = []
    for t in (daten.get('themen') if isinstance(daten, dict) else None) or []:
        if not isinstance(t, dict) or not text(t.get('id'), 40) or not text(t.get('name'), 80): continue
        urteile = []
        for u in t.get('urteile') or []:
            if not isinstance(u, dict) or not text(u.get('titel'), 300): continue
            frei = mitglied or len(urteile) < WISSEN_FREI
            datum = text(u.get('datum'), 10)
            e = {'gericht': text(u.get('gericht'), 80), 'datum': datum if ISO_RE.match(datum) else '', 'az': text(u.get('az'), 60), 'titel': text(u.get('titel'), 300), 'frei': frei}
            if frei:
                quelle = text(u.get('quelle'), 400)
                e.update(kurz=text(u.get('kurz'), 1200), passt=text(u.get('passt'), 200), quelle=quelle if quelle.startswith('https://') else '')
            urteile.append(e)
        aus.append({'id': text(t.get('id'), 40), 'name': text(t.get('name'), 80), 'urteile': urteile})
    return aus


def bausteine(mitglied):
    """Die Vereinsbausteine: Absätze für Briefe, die der Verein aus Urteilen und aus den Ergebnissen der Mitglieder
    erarbeitet und freigegeben hat. Gelesen wird bausteine.json aus dem Datenordner des Servers, ersatzweise die
    Fassung neben diesem Programm. Für alle Mitglieder dieselbe Sammlung: Zugeordnet wird nur über das Thema oder
    die Art des Briefs, nie über den Fall. Nichtmitglieder bekommen nur die Überschrift, nicht den Text.
    Ohne "freigegeben": true erscheint ein Baustein nicht."""
    daten = None
    for ort in (os.path.join(DATEN, 'bausteine.json'), os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bausteine.json')):
        try:
            with open(ort, encoding='utf-8') as f: daten = json.load(f)
            break
        except Exception:
            continue
    text = lambda w, n: str(w or '').strip()[:n]
    aus, gesehen = [], set()
    for b in (daten.get('bausteine') if isinstance(daten, dict) else None) or []:
        if not isinstance(b, dict) or b.get('freigegeben') is not True: continue
        bid = re.sub(r'[^a-z0-9_]', '', text(b.get('id'), 24).lower())
        titel, inhalt = text(b.get('titel'), 200), text(b.get('text'), 3000)
        if not bid or not titel or not inhalt or bid in gesehen: continue
        gesehen.add(bid)
        briefe = b.get('briefe') if isinstance(b.get('briefe'), list) else []
        e = {'id': bid, 'titel': titel, 'thema': text(b.get('thema'), 40), 'briefe': [text(x, 60) for x in briefe if text(x, 60)][:20]}
        if mitglied: e['text'] = inhalt
        aus.append(e)
    return aus


def anleitungen(mitglied):
    """Anleitungen zur finanziellen Bildung, das zweite Feld der Wissensdatenbank neben den Urteilen. Gelesen wird
    anleitungen.json aus dem Datenordner des Servers, ersatzweise die Fassung neben diesem Programm. Allgemeine
    Anleitungen in Stufen, für alle Mitglieder gleich. Nichtmitglieder lesen die als "frei" markierten ganz und sehen
    von den übrigen nur Nummer und Titel. Ohne "freigegeben": true erscheint eine Anleitung nicht."""
    daten = None
    for ort in (os.path.join(DATEN, 'anleitungen.json'), os.path.join(os.path.dirname(os.path.abspath(__file__)), 'anleitungen.json')):
        try:
            with open(ort, encoding='utf-8') as f: daten = json.load(f)
            break
        except Exception:
            continue
    if not isinstance(daten, dict): return {'stufen': [], 'anleitungen': []}
    text = lambda w, n: str(w or '').strip()[:n]
    liste = lambda w, zahl, n: [text(x, n) for x in (w if isinstance(w, list) else []) if text(x, n)][:zahl]
    namen = {}
    for s in daten.get('stufen') or []:
        if isinstance(s, dict) and isinstance(s.get('nr'), int) and 1 <= s['nr'] <= 20 and text(s.get('name'), 80): namen[s['nr']] = text(s.get('name'), 80)
    aus, gesehen = [], set()
    for a in daten.get('anleitungen') or []:
        if not isinstance(a, dict) or a.get('freigegeben') is not True: continue
        aid = re.sub(r'[^a-z0-9_]', '', text(a.get('id'), 24).lower()); titel = text(a.get('titel'), 200)
        if not aid or not titel or aid in gesehen or a.get('stufe') not in namen: continue
        gesehen.add(aid)
        offen = mitglied or a.get('frei') is True
        e = {'id': aid, 'stufe': a['stufe'], 'nr': text(a.get('nr'), 8), 'titel': titel, 'frei': offen}
        if offen:
            stand = text(a.get('stand'), 10); app = a.get('app') if isinstance(a.get('app'), dict) else {}
            e.update(worum=text(a.get('worum'), 800), brauchst=liste(a.get('brauchst'), 8, 300), schritte=liste(a.get('schritte'), 14, 700),
                     hinweis=text(a.get('hinweis'), 700), stand=stand if ISO_RE.match(stand) else '')
            if text(app.get('text'), 60) and re.fullmatch(r'#[a-z]{2,20}', text(app.get('ziel'), 30)): e['app'] = {'text': text(app.get('text'), 60), 'ziel': text(app.get('ziel'), 30)}
        aus.append(e)
    belegt = {a['stufe'] for a in aus}
    return {'stufen': [{'nr': n, 'name': namen[n]} for n in sorted(namen) if n in belegt], 'anleitungen': aus}


def verwaltung(arg):
    was = arg[0]
    with db() as v:
        if was == 'anlegen' and len(arg) >= 5:
            email, vor, nach, anrede = arg[1].strip().lower(), arg[2], arg[3], arg[4].lower()
            if not MAIL_RE.match(email) or anrede not in ('du', 'sie'): sys.exit('E-Mail oder Anrede (du|sie) ungültig.')
            paket = int(arg[5]) if len(arg) > 5 else 0; verw = int(arg[6]) if len(arg) > 6 else 0; mitglied = int(arg[7]) if len(arg) > 7 else 0
            v.execute('''INSERT INTO konten(email, vorname, nachname, anrede, briefpaket, verwaltung, mitglied, angelegt) VALUES(?,?,?,?,?,?,?,?)
                         ON CONFLICT(email) DO UPDATE SET vorname=excluded.vorname, nachname=excluded.nachname, anrede=excluded.anrede,
                         briefpaket=excluded.briefpaket, verwaltung=excluded.verwaltung, mitglied=excluded.mitglied''',
                      (email, vor, nach, anrede, paket or verw, verw, mitglied, int(time.time())))
            nummern_vergeben(v); print('Konto gespeichert:', email)
        elif was in ('mitglied', 'briefpaket', 'verwaltung', 'admin') and len(arg) == 3 and arg[2] in ('0', '1'):
            n = v.execute('UPDATE konten SET %s=? WHERE email=?' % was, (int(arg[2]), arg[1].strip().lower())).rowcount
            nummern_vergeben(v); print(('%s=%s gesetzt für' % (was.capitalize(), arg[2])) if n else 'Kein Konto mit dieser Adresse:', arg[1])
        elif was == 'erinnern':
            print('Erinnerungen verschickt:', erinnern())
        elif was == 'liste':
            for k in v.execute('SELECT * FROM konten ORDER BY id'):
                print('%d  %s  %s %s  %s  Briefpaket=%d  Verwaltung=%d  Mitglied=%d  Vormerkung=%s' % (k['id'], k['email'], k['vorname'], k['nachname'], k['anrede'], k['briefpaket'], k['verwaltung'], k['mitglied'], time.strftime('%d.%m.%Y', time.localtime(k['vormerkung'])) if k['vormerkung'] else 'nein'))
        elif was == 'loeschen' and len(arg) == 2:
            n = v.execute('DELETE FROM konten WHERE email=?', (arg[1].strip().lower(),)).rowcount
            print('Gelöscht:' if n else 'Kein Konto mit dieser Adresse:', arg[1])
        elif was == 'testmail' and len(arg) == 2:
            sende(arg[1], 'Test: Mein FinaGator', 'Diese E-Mail bestätigt, dass der Versand vom Server funktioniert.\n')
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
        threading.Thread(target=erinnerer, daemon=True).start()
        ThreadingHTTPServer(('127.0.0.1', PORT), Dienst).serve_forever()
