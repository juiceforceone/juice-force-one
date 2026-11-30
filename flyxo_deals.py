#!/usr/bin/env python3
"""
Juice Force One - FlyXO empty leg deals tracker.

- Loads https://flyxo.com/flight-deals/ in headless Google Chrome (the deals are
  rendered by JavaScript, so a plain download would see nothing).
- Keeps empty legs departing Toronto, arriving in Toronto, or departing a European city.
- Sends a macOS notification whenever there are Toronto -> Caribbean empty legs.
- Writes a dashboard page (deals.html) and opens it with --open.

Standard library only; needs Google Chrome installed.
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from html.parser import HTMLParser
from pathlib import Path

URL = "https://flyxo.com/flight-deals/"
CHROME = os.environ.get("CHROME_PATH") or (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" if sys.platform == "darwin" else "google-chrome")
SITE = {"on": False, "url": ""}  # set by --site (shared web page built in the cloud)
DATA_DIR = Path(os.environ.get("FLYXO_DATA_DIR", Path.home() / "Library/Application Support/FlyXODeals"))
STATE_FILE = DATA_DIR / "state.json"
DASHBOARD = DATA_DIR / "deals.html"
LOG_FILE = DATA_DIR / "run.log"

TORONTO = {"toronto", "toronto pearson", "toronto city", "billy bishop", "yyz", "ytz", "pearson"}

# City / region names as FlyXO writes them (lower-case). Extend freely.
EUROPE = {
    # UK & Ireland
    "london", "farnborough", "luton", "biggin hill", "stansted", "manchester", "birmingham", "edinburgh",
    "glasgow", "norwich", "bristol", "leeds", "newcastle", "belfast", "dublin", "shannon", "cork", "jersey",
    "guernsey", "southampton", "oxford", "cambridge", "aberdeen", "inverness", "isle of man",
    # France & Monaco
    "paris", "le bourget", "nice", "cannes", "monaco", "lyon", "marseille", "toulouse", "bordeaux", "nantes",
    "strasbourg", "geneva", "courchevel", "megeve", "chambery", "biarritz", "ajaccio", "bastia", "figari",
    "calvi", "montpellier", "lille", "rennes", "deauville", "avignon", "saint tropez", "st tropez", "la mole",
    # Benelux
    "amsterdam", "rotterdam", "eindhoven", "brussels", "antwerp", "liege", "oostende", "ostend",
    "luxembourg", "maastricht",
    # DACH
    "zurich", "basel", "bern", "lugano", "sion", "st moritz", "st. moritz", "samedan", "gstaad", "saanen",
    "vienna", "salzburg", "innsbruck", "graz", "linz", "klagenfurt", "munich", "berlin", "frankfurt",
    "hamburg", "dusseldorf", "düsseldorf", "cologne", "koln", "köln", "stuttgart", "nuremberg", "nürnberg",
    "hannover", "hanover", "leipzig", "dresden", "bremen", "memmingen", "friedrichshafen", "sylt",
    "mannheim", "karlsruhe", "baden-baden", "dortmund", "munster", "paderborn",
    # Iberia
    "madrid", "barcelona", "malaga", "málaga", "marbella", "seville", "sevilla", "valencia", "palma",
    "palma de mallorca", "mallorca", "ibiza", "menorca", "murcia", "alicante", "bilbao", "girona",
    "santander", "san sebastian", "tenerife", "gran canaria", "las palmas", "lanzarote", "lisbon",
    "porto", "faro", "madeira", "funchal", "cascais", "azores", "ponta delgada",
    # Italy & Malta
    "milan", "rome", "florence", "venice", "naples", "turin", "bologna", "pisa", "genoa", "verona",
    "olbia", "cagliari", "palermo", "catania", "bari", "brindisi", "lamezia", "rimini", "ancona",
    "trieste", "bergamo", "parma", "perugia", "pescara", "treviso", "cuneo", "elba", "capri", "malta",
    # Nordics & Baltics
    "copenhagen", "billund", "aarhus", "stockholm", "gothenburg", "malmo", "malmö", "oslo", "bergen",
    "stavanger", "trondheim", "tromso", "tromsø", "helsinki", "rovaniemi", "kittila", "kittilä", "ivalo",
    "reykjavik", "keflavik", "riga", "tallinn", "vilnius", "kaunas", "visby", "lulea", "kiruna",
    # Central & Eastern Europe
    "prague", "brno", "karlovy vary", "warsaw", "krakow", "kraków", "gdansk", "wroclaw", "katowice",
    "poznan", "budapest", "pecs", "debrecen", "bratislava", "kosice", "ljubljana", "zagreb", "split",
    "dubrovnik", "zadar", "pula", "belgrade", "sarajevo", "podgorica", "tivat", "skopje", "tirana",
    "bucharest", "cluj", "cluj napoca", "timisoara", "iasi", "sofia", "varna", "burgas", "chisinau",
    "chisinau (kishinev)", "kishinev", "kyiv", "kiev", "lviv", "odessa", "minsk",
    # Greece, Cyprus, Turkey (European side) & others
    "athens", "mykonos", "santorini", "rhodes", "corfu", "crete", "heraklion", "chania", "thessaloniki",
    "kos", "zakynthos", "kefalonia", "skiathos", "paros", "cyprus", "larnaca", "paphos", "istanbul",
}

CARIBBEAN = {
    "nassau", "bahamas", "exuma", "great exuma", "eleuthera", "harbour island", "abaco", "marsh harbour",
    "bimini", "freeport", "grand bahama", "turks and caicos", "providenciales", "turks & caicos",
    "grand cayman", "cayman", "cayman islands", "jamaica", "montego bay", "kingston", "ocho rios",
    "puerto rico", "san juan", "dominican republic", "punta cana", "santo domingo", "la romana",
    "puerto plata", "samana", "cuba", "havana", "varadero", "aruba", "curacao", "curaçao", "bonaire",
    "st. maarten", "st maarten", "sint maarten", "st. martin", "st martin", "anguilla", "st. barths",
    "st barths", "st barts", "st. barts", "st barthelemy", "saint barthelemy", "antigua", "barbuda",
    "st. kitts", "st kitts", "nevis", "st kitts and nevis", "montserrat", "guadeloupe", "martinique",
    "dominica", "st. lucia", "st lucia", "saint lucia", "st. vincent", "st vincent", "mustique",
    "canouan", "bequia", "grenada", "barbados", "trinidad", "tobago", "port of spain",
    "virgin islands", "british virgin islands", "tortola", "virgin gorda", "st. thomas", "st thomas",
    "st. croix", "st croix", "beef island", "caribbean",
}


def norm(city):
    c = city.strip().lower()
    c = re.sub(r"\s+", " ", c)
    return c


def in_region(city, region):
    c = norm(city)
    if c in region:
        return True
    # "Paris Le Bourget", "Nassau, Bahamas", "London (Luton)" ...
    # but never "Naples, FL" / "Rochester, NY" (a US/Canadian state code after the comma).
    if re.search(r",\s*[a-z]{2}$", c):
        return False
    head = re.split(r"[,(/-]", c)[0].strip()
    return head in region


def is_toronto(city):
    return in_region(city, TORONTO)


# Flights touching these cities (departing or arriving) are highlighted.
HIGHLIGHT = TORONTO | {"amsterdam", "schiphol", "amsterdam schiphol", "ams"}


def is_highlight(city):
    return in_region(city, HIGHLIGHT)


# ---------------------------------------------------------------- scraping

def render_page():
    if not (os.path.exists(CHROME) or shutil.which(CHROME)):
        raise SystemExit("Google Chrome not found at " + CHROME)
    profile = tempfile.mkdtemp(prefix="flyxo-chrome-")
    try:
        out = subprocess.run(
            [CHROME, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check"]
            + (["--no-sandbox", "--disable-dev-shm-usage"] if os.environ.get("CI") else []) + [
             "--user-data-dir=" + profile, "--virtual-time-budget=20000", "--dump-dom", URL],
            capture_output=True, text=True, timeout=120,
        )
        return out.stdout
    finally:
        shutil.rmtree(profile, ignore_errors=True)


class DealParser(HTMLParser):
    """Collects text pieces inside each <a data-testid="empty_leg"> card."""

    def __init__(self):
        super().__init__()
        self.cards = []
        self.cur = None
        self.depth = 0
        self.tag_stack = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if self.cur is None:
            if tag == "a" and a.get("data-testid") == "empty_leg":
                self.cur = {"href": a.get("href", ""), "p": [], "span": []}
                self.depth = 1
            return
        if tag == "a":
            self.depth += 1
        self.tag_stack.append(tag)

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag == "a":
            self.depth -= 1
            if self.depth == 0:
                self.cards.append(self.cur)
                self.cur = None
                self.tag_stack = []
                return
        if self.tag_stack:
            self.tag_stack.pop()

    def handle_data(self, data):
        if self.cur is None or not data.strip():
            return
        tag = self.tag_stack[-1] if self.tag_stack else ""
        if tag in ("p", "span"):
            self.cur[tag].append(data.strip())


def parse_date(text, today):
    try:
        d = dt.datetime.strptime(text.strip().title(), "%d %b").date()
    except ValueError:
        return None
    d = d.replace(year=today.year)
    if d < today - dt.timedelta(days=60):  # e.g. "03 Jan" seen in December
        d = d.replace(year=today.year + 1)
    return d


def parse_deals(dom, today):
    p = DealParser()
    p.feed(dom)
    deals = []
    for c in p.cards:
        prices = [s for s in c["span"] if re.search(r"\d", s) and re.search(r"[$€£]|USD|EUR", s)]
        cities = [s for s in c["span"] if s not in prices]
        if len(cities) < 2 or len(c["p"]) < 2:
            continue
        m = re.search(r"/deals/(\d+)", c["href"])
        date = parse_date(c["p"][1], today)
        deals.append({
            "id": m.group(1) if m else c["href"],
            "url": c["href"] if c["href"].startswith("http") else "https://flyxo.com" + c["href"],
            "weekday": c["p"][0],
            "date": date.isoformat() if date else c["p"][1],
            "from": cities[0].strip(),
            "to": cities[-1].strip(),
            "price": prices[0] if prices else "",
            "type": next((t for t in c["p"][2:] if "leg" in t.lower()), "Empty leg"),
        })
    return deals


def price_value(d):
    digits = re.sub(r"[^\d]", "", d.get("price", ""))
    return int(digits) if digits else 10**9


# ---------------------------------------------------------------- outputs

def notify(title, message, subtitle=""):
    subprocess.run([
        "osascript",
        "-e", "on run argv",
        "-e", 'display notification (item 1 of argv) with title (item 2 of argv) '
              'subtitle (item 3 of argv) sound name "Glass"',
        "-e", "end run",
        message, title, subtitle,
    ], check=False)


# ---------------------------------------------------------------- email
# Settings live in config.json (written by setup_email.sh). The password is
# never stored in a file: it sits in the macOS Keychain under KEYCHAIN_SERVICE.

CONFIG_FILE = DATA_DIR / "config.json"
KEYCHAIN_SERVICE = "FlyXODeals-SMTP"


def load_email_config():
    if not CONFIG_FILE.exists():
        return None
    try:
        cfg = json.loads(CONFIG_FILE.read_text())
    except ValueError:
        return None
    if not cfg.get("email_to") or not cfg.get("smtp_host"):
        return None
    return cfg


def keychain_password(account):
    out = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", account, "-w"],
        capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError("email password not found in Keychain - run setup_email.sh again")
    return out.stdout.rstrip("\n")


def fmt_date(iso):
    try:
        return dt.date.fromisoformat(iso).strftime("%a %d %b")
    except ValueError:
        return iso


def build_email(to_caribbean, test=False):
    n = len(to_caribbean)
    subject = "{}{} Toronto → Caribbean empty leg{} today".format(
        "[TEST] " if test else "", n, "" if n == 1 else "s")
    lines = ["{}  {} → {}  {}\n  {}".format(fmt_date(d["date"]), d["from"], d["to"], d["price"], d["url"])
             for d in to_caribbean]
    text = "Empty legs from Toronto to the Caribbean on flyxo.com:\n\n" + "\n\n".join(lines) + \
        "\n\nAll deals: " + URL + "\n"
    rows = "".join(
        '<tr><td style="padding:8px 16px 8px 0;color:#666;white-space:nowrap">{date}</td>'
        '<td style="padding:8px 16px 8px 0"><a href="{url}" style="color:#0a7f7a;text-decoration:none">'
        '{f} → {t}</a></td><td style="padding:8px 0;font-weight:600;text-align:right">{p}</td></tr>'.format(
            date=html.escape(fmt_date(d["date"])), url=html.escape(d["url"]), f=html.escape(d["from"]),
            t=html.escape(d["to"]), p=html.escape(d["price"]))
        for d in to_caribbean)
    body = ('<div style="font:15px/1.4 -apple-system,Helvetica,Arial,sans-serif;color:#1c1c1c">'
            '<h2 style="font-size:18px;margin:0 0 4px">Toronto → Caribbean empty legs</h2>'
            '<p style="color:#666;margin:0 0 12px">{note}</p><table style="border-collapse:collapse">{rows}'
            '</table><p style="margin-top:16px"><a href="{url}" style="color:#0a7f7a">See all deals on flyxo.com</a>'
            '</p></div>').format(
        note="This is a test of your daily alert - the flights below are samples." if test
        else "Listed on flyxo.com today.", rows=rows, url=URL)
    return subject, text, body


def send_email(cfg, subject, text, body):
    import smtplib
    import ssl
    from email.message import EmailMessage

    user = cfg.get("smtp_user") or cfg["email_from"]
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg.get("email_from") or user
    msg["To"] = cfg["email_to"]
    msg.set_content(text)
    msg.add_alternative(body, subtype="html")
    port = int(cfg.get("smtp_port", 587))
    ctx = ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(cfg["smtp_host"], port, context=ctx, timeout=30)
    else:
        server = smtplib.SMTP(cfg["smtp_host"], port, timeout=30)
        server.starttls(context=ctx)
    with server:
        server.login(user, keychain_password(user))
        server.send_message(msg)


def email_caribbean(to_caribbean, test=False):
    """Returns a short status string; never raises."""
    cfg = load_email_config()
    if not cfg:
        return "email not set up"
    try:
        send_email(cfg, *build_email(to_caribbean, test=test))
        return "emailed " + cfg["email_to"]
    except Exception as e:  # noqa: BLE001
        notify("Juice Force One", "Couldn't send the email alert: {}".format(e))
        return "EMAIL ERROR " + repr(e)


def card_rows(deals, new_ids):
    if not deals:
        return '<p class="empty">Nothing right now.</p>'
    rows = []
    for d in deals:
        try:
            nice = dt.date.fromisoformat(d["date"]).strftime("%a %d %b")
        except ValueError:
            nice = d["date"]
        badge = '<span class="new">NEW</span>' if d["id"] in new_ids else ""

        def city(name):
            esc = html.escape(name)
            return '<b class="hl-city">{}</b>'.format(esc) if is_highlight(name) else esc

        hl = is_highlight(d["from"]) or is_highlight(d["to"])
        rows.append(
            '<a class="deal{cls}" href="{url}" target="_blank"><span class="date">{date}</span>'
            '<span class="route">{f} <span class="arrow">→</span> {t}</span>{badge}'
            '<span class="price">{price}</span></a>'.format(
                cls=" hl" if hl else "", url=html.escape(d["url"]), date=html.escape(nice), f=city(d["from"]),
                t=city(d["to"]), price=html.escape(d["price"]), badge=badge))
    return "\n".join(rows)


def write_dashboard(groups, new_ids, checked_at, total):
    sections, stats = [], []
    for title, note, deals, accent in groups:
        sections.append(
            '<section class="panel{cls}"><header><h2>{t}</h2><span class="count">{n}</span></header>'
            '<p class="note">{note}</p><div class="list">{rows}</div></section>'.format(
                cls=" accent" if accent else "", t=html.escape(title), n=len(deals),
                note=html.escape(note), rows=card_rows(deals, new_ids)))
        stats.append('<div class="stat{cls}"><b>{n}</b><span>{t}</span></div>'.format(
            cls=" accent" if accent else "", n=len(deals), t=html.escape(title)))
    # Artwork sits next to deals.html (copied there by install.sh); skip it if missing.
    has_bg = (DASHBOARD.parent / "bg.jpg").exists()
    has_hero = (DASHBOARD.parent / "hero.jpg").exists()
    page = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Juice Force One</title>
@@HEADEXTRA@@
<style>
:root{color-scheme:dark;--ink:#f4f1ea;--muted:rgba(244,241,234,.6);--faint:rgba(244,241,234,.38);
--glass:rgba(12,16,28,.58);--glass-edge:rgba(255,255,255,.09);--line:rgba(255,255,255,.07);
--gold:#e8c26a;--gold-deep:#b8892c;--gold-bg:rgba(232,194,106,.13);--aqua:#5fe0d0;--aqua-bg:rgba(95,224,208,.10);--new:#ff9f6b}
*{box-sizing:border-box}
html{background:#05070d}
body{margin:0;color:var(--ink);font:15px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;
min-height:100vh;background:transparent}
body:before{content:"";position:fixed;inset:0;z-index:-1;background:
linear-gradient(180deg,rgba(4,7,16,.55) 0%,rgba(4,7,16,.82) 45%,rgba(3,5,11,.95) 100%),
@@BG@@ #05070d}
main{max-width:920px;margin:0 auto;padding:56px 20px 72px}
.hero{position:relative;border-radius:22px;overflow:hidden;aspect-ratio:1125/700;display:flex;align-items:flex-start;
border:1px solid var(--glass-edge);box-shadow:0 30px 80px rgba(0,0,0,.55);background:#0b1020 @@HERO@@ center bottom/cover no-repeat}
.hero:after{content:"";position:absolute;inset:0;background:
linear-gradient(180deg,rgba(5,10,30,.55) 0%,rgba(5,10,30,.15) 38%,rgba(5,8,18,0) 55%,rgba(5,8,18,0) 85%,rgba(5,8,18,.55) 100%)}
.hero-inner{position:relative;z-index:1;padding:30px 32px;width:100%}
.eyebrow{font-size:11px;letter-spacing:.32em;text-transform:uppercase;color:var(--gold);font-weight:600}
h1{font-family:Didot,"Bodoni 72","Playfair Display",Georgia,serif;font-weight:700;font-size:54px;line-height:1;
letter-spacing:.06em;margin:8px 0 6px;text-transform:uppercase;
background:linear-gradient(180deg,#fff 20%,#e9dcc0 100%);-webkit-background-clip:text;background-clip:text;color:transparent;
text-shadow:0 2px 30px rgba(0,0,0,.35)}
.meta{color:rgba(244,241,234,.78);font-size:13px;margin:0;text-shadow:0 1px 8px rgba(0,0,0,.5)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:18px 0 26px}
.stat{background:var(--glass);border:1px solid var(--glass-edge);border-radius:16px;padding:14px 16px;
-webkit-backdrop-filter:blur(18px) saturate(140%);backdrop-filter:blur(18px) saturate(140%)}
.stat b{display:block;font-size:28px;font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.stat span{font-size:12px;color:var(--muted)}
.stat.accent b{color:var(--aqua)}
.panel{background:var(--glass);border:1px solid var(--glass-edge);border-radius:20px;padding:20px 22px 8px;margin-bottom:22px;
-webkit-backdrop-filter:blur(22px) saturate(140%);backdrop-filter:blur(22px) saturate(140%);box-shadow:0 18px 50px rgba(0,0,0,.35)}
.panel header{display:flex;align-items:center;gap:10px}
h2{font-size:18px;margin:0;font-weight:650;letter-spacing:.01em}
.count{font-size:12px;font-weight:700;color:#0b0f1a;background:var(--ink);border-radius:999px;padding:1px 9px;opacity:.85}
.panel.accent{border-color:rgba(95,224,208,.45);background:linear-gradient(135deg,rgba(95,224,208,.14),rgba(12,16,28,.6) 55%);
box-shadow:0 0 0 1px rgba(95,224,208,.15),0 18px 60px rgba(30,180,170,.18)}
.panel.accent .count{background:var(--aqua)}
.note{color:var(--faint);margin:4px 0 10px;font-size:13px}
.deal{display:flex;gap:16px;align-items:center;padding:12px 10px;margin:0 -10px;border-top:1px solid var(--line);
color:inherit;text-decoration:none;border-radius:10px;transition:background .15s}
.deal:hover{background:rgba(255,255,255,.06)}
.deal.hl{background:linear-gradient(90deg,var(--gold-bg),rgba(232,194,106,.03));box-shadow:inset 3px 0 0 var(--gold);border-top-color:transparent}
.deal.hl:hover{background:linear-gradient(90deg,rgba(232,194,106,.2),rgba(232,194,106,.05))}
.hl-city{color:var(--gold);font-weight:650}
.date{width:96px;flex:none;color:var(--muted);font-variant-numeric:tabular-nums;font-size:14px}
.route{flex:1;min-width:0}.arrow{color:var(--faint);margin:0 4px}
.price{font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:.01em}
.new{font-size:10px;font-weight:800;color:#1a0d05;background:var(--new);border-radius:6px;padding:2px 6px;letter-spacing:.08em}
.empty{color:var(--faint);padding:6px 0 14px;margin:0;font-style:italic}
.legend{display:inline-flex;align-items:center;gap:6px;color:var(--muted)}
.swatch{width:10px;height:10px;border-radius:3px;background:var(--gold)}
footer{color:var(--faint);font-size:12px;text-align:center;margin-top:30px}
footer a{color:var(--muted)}
@media (max-width:640px){main{padding:20px 14px 56px}h1{font-size:clamp(26px,8.4vw,38px);letter-spacing:.03em;line-height:1.05}.hero-inner{padding:20px}.eyebrow{font-size:10px}.meta{font-size:12px}.stats{grid-template-columns:repeat(2,1fr);gap:10px}.stat{padding:12px}.stat b{font-size:24px}.panel{padding:16px 16px 6px}.hero{aspect-ratio:auto;min-height:340px}.deal{gap:10px}.date{width:78px;font-size:13px}}
</style></head><body><main>
<div class="hero"><div class="hero-inner">
<div class="eyebrow">Private jet empty legs</div>
<h1>Juice Force One</h1>
<p class="meta">Checked @@CHECKED@@ · @@TOTAL@@ deals on flyxo.com · <span class="legend"><span class="swatch"></span>Toronto &amp; Amsterdam</span></p>
</div></div>
<div class="stats">@@STATS@@</div>
@@SECTIONS@@
<footer>Deals from <a href="https://flyxo.com/flight-deals/">flyxo.com/flight-deals</a> · @@FOOTNOTE@@</footer>
</main></body></html>"""
    if SITE["on"]:
        base = SITE["url"]
        desc = "{} Toronto & European private jet empty legs, updated every morning.".format(
            sum(len(g[2]) for g in groups))
        head = ('<meta name="description" content="{d}">'
                '<meta property="og:title" content="Juice Force One">'
                '<meta property="og:description" content="{d}">'
                '<meta property="og:type" content="website">'
                '<meta property="og:image" content="{b}hero.jpg">'
                '<meta name="twitter:card" content="summary_large_image">'
                '<link rel="icon" type="image/png" href="icon.png">'
                '<link rel="apple-touch-icon" href="icon.png">'
                '<meta name="theme-color" content="#05070d">').format(d=html.escape(desc), b=html.escape(base))
        foot = "updated every morning (Toronto time)"
    else:
        head, foot = "", "checked daily at 8:00"
    page = (page.replace("@@HEADEXTRA@@", head).replace("@@FOOTNOTE@@", foot).replace("@@BG@@", 'url("bg.jpg") center 42%/cover no-repeat,' if has_bg else "")
            .replace("@@HERO@@", 'url("hero.jpg")' if has_hero else "")
            .replace("@@CHECKED@@", html.escape(checked_at)).replace("@@TOTAL@@", str(total))
            .replace("@@STATS@@", "".join(stats)).replace("@@SECTIONS@@", "\n".join(sections)))
    DASHBOARD.write_text(page, encoding="utf-8")


