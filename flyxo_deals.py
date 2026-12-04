#!/usr/bin/env python3
"""
Juice Force One - private jet empty leg deals tracker.

- Loads https://flyxo.com/flight-deals/ in headless Google Chrome (the deals are
  rendered by JavaScript, so a plain download would see nothing).
- Downloads chartright.com, aslgroup.eu and globeair.com empty-leg pages (plain HTML).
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
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

URL = "https://flyxo.com/flight-deals/"
CHARTRIGHT_URL = "https://www.chartright.com/empty-legs/"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
REFRESH_HOURS = 3  # how often the Mac job and the website job run
NEW_HOURS = 24     # how long a newly listed deal stays marked NEW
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
    import unicodedata
    c = unicodedata.normalize("NFKD", city).encode("ascii", "ignore").decode("ascii")  # Zürich -> zurich
    c = c.strip().lower()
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


# Chartright gives ICAO airport codes, which are exact - use them when present.
TORONTO_ICAO = {"CYYZ", "CYTZ"}
HIGHLIGHT_ICAO = TORONTO_ICAO | {"EHAM"}
EUROPE_ICAO_PREFIXES = (
    "EB", "ED", "EE", "EF", "EG", "EH", "EI", "EK", "EL", "EN", "EP", "ES", "ET", "EV", "EY", "BI",
    "LA", "LB", "LC", "LD", "LE", "LF", "LG", "LH", "LI", "LJ", "LK", "LM", "LN", "LO", "LP", "LQ",
    "LR", "LS", "LU", "LW", "LX", "LY", "LZ", "UK", "UM",
    "GC")  # GC = Canary Islands (Spain)
EUROPE_TURKEY_ICAO = {"LTBA", "LTFM", "LTFJ"}  # Istanbul airports only
CARIBBEAN_ICAO_PREFIXES = (
    "MY", "MB", "MW", "MK", "MD", "MU", "MT", "TJ", "TN", "TF", "TQ", "TA", "TK", "TL", "TV", "TG",
    "TB", "TT", "TU", "TI", "TD", "TR")


def at(d, side, kind):
    """Is the deal's departure ('from') or arrival ('to') in Toronto/Europe/Caribbean/highlight?"""
    city, code = d[side], d.get(side + "_code", "").upper()
    if kind == "europe" and d.get("region") == "europe":
        return True  # operator flies only within Europe (GlobeAir)
    if d.get("region") == "europe" and kind in ("toronto", "caribbean"):
        return False
    if kind == "toronto":
        return code in TORONTO_ICAO if code else in_region(city, TORONTO)
    if kind == "europe":
        return (code.startswith(EUROPE_ICAO_PREFIXES) or code in EUROPE_TURKEY_ICAO) if code \
            else in_region(city, EUROPE)
    if kind == "caribbean":
        return code.startswith(CARIBBEAN_ICAO_PREFIXES) if code else in_region(city, CARIBBEAN)
    if kind == "highlight":
        return code in HIGHLIGHT_ICAO if code else in_region(city, HIGHLIGHT)
    raise ValueError(kind)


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
        amount, cur = parse_money(prices[0] if prices else "")
        deals.append({
            "source": "XO",
            "amount": amount, "currency": cur,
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


def parse_money(text):
    """'$4,000' -> (4000, 'USD'); '$26,800 CAD' -> (26800, 'CAD'); '€5,000' -> (5000, 'EUR')."""
    t = text.upper()
    digits = re.sub(r"[^\d]", "", t.split(".")[0])
    amount = int(digits) if digits else 0
    for code in ("CAD", "USD", "EUR", "GBP"):
        if code in t:
            return amount, code
    if "€" in t:
        return amount, "EUR"
    if "£" in t:
        return amount, "GBP"
    if "C$" in t or "CA$" in t:
        return amount, "CAD"
    return amount, "USD"  # FlyXO shows plain "$" = US dollars


def fetch_chartright():
    req = urllib.request.Request(CHARTRIGHT_URL, headers={"User-Agent": UA, "Accept-Language": "en-CA,en"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def describe_page(page):
    """Short summary of a page that had no deals, for the log (helps tell a block from a layout change)."""
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    flags = [w for w in ("captcha", "challenge", "access denied", "forbidden", "too many requests", "blocked",
                         "quick-quotes", "empty-legs", "no results", "no empty legs") if w in page.lower()]
    return "{} bytes, title {!r}, contains {}".format(
        len(page), html.unescape(title.group(1)).strip()[:80] if title else None, flags or "nothing notable")


ASL_URL = "https://www.aslgroup.eu/en/empty-legs"


def parse_asl(page):
    """ASL Group (Belgium) lists flights as <article class="plane"> cards: aircraft, 'City(ICAO) -> City(ICAO)',
    date (DD-MM-YYYY), departure time and seats. ASL shows no prices ("Contact us")."""
    deals = []
    for block in page.split('<article class="plane">')[1:]:
        block = block.split("</article>")[0]

        def g(pat):
            m = re.search(pat, block, re.S)
            return re.sub(r"\s+", " ", html.unescape(m.group(1))).strip() if m else ""
        head = g(r'class="leading-headline plane-headline">(.*?)</div>')
        head = re.sub(r"(\s*->\s*)+", " -> ", re.sub(r"<[^>]+>", " -> ", head))
        m = re.match(r"\s*(.+?)\s*\(([A-Z0-9]{4})\)\s*->\s*(.+?)\s*\(([A-Z0-9]{4})\)", head)
        specs = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", x)).strip()
                 for x in re.findall(r'<li class="plane-spec-item[^"]*">(.*?)</li>', block, re.S)]
        date = next((x for x in specs if re.fullmatch(r"\d{2}-\d{2}-\d{4}", x)), "")
        if not m or not date:
            continue
        try:
            iso = dt.datetime.strptime(date, "%d-%m-%Y").date().isoformat()
        except ValueError:
            continue
        seats = next((re.search(r"\d+", x).group(0) for x in specs if "passenger" in x.lower() and re.search(r"\d+", x)), "")
        dep = next((x for x in specs if re.fullmatch(r"\d{1,2}:\d{2}", x)), "")
        link = g(r'href="(https://www\.aslgroup\.eu/[^"]*/request/[^"]*)"')
        rid = re.search(r"/request/(\d+)", link)
        deals.append({
            "source": "ASL",
            "id": "asl-" + (rid.group(1) if rid else "{}-{}-{}".format(iso, m.group(2), m.group(4))),
            "url": link or ASL_URL,
            "date": iso, "time": dep,
            "from": m.group(1).strip(), "from_code": m.group(2),
            "to": m.group(3).strip(), "to_code": m.group(4),
            "price": "Price on request", "amount": 0, "currency": "EUR",
            "aircraft": g(r'<span class="plane-name">([^<]*)</span>'), "category": "",
            "seats": seats, "type": "Empty leg",
        })
    return deals


def asl_deals():
    """ASL spreads its list over a few pages (/en/empty-legs, /en/empty-legs/2, ...)."""
    deals, seen = [], set()
    for n in range(1, 11):
        url = ASL_URL if n == 1 else "{}/{}".format(ASL_URL, n)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                page = r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if n > 1 and e.code == 404:
                break
            raise
        got = [d for d in parse_asl(page) if d["id"] not in seen]
        if not got:
            if n == 1:
                raise RuntimeError("no deals in page: " + describe_page(page))
            break
        seen.update(d["id"] for d in got)
        deals += got
        time.sleep(1)  # be gentle between pages
    return deals


GLOBEAIR_URL = "https://www.globeair.com/empty-leg-flights"


def parse_globeair(page):
    """GlobeAir (Austria, Citation Mustangs, up to 4 passengers) lists 'City (IATA) -> City (IATA)', date,
    times, the normal price and the empty-leg price ('Book for EUR 1,390')."""
    deals = []
    for cap, data in re.findall(r'<h3 class="caption">(.*?)</h3>.*?<p\s+class="flightdata">(.*?)</p>', page, re.S):
        lm = re.search(r'href="(https://fly\.globeair\.com/el/[^"]+)"', data)
        link = lm.group(1) if lm else ""
        cap = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", cap))).strip()
        m = re.match(r"(.+?)\s*\(([A-Z]{3})\)\s*→\s*(.+?)\s*\(([A-Z]{3})\)", cap)
        bits = [x.strip() for x in re.sub(r"<[^>]+>", "|", html.unescape(data)).split("|") if x.strip()]
        if not m or not bits:
            continue
        try:
            date = dt.datetime.strptime(bits[0], "%B %d, %Y").date().isoformat()
        except ValueError:
            continue
        dep = ""
        tm = re.match(r"(\d{1,2}:\d{2}\s*[AP]M)", bits[1] if len(bits) > 1 else "")
        if tm:
            dep = dt.datetime.strptime(tm.group(1).replace(" ", ""), "%I:%M%p").strftime("%H:%M")
        book = next((b for b in bits if b.lower().startswith("book for")), "")
        normal = next((b for b in bits if re.fullmatch(r"[€$£][\d,.]+", b)), "")
        off = next((b for b in bits if re.fullmatch(r"\(–?-?\d+%\)", b)), "")
        price = book.replace("Book for", "").strip()
        amount, cur = parse_money(price)
        eid = re.search(r"/el/([0-9a-f]+)", link or "")
        deals.append({
            "source": "GlobeAir", "region": "europe",
            "id": "ga-" + (eid.group(1) if eid else "{}-{}-{}".format(date, m.group(2), m.group(4))),
            "url": link or GLOBEAIR_URL,
            "date": date, "time": dep,
            "from": m.group(1).strip(), "from_iata": m.group(2),
            "to": m.group(3).strip(), "to_iata": m.group(4),
            "price": price or "Price on request", "amount": amount, "currency": cur if amount else "EUR",
            "aircraft": "", "category": ("normally {} {}".format(normal, off.replace("–", "-")).strip() if normal else ""),
            "seats": "4", "type": "Empty leg",
        })
    return deals


def globeair_deals():
    req = urllib.request.Request(GLOBEAIR_URL, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=60) as r:
        page = r.read().decode("utf-8", "replace")
    deals = parse_globeair(page)
    if not deals:
        raise RuntimeError("no deals in page: " + describe_page(page))
    return deals


def chartright_deals():
    page = fetch_chartright()
    deals = parse_chartright(page)
    if not deals:
        raise RuntimeError("no deals in page: " + describe_page(page))
    return deals


def parse_chartright(page):
    deals = []
    for block in page.split('<div class="quick-quotes"')[1:]:
        def g(pat):
            m = re.search(pat, block, re.S)
            return re.sub(r"\s+", " ", html.unescape(m.group(1))).strip() if m else ""
        frm, to = g(r'class="airportFrom_city">([^<]*)<'), g(r'class="airportTo_city">([^<]*)<')
        price = g(r'class="price-trip-price">([^<]*)<')
        try:
            date = dt.datetime.strptime(g(r'class="date">\s*Departure\s*([^<]*)<'), "%B %d, %Y").date().isoformat()
        except ValueError:
            continue
        if not frm or not to:
            continue
        amount, cur = parse_money(price)
        deals.append({
            "source": "Chartright",
            "id": "cr-" + g(r'data-id="([^"]+)"'),
            "url": CHARTRIGHT_URL,
            "date": date,
            "from": frm, "from_code": g(r'class="airportFrom">([^<]*)<'),
            "to": to, "to_code": g(r'class="airportTo">([^<]*)<'),
            "price": price, "amount": amount, "currency": cur,
            "aircraft": g(r'class="title">([^<]*)<'), "category": g(r'class="type">([^<]*)<'),
            "seats": g(r'<strong>(\d+)</strong>\s*Passengers'),
            "type": "Empty leg",
        })
    return deals


# ---- exchange rates (European Central Bank via frankfurter.app), per 1 USD
FX_FALLBACK = {"USD": 1.0, "CAD": 1.38, "EUR": 0.92, "GBP": 0.79}


def get_rates(previous=None):
    try:
        req = urllib.request.Request("https://api.frankfurter.app/latest?from=USD&to=CAD,EUR,GBP",
                                     headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.load(r)
        rates = {"USD": 1.0}
        rates.update({k: float(v) for k, v in data["rates"].items()})
        return rates, data.get("date", "")
    except Exception:  # noqa: BLE001
        if previous and previous.get("rates"):
            return previous["rates"], previous.get("date", "") + " (cached)"
        return dict(FX_FALLBACK), "approximate"


RATES = dict(FX_FALLBACK)


def usd(d):
    return d.get("amount", 0) / RATES.get(d.get("currency", "USD"), 1.0)


def price_phrase(d):
    """'for $19,400 CAD', or '(price on request)' when the operator shows no price (ASL)."""
    return "for " + d["price"] if d.get("amount") else "(price on request)"


def price_value(d):
    v = usd(d)
    return v if v else 10**9


# ---------------------------------------------------------------- outputs

ALERTS_APP = DATA_DIR / "Juice Force One Alerts.app"


def notify(title, message, subtitle=""):
    """Post a notification through the "Juice Force One Alerts" helper so it shows as Juice Force One
    and a click opens the app. Falls back to a plain macOS notification if the helper is missing."""
    if ALERTS_APP.exists():
        try:
            clean = [re.sub(r"\s+", " ", x).strip() for x in (title, subtitle, message)]
            (DATA_DIR / "pending-notification.txt").write_text("\n".join(clean), encoding="utf-8")
            r = subprocess.run(["open", "-g", "-j", str(ALERTS_APP)], capture_output=True, timeout=30)
            if r.returncode == 0:
                return
            log("alerts helper didn't start (code {}), using fallback".format(r.returncode))
        except Exception as e:  # noqa: BLE001
            log("alerts helper failed: {!r}, using fallback".format(e))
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
    lines = ["{}  {} → {}  {}  ({})\n  {}".format(fmt_date(d["date"]), d["from"], d["to"], d["price"],
                                                 d.get("source", "XO"), d["url"])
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
        badge = '<span class="new">NEW</span>' if deal_key(d) in new_ids else ""

        def city(side):
            esc = html.escape(d[side])
            return '<b class="hl-city">{}</b>'.format(esc) if at(d, side, "highlight") else esc

        hl = at(d, "from", "highlight") or at(d, "to", "highlight")
        extra = " · ".join(x for x in (d.get("aircraft", ""), d.get("category", ""),
                                       ("departs " + d["time"]) if d.get("time") else "",
                                       (d["seats"] + " seats") if d.get("seats") else "") if x)
        sub = '<span class="sub">{}</span>'.format(html.escape(extra)) if extra else ""
        rows.append(
            '<a class="deal{cls}" href="{url}" target="_blank"><span class="date">{date}</span>'
            '<span class="route"><span class="leg">{f} <span class="arrow">→</span> {t}</span>{sub}</span>{badge}'
            '<span class="src src-{srck}">{src}</span>'
            '<span class="price" data-amt="{amt}" data-cur="{cur}" data-orig="{orig}">{price}</span></a>'.format(
                cls=" hl" if hl else "", url=html.escape(d["url"]), date=html.escape(nice), f=city("from"),
                t=city("to"), sub=sub, badge=badge, src=html.escape(d.get("source", "XO")),
                srck=re.sub(r"[^a-z]", "", d.get("source", "xo").lower()),
                amt=d.get("amount", 0), cur=d.get("currency", "USD"), orig=html.escape(d["price"]),
                price=html.escape(d["price"])))
    return "\n".join(rows)


def write_dashboard(groups, new_ids, info):
    """info: checked_iso / next_iso (UTC; the page shows them in the viewer's time zone), counts, warnings, rates."""
    sections, stats = [], []
    for title, note, deals, accent in groups:
        sections.append(
            '<section class="panel{cls}"><header><h2>{t}</h2><span class="count">{n}</span></header>'
            '<p class="note">{note}</p><div class="list">{rows}</div></section>'.format(
                cls=" accent" if accent else "", t=html.escape(title), n=len(deals),
                note=html.escape(note), rows=card_rows(deals, new_ids)))
        stats.append('<div class="stat{cls}"><b>{n}</b><span>{t}</span></div>'.format(
            cls=" accent" if accent else "", n=len(deals), t=html.escape(title)))
    sources = " + ".join("{} {}".format(n, html.escape(src)) for src, n in info["counts"].items())
    # [[iso]] in a warning becomes a <time> the page shows in the viewer's own time zone
    warn = "".join('<p class="warn">{}</p>'.format(re.sub(
        r"\[\[([^\]]+)\]\]", lambda m: '<time class="t" datetime="{0}">{0}</time>'.format(m.group(1)),
        html.escape(w))) for w in info["warnings"])
    rates_json = json.dumps({"rates": info["rates"], "date": info["rates_date"]})
    # Artwork sits next to the page (install.sh / --site copy it there); skip it if missing.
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
.bar{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px;margin:18px 0 0;padding:10px 12px;border-radius:16px;
background:var(--glass);border:1px solid var(--glass-edge);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px)}
.seg{display:inline-flex;background:rgba(255,255,255,.06);border-radius:10px;padding:3px}
.seg button{all:unset;cursor:pointer;font-size:13px;font-weight:650;letter-spacing:.04em;padding:6px 12px;border-radius:8px;color:var(--muted)}
.seg button[aria-pressed=true]{background:var(--ink);color:#0b0f1a}
.seg button:focus-visible,.refresh:focus-visible{outline:2px solid var(--gold);outline-offset:2px}
.refresh{all:unset;cursor:pointer;display:inline-flex;align-items:center;gap:8px;font-size:13px;font-weight:650;
padding:7px 14px;border-radius:10px;background:linear-gradient(180deg,#f0d38c,#d7a948);color:#1b1404;box-shadow:0 6px 18px rgba(215,169,72,.25)}
.refresh:hover{filter:brightness(1.06)}
.refresh svg{width:15px;height:15px}
.refresh.busy svg{animation:spin .9s linear infinite}.refresh.busy{opacity:.85;cursor:progress}
@keyframes spin{to{transform:rotate(360deg)}}
.status{font-size:12px;color:var(--muted);flex:1;min-width:180px;text-align:right}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:14px 0 26px}
.stat{background:var(--glass);border:1px solid var(--glass-edge);border-radius:16px;padding:14px 16px;
-webkit-backdrop-filter:blur(18px) saturate(140%);backdrop-filter:blur(18px) saturate(140%)}
.stat b{display:block;font-size:28px;font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.stat span{font-size:12px;color:var(--muted)}
.stat.accent b{color:var(--aqua)}
.warn{margin:0 0 14px;padding:10px 14px;border-radius:12px;background:rgba(255,159,107,.12);border:1px solid rgba(255,159,107,.35);font-size:13px}
.panel{background:var(--glass);border:1px solid var(--glass-edge);border-radius:20px;padding:20px 22px 8px;margin-bottom:22px;
-webkit-backdrop-filter:blur(22px) saturate(140%);backdrop-filter:blur(22px) saturate(140%);box-shadow:0 18px 50px rgba(0,0,0,.35)}
.panel header{display:flex;align-items:center;gap:10px}
h2{font-size:18px;margin:0;font-weight:650;letter-spacing:.01em}
.count{font-size:12px;font-weight:700;color:#0b0f1a;background:var(--ink);border-radius:999px;padding:1px 9px;opacity:.85}
.panel.accent{border-color:rgba(95,224,208,.45);background:linear-gradient(135deg,rgba(95,224,208,.14),rgba(12,16,28,.6) 55%);
box-shadow:0 0 0 1px rgba(95,224,208,.15),0 18px 60px rgba(30,180,170,.18)}
.panel.accent .count{background:var(--aqua)}
.note{color:var(--faint);margin:4px 0 10px;font-size:13px}
.deal{display:flex;gap:14px;align-items:center;padding:12px 10px;margin:0 -10px;border-top:1px solid var(--line);
color:inherit;text-decoration:none;border-radius:10px;transition:background .15s}
.deal:hover{background:rgba(255,255,255,.06)}
.deal.hl{background:linear-gradient(90deg,var(--gold-bg),rgba(232,194,106,.03));box-shadow:inset 3px 0 0 var(--gold);border-top-color:transparent}
.deal.hl:hover{background:linear-gradient(90deg,rgba(232,194,106,.2),rgba(232,194,106,.05))}
.hl-city{color:var(--gold);font-weight:650}
.date{width:96px;flex:none;color:var(--muted);font-variant-numeric:tabular-nums;font-size:14px}
.route{flex:1;min-width:0;display:flex;flex-direction:column}.arrow{color:var(--faint);margin:0 4px}
.sub{font-size:12px;color:var(--faint);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.src{flex:none;font-size:10px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;padding:2px 7px;border-radius:6px;
color:var(--muted);border:1px solid rgba(255,255,255,.14)}
.src-chartright{color:#9fd3ff;border-color:rgba(159,211,255,.35)}
.src-asl{color:#ffb4b4;border-color:rgba(255,140,140,.4)}
.src-globeair{color:#b8f0b0;border-color:rgba(150,230,140,.4)}
.price[data-amt="0"]{font-weight:500;color:var(--muted);font-size:13px}
.price{flex:none;min-width:96px;text-align:right;font-weight:700;font-variant-numeric:tabular-nums;letter-spacing:.01em}
.price.conv:before{content:"≈ ";color:var(--faint);font-weight:500}
.new{font-size:10px;font-weight:800;color:#1a0d05;background:var(--new);border-radius:6px;padding:2px 6px;letter-spacing:.08em}
.empty{color:var(--faint);padding:6px 0 14px;margin:0;font-style:italic}
.legend{display:inline-flex;align-items:center;gap:6px;color:var(--muted)}
.swatch{width:10px;height:10px;border-radius:3px;background:var(--gold)}
footer{color:var(--faint);font-size:12px;text-align:center;margin-top:30px;line-height:1.7}
footer a{color:var(--muted)}
@media (max-width:640px){main{padding:20px 14px 56px}h1{font-size:clamp(26px,8.4vw,38px);letter-spacing:.03em;line-height:1.05}
.hero-inner{padding:20px}.eyebrow{font-size:10px}.meta{font-size:12px}.stats{grid-template-columns:repeat(2,1fr);gap:10px}
.stat{padding:12px}.stat b{font-size:24px}.panel{padding:16px 16px 6px}.hero{aspect-ratio:auto;min-height:340px}.deal{gap:10px}
.src{display:none}.price{min-width:0}.status{text-align:left;min-width:100%}
.deal{flex-wrap:wrap;row-gap:2px}.date{flex-basis:100%;width:auto;font-size:12px}.leg{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
</style></head><body><main>
<div class="hero"><div class="hero-inner">
<div class="eyebrow">Private jet empty legs</div>
<h1>Juice Force One</h1>
<p class="meta"><span class="legend"><span class="swatch"></span>Toronto &amp; Amsterdam</span> highlighted</p>
</div></div>
<div class="bar">
<div class="seg" role="group" aria-label="Currency">
<button type="button" data-c="CAD">CAD</button><button type="button" data-c="USD">USD</button><button type="button" data-c="EUR">EUR</button>
</div>
<button type="button" class="refresh" id="refresh"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg><span>Refresh</span></button>
<span class="status" id="status"></span>
</div>
<div id="content" data-checked="@@CHECKEDISO@@" data-next="@@NEXTISO@@"@@APPROX@@>
<script type="application/json" id="fx">@@RATES@@</script>
<div class="stats">@@STATS@@</div>
@@WARN@@
@@SECTIONS@@
<footer>@@SOURCES@@ deals from <a href="https://flyxo.com/flight-deals/">flyxo.com</a>,
<a href="https://www.chartright.com/empty-legs/">chartright.com</a>,
<a href="https://www.aslgroup.eu/en/empty-legs">aslgroup.eu</a> and
<a href="https://www.globeair.com/empty-leg-flights">globeair.com</a> · checked automatically every @@HOURS@@ hours@@FOOTNOTE@@<br>
Converted prices (≈) use European Central Bank rates from @@RATESDATE@@.</footer>
</div>
</main>
<script>
(function () {
  // Every European country defaults to EUR (closest of the three, even where the euro isn't used).
  var EUROPE = ("AD AL AT BA BE BG BY CH CY CZ DE DK EE ES FI FO FR GB GI GR HR HU IE IM IS IT JE GG LI LT LU LV " +
                "MC MD ME MK MT NL NO PL PT RO RS SE SI SK SM UA VA XK").split(" ");
  var KEY = "jfo-currency-v2";  // v2: ignores choices saved by the first version of the page
  var content = document.getElementById("content"), statusEl = document.getElementById("status");
  var btn = document.getElementById("refresh"), cur = "USD", chosen = false;
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }
  function fx() { try { return JSON.parse(document.getElementById("fx").textContent).rates; } catch (e) { return {USD: 1}; } }
  function fmt(v, c) { var n = Math.round(v).toLocaleString("en-US"); return c === "EUR" ? "€" + n : (c === "CAD" ? "C$" + n : "US$" + n); }
  function apply() {
    var r = fx();
    document.querySelectorAll(".seg button").forEach(function (b) { b.setAttribute("aria-pressed", b.dataset.c === cur); });
    document.querySelectorAll(".price[data-amt]").forEach(function (el) {
      var a = +el.dataset.amt, c = el.dataset.cur;
      if (!a || !r[c] || !r[cur]) { el.textContent = el.dataset.orig; el.classList.remove("conv"); return; }
      el.textContent = fmt(a / r[c] * r[cur], cur);
      el.classList.toggle("conv", c !== cur);
      el.title = c !== cur ? "Listed as " + el.dataset.orig : "";
    });
  }
  function setCur(c, manual) { cur = c; if (manual) { chosen = true; store(KEY, c); } apply(); }
  function guessFromZone(z) {
    if (!z) { try { z = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { z = ""; } }
    if (/^Europe\//.test(z)) return "EUR";
    if (/^America\/(Toronto|Montreal|Vancouver|Edmonton|Winnipeg|Halifax|Regina|St_Johns|Moncton|Whitehorse|Yellowknife|Iqaluit|Glace_Bay|Goose_Bay|Swift_Current|Dawson_Creek|Creston|Fort_Nelson|Rankin_Inlet|Resolute|Cambridge_Bay|Inuvik|Atikokan|Nipigon|Thunder_Bay|Rainy_River)$/.test(z)) return "CAD";
    return "USD";
  }
  function fromCountry(cc) {
    cc = (cc || "").trim().toUpperCase();
    if (!/^[A-Z]{2}$/.test(cc)) return null;
    return cc === "CA" ? "CAD" : (EUROPE.indexOf(cc) >= 0 ? "EUR" : "USD");
  }
  function code(t) { t = String(t || "").trim().toUpperCase(); if (!/^[A-Z]{2}$/.test(t)) throw new Error("bad"); return t; }
  function timeout(ms) { return new Promise(function (_, rej) { setTimeout(function () { rej(new Error("timeout")); }, ms); }); }
  // ---- where the visitor is (from their IP): country -> currency, time zone -> times on the page
  var zone = "";  // IANA time zone from the IP lookup; "" = use the device's own setting
  function geo() {
    var c = null; try { c = JSON.parse(sessionStorage.getItem("jfo-geo-v3") || "null"); } catch (e) {}
    if (c && (c.cc || c.tz)) return Promise.resolve(c);
    // Tried in order (all free, no key, browser-friendly): ipwho.is gives country + time zone, ipapi.is the time zone,
    // Cloudflare's trace gives the country only (the time zone then comes from the device).
    var sources = [
      function () { return fetch("https://ipwho.is/?fields=country_code,timezone").then(function (r) { return r.json(); })
                      .then(function (j) { return {cc: code(j.country_code), tz: (j.timezone && j.timezone.id) || ""}; }); },
      function () { return fetch("https://api.ipapi.is/").then(function (r) { return r.json(); })
                      .then(function (j) { if (!okZone(j.timezone)) throw new Error("bad"); return {cc: "", tz: j.timezone}; }); },
      function () { return fetch("https://www.cloudflare.com/cdn-cgi/trace").then(function (r) { return r.text(); })
                      .then(function (t) { var m = /^loc=([A-Z]{2})$/m.exec(t); return {cc: code(m && m[1]), tz: ""}; }); }
    ];
    var chain = Promise.reject();
    sources.forEach(function (src) { chain = chain.catch(function () { return Promise.race([src(), timeout(3500)]); }); });
    return chain
      .then(function (g) { try { sessionStorage.setItem("jfo-geo-v3", JSON.stringify(g)); } catch (e) {} return g; });
  }
  function okZone(z) { if (!z) return false; try { new Intl.DateTimeFormat("en", {timeZone: z}); return true; } catch (e) { return false; } }

  // Default currency: the visitor's own choice, else their country (from IP), else their device's time zone.
  var saved = store(KEY);
  if (saved) { chosen = true; setCur(saved); } else { setCur(guessFromZone()); }
  geo().then(function (g) {
    if (g.tz && okZone(g.tz)) { zone = g.tz; showStatus(); }
    var c = fromCountry(g.cc) || (g.tz ? guessFromZone(g.tz) : null); if (c && !chosen) setCur(c);
  }).catch(function () {});
  document.querySelectorAll(".seg button").forEach(function (b) { b.addEventListener("click", function () { setCur(b.dataset.c, true); }); });

  // ---- times
  // English date style that knows the local zone names: Americas -> en-CA/en-US (EST, PST), else en-GB (GMT, CET).
  function locale() {
    var z = zone; if (!z) { try { z = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch (e) { z = ""; } }
    if (/^America\//.test(z)) return guessFromZone(z) === "CAD" ? "en-CA" : "en-US";
    return "en-GB";
  }
  function when(iso, withDay) {
    var d = new Date(iso); if (isNaN(d)) return "";
    var o = {hour: "numeric", minute: "2-digit", timeZoneName: "short"};
    if (withDay) { o.weekday = "short"; o.day = "numeric"; o.month = "short"; }
    if (zone) o.timeZone = zone;
    return d.toLocaleString(locale(), o);
  }
  function span(ms) {
    var m = Math.round(Math.abs(ms) / 60000), h = Math.floor(m / 60);
    return m < 1 ? "under a minute" : (h ? h + " h" + (m % 60 ? " " + (m % 60) + " min" : "") : m + " min");
  }
  var lastRefresh = null, note = "";
  function showStatus() {
    var d = content.dataset, now = Date.now(), parts = [];
    var age = now - new Date(d.checked);
    parts.push("Deals checked " + when(d.checked, true) + (isNaN(age) ? "" : " (" + (age < 60000 ? "just now" : span(age) + " ago") + ")"));
    if (d.next) {
      var left = new Date(d.next) - now;
      parts.push(left > 0 ? "next check " + (d.approx ? "around " : "at ") + when(d.next) + " (in " + span(left) + ")"
                          : "next check is due any minute");
    }
    if (lastRefresh) parts.push("you refreshed at " + when(lastRefresh.toISOString()));
    statusEl.textContent = (note ? note + " · " : "") + parts.join(" · ");
    content.querySelectorAll("time.t").forEach(function (t) { t.textContent = when(t.getAttribute("datetime"), true); });
  }
  showStatus();
  setInterval(showStatus, 30000);  // keep "x min ago" current

  var native = window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.jfo;
  function busy(on) { btn.classList.toggle("busy", on); btn.querySelector("span").textContent = on ? "Checking…" : "Refresh"; }
  function reload(quiet) {
    // In the Mac app: re-check both sites right now (the app reloads this page when done).
    if (native) { busy(true); statusEl.textContent = "Checking flyxo.com, chartright.com, aslgroup.eu and globeair.com…"; native.postMessage("refresh"); return; }
    // On the website: pull in the newest published check (the site re-checks every few hours).
    if (!quiet) { busy(true); statusEl.textContent = "Looking for newer deals…"; }
    var before = content.dataset.checked;
    return fetch(location.pathname + "?t=" + Date.now(), {cache: "no-store"})
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.text(); })
      .then(function (txt) {
        var doc = new DOMParser().parseFromString(txt, "text/html"), fresh = doc.getElementById("content");
        if (!fresh) throw new Error("bad page");
        var changed = fresh.dataset.checked !== before;
        content.replaceWith(fresh); content = fresh; apply();
        if (!quiet) { lastRefresh = new Date(); note = changed ? "✓ Newer deals loaded" : "✓ You already have the newest deals"; }
        else if (changed) { note = "✓ Newer deals loaded"; }
        showStatus();
      })
      .catch(function () { if (!quiet) { note = "Couldn't reach the site - check your connection"; showStatus(); } })
      .then(function () { busy(false); });
  }
  btn.addEventListener("click", function () { reload(false); });
  if (!native) {
    setInterval(function () { if (!document.hidden) reload(true); }, 15 * 60 * 1000);
    document.addEventListener("visibilitychange", function () { if (!document.hidden) reload(true); });
  }
})();
</script>
</body></html>"""
    if SITE["on"]:
        base = SITE["url"]
        desc = "{} Toronto & European private jet empty legs from XO and Chartright, updated every {} hours.".format(
            sum(len(g[2]) for g in groups), REFRESH_HOURS)
        head = ('<meta name="description" content="{d}">'
                '<meta property="og:title" content="Juice Force One">'
                '<meta property="og:description" content="{d}">'
                '<meta property="og:type" content="website">'
                '<meta property="og:image" content="{b}hero.jpg">'
                '<meta name="twitter:card" content="summary_large_image">'
                '<link rel="icon" type="image/png" href="icon.png">'
                '<link rel="apple-touch-icon" href="icon.png">'
                '<meta name="theme-color" content="#05070d">').format(d=html.escape(desc), b=html.escape(base))
        foot = ""
    else:
        head, foot = "", ""
    page = (page.replace("@@HEADEXTRA@@", head).replace("@@FOOTNOTE@@", foot)
            .replace("@@BG@@", 'url("bg.jpg") center 42%/cover no-repeat,' if has_bg else "")
            .replace("@@HERO@@", 'url("hero.jpg")' if has_hero else "")
            .replace("@@CHECKEDISO@@", html.escape(info["checked_iso"]))
            .replace("@@NEXTISO@@", html.escape(info["next_iso"]))
            .replace("@@APPROX@@", ' data-approx="1"' if SITE["on"] else "")
            .replace("@@RATES@@", rates_json.replace("</", "<\\/"))
            .replace("@@RATESDATE@@", html.escape(info["rates_date"] or "today"))
            .replace("@@HOURS@@", str(REFRESH_HOURS))
            .replace("@@SOURCES@@", sources).replace("@@WARN@@", warn)
            .replace("@@STATS@@", "".join(stats)).replace("@@SECTIONS@@", "\n".join(sections)))
    DASHBOARD.write_text(page, encoding="utf-8")


def log(msg):
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write("[{}] {}\n".format(stamp, msg))


# ---- "first seen" times for the NEW tag
SITE_STATE_URL = "https://juiceforceone.github.io/juice-force-one/state.json"
OLD = "2000-01-01T00:00:00+00:00"            # placeholder: "already known, not new"
OLD_DT = dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)


KEY_VERSION = 2  # v2: XO flights are identified by date + route (XO re-issues its deal numbers)


def deal_key(d):
    """Stable identity of a flight. Chartright's ids are stable; XO gives the same flight a new
    deal number when it re-posts it, so XO flights are identified by date + route instead."""
    if d.get("source") == "Chartright":
        return d["id"]
    if d.get("source") == "ASL":
        return "asl:{}:{}:{}:{}".format(d["date"], d.get("from_code", ""), d.get("to_code", ""), d.get("time", ""))
    if d.get("source") == "GlobeAir":
        return "ga:{}:{}:{}:{}".format(d["date"], d.get("from_iata", ""), d.get("to_iata", ""), d.get("time", ""))
    return "xo:{}:{}:{}".format(d["date"], norm(d["from"]), norm(d["to"]))


def key_source(key):
    if key.startswith("cr-"):
        return "Chartright"
    return "ASL" if key.startswith("asl:") else ("GlobeAir" if key.startswith("ga:") else "XO")


def to_utc(text, naive_zone=None):
    """ISO time -> aware UTC datetime. Times without a zone are local (or naive_zone if given)."""
    try:
        d = dt.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    if d.tzinfo is None:
        if d.year == 2000:
            return OLD_DT
        d = d.replace(tzinfo=naive_zone) if naive_zone else d.astimezone()
    return d.astimezone(dt.timezone.utc)


def fetch_site_first_seen():
    """The website's record of when each flight first appeared (empty if unreachable)."""
    try:
        from zoneinfo import ZoneInfo
        toronto = ZoneInfo("America/Toronto")  # older website records were written in Toronto time
    except Exception:  # noqa: BLE001
        toronto = None
    try:
        req = urllib.request.Request(SITE_STATE_URL + "?t=" + str(int(time.time())), headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            data = json.load(r).get("first_seen", {})
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for i, t in data.items():
        u = to_utc(t, toronto)
        if u:
            out[i] = u
    return out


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
    state = {}
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text())
        except ValueError:
            state = {}

    # --- collect from every source; one source failing doesn't stop the others.
    # A failed source is retried once after 30 s (e.g. the Mac just woke up), and if it still
    # fails we keep showing its deals from the last successful check (up to 2 days old).
    deals, warnings, counts, errors = [], [], {}, []
    last_good = state.get("last_good", {})
    for name, fetch in (("XO", lambda: parse_deals(render_page(), today)),
                        ("Chartright", chartright_deals),
                        ("ASL", asl_deals),
                        ("GlobeAir", globeair_deals)):
        got, err = [], ""
        for attempt in range(2):
            try:
                got = fetch()
                err = "" if got else "no deals found (the page layout may have changed)"
            except Exception as e:  # noqa: BLE001
                got, err = [], repr(e)
            if not err:
                break
            if attempt == 0:
                time.sleep(30)
        if err:
            errors.append("{}: {}".format(name, err))
            prev = last_good.get(name) or {}
            try:
                age = dt.datetime.now() - dt.datetime.fromisoformat(prev.get("at", ""))
            except ValueError:
                age = None
            if prev.get("deals") and age is not None and age < dt.timedelta(days=2):
                got = prev["deals"]
                at_utc = dt.datetime.fromisoformat(prev["at"]).astimezone(dt.timezone.utc).isoformat(timespec="seconds")
                warnings.append("{} didn't respond at the last check - its deals below are from [[{}]].".format(
                    name, at_utc))
            else:
                warnings.append("{} couldn't be checked this time - showing the other source only.".format(name))
        else:
            last_good[name] = {"at": dt.datetime.now().isoformat(timespec="seconds"), "deals": got}
        counts[name] = len(got)
        deals += got

    if not deals:
        log("ERROR " + "; ".join(errors))
        if not args.quiet:
            notify("Juice Force One", "Couldn't check the deal sites: " + "; ".join(errors))
        if args.open and DASHBOARD.exists():
            subprocess.run(["open", str(DASHBOARD)])
        sys.exit(1)

    global RATES
    RATES, rates_date = get_rates(state.get("fx"))

    deals = [d for d in deals if d["date"] >= today.isoformat()]
    deals.sort(key=lambda d: (d["date"], price_value(d)))

    from_toronto = [d for d in deals if at(d, "from", "toronto")]
    to_toronto = [d for d in deals if at(d, "to", "toronto") and not at(d, "from", "toronto")]
    to_caribbean = [d for d in from_toronto if at(d, "to", "caribbean")]
    from_europe = [d for d in deals if at(d, "from", "europe")]

    # --- "NEW": a deal stays new for NEW_HOURS after it first appeared (not just for one check).
    # Times are kept in UTC. The Mac app also reads the website's record so both tag the same flights.
    now = dt.datetime.now()
    now_utc = dt.datetime.now(dt.timezone.utc)
    seen = set(state.get("seen_ids", []))
    raw = state.get("first_seen")
    if state.get("key_version") != KEY_VERSION:
        # older records used XO's changing deal numbers: start fresh without alerting about everything
        raw, seen = {}, set()
    first_seen = {i: to_utc(t) or OLD_DT for i, t in raw.items()}
    had_history = bool(first_seen) or bool(seen)
    tracked = []
    for d in from_toronto + to_toronto + from_europe:
        if deal_key(d) not in {deal_key(t) for t in tracked}:
            tracked.append(d)
    just_found = []  # first time this computer saw it, on this check (used for the notification)
    known_sources = {key_source(k) for k in first_seen}
    for d in tracked:
        if deal_key(d) not in first_seen:
            # flights already listed when a source is first added are not "new"
            fresh = had_history and d.get("source", "XO") in known_sources
            first_seen[deal_key(d)] = now_utc if fresh else OLD_DT
            if fresh:
                just_found.append(d)
    if not SITE["on"]:
        for i, t in fetch_site_first_seen().items():
            mine = first_seen.get(i)
            # use the website's time when ours is unknown/placeholder, otherwise the earlier of the two
            if mine is None or mine == OLD_DT or (t != OLD_DT and t < mine):
                first_seen[i] = t
    cutoff = now_utc - dt.timedelta(hours=NEW_HOURS)
    new_ids = {deal_key(d) for d in tracked if first_seen.get(deal_key(d), OLD_DT) >= cutoff}
    # forget deals gone for a long time (keeps the state file small)
    keep_after = now_utc - dt.timedelta(days=60)
    current = {deal_key(d) for d in tracked}
    first_seen = {i: t.isoformat(timespec="seconds") for i, t in first_seen.items()
                  if i in current or t >= keep_after}

    # Next automatic check: GitHub's schedule runs on the UTC clock, the Mac's on local time.
    ref = dt.datetime.now(dt.timezone.utc) if SITE["on"] else now.astimezone()
    b = ref.replace(minute=0, second=0, microsecond=0)
    nxt = b + dt.timedelta(hours=REFRESH_HOURS - ref.hour % REFRESH_HOURS)
    every = "Checked every {} hours.".format(REFRESH_HOURS)
    write_dashboard([
        ("Toronto → Caribbean", every if SITE["on"] else
         "You get a notification (and email, if set up) every day these exist.", to_caribbean, True),
        ("Departing Toronto", "All empty legs leaving Toronto.", from_toronto, False),
        ("Arriving in Toronto", "All empty legs flying into Toronto, from anywhere.", to_toronto, False),
        ("Departing Europe", "Empty legs leaving a European city.", from_europe, False),
    ], new_ids, {
        "checked_iso": now.astimezone(dt.timezone.utc).isoformat(timespec="seconds"),
        "next_iso": nxt.astimezone(dt.timezone.utc).isoformat(timespec="seconds"),
        "counts": counts, "warnings": warnings,
        "rates": {k: round(v, 6) for k, v in RATES.items()}, "rates_date": rates_date,
    })

    email_status = "no Caribbean deals"
    last_email = state.get("last_email_date")
    if to_caribbean and not args.quiet:
        if last_email == today.isoformat():
            email_status = "already emailed today"
        else:
            email_status = email_caribbean(to_caribbean)
            if email_status.startswith("emailed"):
                last_email = today.isoformat()

    # Caribbean notification: once a day, plus whenever a new one appears (checks run every few hours).
    carib_ids = sorted(deal_key(d) for d in to_caribbean)
    notified = set(state.get("carib_notified_ids", [])) if state.get("carib_notify_date") == today.isoformat() else set()
    carib_new = [d for d in to_caribbean if deal_key(d) not in notified]

    STATE_FILE.write_text(json.dumps({
        "last_check": now.isoformat(timespec="seconds"),
        "last_email_date": last_email,
        "carib_notify_date": today.isoformat() if (carib_new or notified) else state.get("carib_notify_date"),
        "carib_notified_ids": sorted(notified | set(carib_ids)) if not args.quiet else sorted(notified),
        "fx": {"rates": RATES, "date": rates_date.replace(" (cached)", "")},
        "seen_ids": sorted(seen | current),
        "first_seen": first_seen,
        "key_version": KEY_VERSION,
        "counts": counts, "errors": errors, "last_good": last_good,
        "toronto": from_toronto, "to_toronto": to_toronto, "toronto_caribbean": to_caribbean, "europe": from_europe,
    }, indent=1))

    log("ok: {} | {} from Toronto, {} into Toronto, {} Toronto->Caribbean, {} from Europe, {} new; {}{}".format(
        ", ".join("{} {}".format(n, s) for s, n in counts.items()), len(from_toronto), len(to_toronto),
        len(to_caribbean), len(from_europe), len(new_ids), email_status,
        ("; problems: " + "; ".join(errors)) if errors else ""))

    if not args.quiet:
        if carib_new:
            first = carib_new[0]
            more = " (+{} more)".format(len(to_caribbean) - 1) if len(to_caribbean) > 1 else ""
            notify("✈️ Toronto → Caribbean empty leg",
                   "{} → {} on {} {}{}".format(first["from"], first["to"], fmt_date(first["date"]), price_phrase(first), more),
                   "{} deal{} available".format(len(to_caribbean), "" if len(to_caribbean) == 1 else "s"))
        elif just_found:
            first = just_found[0]
            notify("✈️ {} new empty leg{}".format(len(just_found), "" if len(just_found) == 1 else "s"),
                   "{} → {} on {} {}{}".format(first["from"], first["to"], fmt_date(first["date"]), price_phrase(first),
                                                  " (+{} more)".format(len(just_found) - 1) if len(just_found) > 1 else ""),
                   "Toronto & Europe · click to open Juice Force One")

    print("{} | from Toronto: {} | into Toronto: {} | Toronto->Caribbean: {} | Europe: {} | new: {}{}".format(
        ", ".join("{} {}".format(n, s) for s, n in counts.items()), len(from_toronto), len(to_toronto),
        len(to_caribbean), len(from_europe), len(new_ids), (" | problems: " + "; ".join(errors)) if errors else ""))
    print("Dashboard:", DASHBOARD)
    if args.open:
        subprocess.run(["open", str(DASHBOARD)])


if __name__ == "__main__":
    main()