def log(msg):
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write("[{}] {}\n".format(stamp, msg))


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--open", action="store_true", help="open the dashboard afterwards")
    ap.add_argument("--quiet", action="store_true", help="no notifications or emails")
    ap.add_argument("--test-email", action="store_true", help="send a sample alert email and exit")
    ap.add_argument("--site", metavar="DIR", help="build the shareable web page into DIR (no notifications/email)")
    ap.add_argument("--assets", metavar="DIR", default="assets", help="artwork folder for --site")
    ap.add_argument("--site-url", default="", help="public URL of the site, for link previews")
    args = ap.parse_args()

    if args.site:
        global DATA_DIR, DASHBOARD, STATE_FILE, LOG_FILE
        DATA_DIR = Path(args.site)
        DASHBOARD, STATE_FILE, LOG_FILE = DATA_DIR / "index.html", DATA_DIR / "state.json", DATA_DIR / "run.log"
        SITE["on"], SITE["url"] = True, args.site_url
        args.quiet = True
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        for f in ("bg.jpg", "hero.jpg", "icon.png"):
            if (Path(args.assets) / f).exists():
                shutil.copyfile(Path(args.assets) / f, DATA_DIR / f)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if args.test_email:
        sample = [
            {"date": (dt.date.today() + dt.timedelta(days=4)).isoformat(), "from": "Toronto", "to": "Nassau",
             "price": "$9,500", "url": URL},
            {"date": (dt.date.today() + dt.timedelta(days=6)).isoformat(), "from": "Toronto",
             "to": "Turks and Caicos", "price": "$11,250", "url": URL},
        ]
        cfg = load_email_config()
        if not cfg:
            raise SystemExit("Email is not set up yet - run setup_email.sh")
        send_email(cfg, *build_email(sample, test=True))
        print("Test email sent to", cfg["email_to"])
        return

    today = dt.date.today()
    try:
        deals = parse_deals(render_page(), today)
    except Exception as e:  # noqa: BLE001
        log("ERROR " + repr(e))
        if not args.quiet:
            notify("Juice Force One", "Couldn't check flyxo.com: {}".format(e))
        sys.exit(1)

    if not deals:
        log("ERROR no deals parsed (page layout may have changed)")
        if not args.quiet:
            notify("Juice Force One", "No deals found on flyxo.com - the page layout may have changed.")
        if args.open and DASHBOARD.exists():
            subprocess.run(["open", str(DASHBOARD)])
        sys.exit(1)

    deals = [d for d in deals if d["date"] >= today.isoformat()]
    deals.sort(key=lambda d: (d["date"], price_value(d)))

    from_toronto = [d for d in deals if is_toronto(d["from"])]
    to_toronto = [d for d in deals if is_toronto(d["to"]) and not is_toronto(d["from"])]
    to_caribbean = [d for d in from_toronto if in_region(d["to"], CARIBBEAN)]
    from_europe = [d for d in deals if in_region(d["from"], EUROPE)]

    state = {}
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text())
        except ValueError:
            state = {}
    seen = set(state.get("seen_ids", []))
    tracked = from_toronto + to_toronto + from_europe
    new_ids = {d["id"] for d in tracked if d["id"] not in seen} if seen else set()

    checked_at = dt.datetime.now().strftime("%a %d %b %Y, %H:%M")
    write_dashboard([
        ("Toronto → Caribbean", "Updated every morning." if SITE["on"] else
         "You get a notification (and email, if set up) every day these exist.", to_caribbean, True),
        ("Departing Toronto", "All empty legs leaving Toronto.", from_toronto, False),
        ("Arriving in Toronto", "All empty legs flying into Toronto, from anywhere.", to_toronto, False),
        ("Departing Europe", "Empty legs leaving a European city.", from_europe, False),
    ], new_ids, checked_at, len(deals))

    email_status = "no Caribbean deals"
    last_email = state.get("last_email_date")
    if to_caribbean and not args.quiet:
        if last_email == today.isoformat():
            email_status = "already emailed today"
        else:
            email_status = email_caribbean(to_caribbean)
            if email_status.startswith("emailed"):
                last_email = today.isoformat()

    STATE_FILE.write_text(json.dumps({
        "last_check": dt.datetime.now().isoformat(timespec="seconds"),
        "last_email_date": last_email,
        "seen_ids": sorted(seen | {d["id"] for d in tracked}),
        "toronto": from_toronto, "to_toronto": to_toronto, "toronto_caribbean": to_caribbean, "europe": from_europe,
    }, indent=1))

    log("ok: {} total, {} from Toronto, {} into Toronto, {} Toronto->Caribbean, {} from Europe, {} new; {}".format(
        len(deals), len(from_toronto), len(to_toronto), len(to_caribbean), len(from_europe), len(new_ids),
        email_status))

    if not args.quiet:
        if to_caribbean:
            first = to_caribbean[0]
            more = " (+{} more)".format(len(to_caribbean) - 1) if len(to_caribbean) > 1 else ""
            notify("✈️ Toronto → Caribbean empty leg",
                   "{} → {} on {} for {}{}".format(first["from"], first["to"], first["date"], first["price"], more),
                   "{} deal{} available today".format(len(to_caribbean), "" if len(to_caribbean) == 1 else "s"))
        elif new_ids:
            notify("Juice Force One", "{} new deal{} for Toronto/Europe. Open Juice Force One to see them.".format(
                len(new_ids), "" if len(new_ids) == 1 else "s"))

    print("{} deals | from Toronto: {} | into Toronto: {} | Toronto->Caribbean: {} | Europe: {} | new: {}".format(
        len(deals), len(from_toronto), len(to_toronto), len(to_caribbean), len(from_europe), len(new_ids)))
    print("Dashboard:", DASHBOARD)
    if args.open:
        subprocess.run(["open", str(DASHBOARD)])


if __name__ == "__main__":
    main()
