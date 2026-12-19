import os, json, re, time, datetime, html, hashlib, requests, urllib.parse
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
SEEN_FILE = "seen.json"
LATEST_FILE = "latest.json"
CONFIG_FILE = "config.json"
PAGE_SIZE = 30
MIN_PRICE = 200_000
MIN_AREA = 20  # м² — все менше відсікаємо

PROXY_PREFIX = os.environ.get(
    "PROXY_URL",
    "https://czech-flats-webhook.alowalar3.workers.dev/proxy?url="
)
SEARCH_MODE = os.environ.get("SEARCH_MODE", "check").lower().strip()
TRIGGER_EVENT = os.environ.get("TRIGGER_EVENT", "manual").lower().strip()
MAX_PRICE_OVERRIDE = os.environ.get("MAX_PRICE_OVERRIDE", "").strip()

LOCATIONS = [
    {"name": "Praha", "slug": "praha", "bazos": "Praha", "sreality": "Praha"},
    {"name": "Hradec Králové", "slug": "hradec-kralove", "bazos": "Hradec Králové", "sreality": "Hradec Králové"},
    {"name": "Pardubice", "slug": "pardubice", "bazos": "Pardubice", "sreality": "Pardubice"},
]

# Заборонені слова (підвал sklep НЕ забороняємо, але забороняємо suterén/podzemní/bez oken/atypick/кооператив/проєкт)
BAD_WORDS = [
    "suterén", "suterenní", "podzemní", "podzemni", "podzem", "podlaží", "podlazi",
    "1. pp", "1.pp", "nebyt", "nebytový", "nebytovy", "komerční", "komerční prostor",
    "atypick", "atypický", "atypicke", "atypická", "netypick", "netypický",
    "ateliér", "atelier", "bez oken", "bez okna", "bez denního světla", "bez denniho svetla",
    "tmavá", "tmava", "garáž", "garaz", "sklad", "kancelář", "kancelar",
    "pronájem", "pronajem", "nájem", "najem", "rent",
    "družstevní", "družstevni", "družstev", "družstvo", "kooperativ", "podíl", "podil",
    "dražba", "aukce", "předprodej", "predprodej", "projekt", "výstavba", "vystavba",
    "developer", "developerský", "novostavba", "provize", "komise"
]

DETAIL_BAD_PHRASES = [
    "1. podzemní podlaží", "1. podzemni podlazi", "v podzemním podlaží", "podzemním podlaží",
    "suterénní byt", "suterenni byt", "byt v suterénu", "byt v suterenu", "suterén",
    "bez oken", "bez okna", "bez denního světla", "bez denniho svetla", "nejsou okna",
    "atypick", "netypick", "nebytový prostor", "nebytovy prostor", "komerční prostor",
    "družstevní", "družstevni", "družstvo", "kooperativ", "podíl", "podil",
    "projekt", "předprodej", "predprodej", "výstavba", "vystavba", "novostavba",
    "včetně provize", "vcetne provize", "provize", "komise",
    "realitní kancelář", "realitni kancelar", "makléř", "makler",
    "investiční", "investicni", "s.r.o.", "s.r.o", " a.s.", "a.s.",
    "m&m reality", "remax", "re/max", "century 21", "keller williams",
    "engel & völkers", "coldwell", "hvb"
]

AGENCY_WORDS = [
    "reality", "realitní", "realitni", "realitka", "makléř", "makler",
    "s.r.o", "a.s.", "century 21", "remax", "re/max", "keller williams",
    "engel & völkers", "coldwell", "m&m", "mmsreality", "bezrealitky",
    "rk ", "real estate", "investiční", "investicni", "provize", "komise",
    "developer", "hvb"
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8",
}

# Додаткові сайти (універсальний HTML-парсер через проксі)
GENERIC_SITES = [
    {"name": "Realingo", "domain": "www.realingo.cz", "url": "https://www.realingo.cz/prodej_byty/{slug}/", "card": ".property-item, .card, article, .inzerat", "price": ".price, .cena, [class*='price']"},
    {"name": "Realcity", "domain": "www.realcity.cz", "url": "https://www.realcity.cz/prodej-byty/{slug}/", "card": ".property, .inzerat, article", "price": ".price, .cena, [class*='price']"},
    {"name": "UlovDomov", "domain": "www.ulovdomov.cz", "url": "https://www.ulovdomov.cz/prodej/byty/{slug}/", "card": ".property, .inzerat, article", "price": ".price, .cena, [class*='price']"},
    {"name": "Reality.cz", "domain": "www.reality.cz", "url": "https://www.reality.cz/prodej/byty/{slug}/", "card": ".property, .inzerat, article", "price": ".price, .cena, [class*='price']"},
    {"name": "Byty.cz", "domain": "www.byty.cz", "url": "https://www.byty.cz/prodej/byty/{slug}/", "card": ".property, .inzerat, article", "price": ".price, .cena, [class*='price']"},
    {"name": "Nemovitosti.cz", "domain": "www.nemovitosti.cz", "url": "https://www.nemovitosti.cz/prodej/byty/{slug}/", "card": ".property, .inzerat, article", "price": ".price, .cena, [class*='price']"},
    {"name": "CeskeReality", "domain": "www.ceskereality.cz", "url": "https://www.ceskereality.cz/prodej/byty/?locality={city}", "card": ".property, .inzerat, article", "price": ".price, .cena, [class*='price']"},
    {"name": "GlovatoReal", "domain": "glovatoreal.cz", "url": "https://glovatoreal.cz/vypis.php?location={city}", "card": ".inzerat, .property, article", "price": ".price, .cena, [class*='price']"},
    {"name": "RealFree", "domain": "www.realfree.cz", "url": "https://www.realfree.cz/prodej/byty/{slug}/", "card": ".inzerat, .property, article", "price": ".price, .cena, [class*='price']"},
    {"name": "Arealis", "domain": "www.arealis.eu", "url": "https://www.arealis.eu/prodej/byty/{slug}/", "card": ".inzerat, .property, article", "price": ".price, .cena, [class*='price']"},
    {"name": "Annonce", "domain": "www.annonce.cz", "url": "https://www.annonce.cz/reality-byty-prodej/{slug}", "card": ".inzerat, .item, article", "price": ".price, .cena, [class*='price']"},
    {"name": "M2bomber", "domain": "www.m2bomber.com", "url": "https://www.m2bomber.com/prodej/byty/{slug}", "card": ".inzerat, .property, article", "price": ".price, .cena, [class*='price']"},
]

def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default
    return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def load_seen():
    data = load_json(SEEN_FILE, [])
    if isinstance(data, dict):
        return set(data.keys())
    if isinstance(data, list):
        return set(data)
    return set()

def save_seen(seen):
    save_json(SEEN_FILE, sorted(list(seen))[-8000:])

def is_bad(text):
    t = (text or "").lower()
    return any(w in t for w in BAD_WORDS)

def is_agency(text):
    t = (text or "").lower()
    return any(w in t for w in AGENCY_WORDS)

def extract_areas(text):
    t = (text or "").lower().replace("\xa0", " ")
    vals = []
    for m in re.finditer(r"(\d+(?:[\.,]\d+)?)\s*m(?:2|²)", t):
        try:
            vals.append(float(m.group(1).replace(",", ".")))
        except Exception:
            pass
    return vals

def is_flat(title, desc):
    t = f"{title} {desc}".lower().replace("\xa0", " ")
    if "nebyt" in t or "pronájem" in t or "pronajem" in t or "nájem" in t or "najem" in t:
        return False
    if not (bool(re.search(r"\b(byt|bytu|byty|bytem)\b", t)) or bool(re.search(r"\b[1-7]\+(kk|1)\b", t))):
        return False
    areas = extract_areas(t)
    if areas and any(a < MIN_AREA for a in areas):
        return False
    return True

def parse_price(text):
    if not text:
        return 0
    m = re.search(r"([\d\s]{5,})\s*(?:Kč|Kc)", text)
    if m:
        return int(re.sub(r"\D", "", m.group(1)))
    m2 = re.search(r"([\d\s]{5,})", text)
    return int(re.sub(r"\D", "", m2.group(1))) if m2 else 0

def make_id(source, url):
    h = hashlib.md5(url.encode("utf-8")).hexdigest()
    return f"{source}_{h}"

def add_item(results, source, city, title, desc, price, url, seller="", max_price=6_000_000):
    if not url or price < MIN_PRICE or price > max_price:
        return
    uid = make_id(source, url)
    results.append({
        "source": source, "city": city, "title": (title or "").strip(),
        "desc": (desc or "").strip(), "price": int(price), "url": url,
        "seller": (seller or "").strip(), "id": uid
    })

def fetch_url(url, params=None, via_proxy=True, timeout=25):
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    if via_proxy:
        target = PROXY_PREFIX + urllib.parse.quote(url, safe="")
        return requests.get(target, headers=HEADERS, timeout=timeout)
    return requests.get(url, headers=HEADERS, timeout=timeout)

def is_bad_detail(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=12)
        if r.status_code != 200:
            r = fetch_url(url, None, via_proxy=True, timeout=15)
        if r.status_code != 200:
            return False
        soup = BeautifulSoup(r.text, "html.parser")
        txt = soup.get_text(" ", strip=True).lower().replace("\xa0", " ")
        for ph in DETAIL_BAD_PHRASES:
            if ph in txt:
                return True
        if "vlastnictví" in txt or "vlastnictvi" in txt:
            for bad_v in ["družstevní", "družstevni", "kooperativ", "družstvo", "podíl", "podil"]:
                if bad_v in txt:
                    return True
        return False
    except Exception:
        return False

def find_adverts(obj, found):
    if isinstance(obj, dict):
        url = obj.get("uri") or obj.get("url") or obj.get("webUrl")
        price = obj.get("price") or (obj.get("priceInfo") or {}).get("amount")
        title = obj.get("title") or obj.get("name")
        if url and price and title:
            if isinstance(url, str) and ("/nemovitosti/" in url or "/detail/" in url or url.startswith("/")):
                found.append(obj)
                return
        for v in obj.values():
            find_adverts(v, found)
    elif isinstance(obj, list):
        for v in obj:
            find_adverts(v, found)

def fetch_idnes(debug, max_price):
    results = []
    candidates = []
    for loc in LOCATIONS:
        url = f"https://reality.idnes.cz/s/prodej/byty/{loc['slug']}/"
        try:
            r = fetch_url(url, None, via_proxy=False)
            debug.append(f"iDNES {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".c-item") or soup.select(".list-item") or soup.select("article")
            debug.append(f"iDNES {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a:
                    continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://reality.idnes.cz" + href
                price_el = card.select_one(".c-item__price") or card.select_one(".price") or card.select_one("[class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                desc_el = card.select_one(".c-item__desc") or card.select_one(".description")
                desc = desc_el.get_text(" ", strip=True) if desc_el else ""

                text_check = f"{title} {desc}".lower()
                if is_bad(text_check) or is_agency(text_check) or not is_flat(title, desc):
                    continue
                candidates.append((loc["name"], title, desc, price, href))
        except Exception as e:
            debug.append(f"iDNES error {loc['name']}: {e}")

    def check_one(cand):
        loc_name, title, desc, price, href = cand
        if is_bad_detail(href):
            debug.append(f"iDNES skip detail: {href[-45:]}")
            return None
        return (loc_name, title, desc, price, href)

    with ThreadPoolExecutor(max_workers=8) as ex:
        checked = list(ex.map(check_one, candidates))

    for item in checked:
        if not item:
            continue
        loc_name, title, desc, price, href = item
        add_item(results, "iDNES", loc_name, title, desc, price, href, "", max_price)
    return results

def fetch_bezrealitky(debug, max_price):
    results = []
    for loc in LOCATIONS:
        url = "https://www.bezrealitky.cz/vyhledat"
        params = {"offerType": "PRODEJ", "estateType": "BYT", "priceTo": max_price, "region": loc["name"], "distance": 10}
        try:
            r = fetch_url(url, params, via_proxy=True)
            debug.append(f"Bezrealitky {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            adverts = []
            script = soup.find("script", id="__NEXT_DATA__")
            if script:
                try:
                    data = json.loads(script.string)
                    find_adverts(data, adverts)
                except Exception:
                    pass
            debug.append(f"Bezrealitky {loc['name']} NEXT: {len(adverts)}")
            for ad in adverts:
                user = ad.get("user") or ad.get("owner") or {}
                if user.get("company") or ad.get("broker"):
                    continue
                href = ad.get("uri") or ad.get("url") or ""
                if href.startswith("/"):
                    href = "https://www.bezrealitky.cz" + href
                price = ad.get("price") or (ad.get("priceInfo") or {}).get("amount") or 0
                add_item(results, "Bezrealitky", loc["name"], ad.get("title") or ad.get("name") or "",
                         ad.get("description") or "", price, href, user.get("name", ""), max_price)
        except Exception as e:
            debug.append(f"Bezrealitky error {loc['name']}: {e}")
    return results

def fetch_bazos(debug, max_price):
    results = []
    for loc in LOCATIONS:
        url = "https://reality.bazos.cz/prodej/byt/"
        params = {"hlokalita": loc["bazos"], "maxvzdalenost": 10, "cenado": max_price}
        try:
            r = fetch_url(url, params, via_proxy=True)
            debug.append(f"Bazos {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".inzeraty")
            debug.append(f"Bazos {loc['name']}: {len(cards)}")
            for inz in cards:
                a = inz.select_one(".nadpis a")
                if not a:
                    continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://reality.bazos.cz" + href
                price_el = inz.select_one(".cena")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                desc_el = inz.select_one(".popis")
                desc = desc_el.get_text(" ", strip=True) if desc_el else ""
                loc_el = inz.select_one(".lokalita")
                locality = loc_el.get_text(" ", strip=True) if loc_el else ""
                add_item(results, "Bazos", loc["name"], title, f"{desc} {locality}", price, href, "", max_price)
        except Exception as e:
            debug.append(f"Bazos error {loc['name']}: {e}")
    return results

def fetch_sreality(debug, max_price):
    results = []
    for loc in LOCATIONS:
        try:
            r_loc = fetch_url("https://www.sreality.cz/api/cs/v2/localities",
                              {"phrase": loc["sreality"]}, via_proxy=True)
            debug.append(f"Sreality localities {loc['name']}: HTTP {r_loc.status_code}")
            if r_loc.status_code != 200:
                continue
            locs = r_loc.json().get("_embedded", {}).get("localities", [])
            if not locs:
                continue
            entity_id = locs[0].get("id")
            params = {
                "category_main_cb": 1, "category_type_cb": 1,
                "price_max": max_price, "locality_entity_id": entity_id,
                "locality_distance": 10, "ownership": 1,
                "per_page": 60, "page": 1
            }
            r = fetch_url("https://www.sreality.cz/api/cs/v2/estates", params, via_proxy=True)
            debug.append(f"Sreality {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            estates = r.json().get("_embedded", {}).get("estates", [])
            debug.append(f"Sreality {loc['name']}: {len(estates)}")
            for est in estates:
                if est.get("ownership") not in (None, 1):
                    continue
                hash_id = est.get("hash_id")
                seo = est.get("seo", {})
                slug = seo.get("slug") if isinstance(seo, dict) else None
                url_item = f"https://www.sreality.cz/detail/{slug}" if slug else f"https://www.sreality.cz/hledani/prodej/byty?hash={hash_id}"
                add_item(results, "Sreality", loc["name"], est.get("name", ""),
                         est.get("description", ""), est.get("price", 0) or 0, url_item, "", max_price)
        except Exception as e:
            debug.append(f"Sreality error {loc['name']}: {e}")
    return results

def fetch_domonaut(debug, max_price):
    results = []
    for loc in LOCATIONS:
        url = "https://domonaut.cz/prodej/byty/"
        params = {"location": loc["name"], "price_max": max_price}
        try:
            r = fetch_url(url, params, via_proxy=True)
            debug.append(f"Domonaut {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".inzerat, .property, article")
            debug.append(f"Domonaut {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a:
                    continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://domonaut.cz" + href
                price_el = card.select_one(".price, .cena, [class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                desc = card.get_text(" ", strip=True)
                add_item(results, "Domonaut", loc["name"], title, desc, price, href, "", max_price)
        except Exception as e:
            debug.append(f"Domonaut error {loc['name']}: {e}")
    return results

def fetch_generic(debug, max_price, site):
    results = []
    name = site["name"]
    domain = site["domain"]
    card_sel = site["card"]
    price_sel = site["price"]
    for loc in LOCATIONS:
        url = site["url"].format(slug=loc["slug"], city=urllib.parse.quote(loc["name"]))
        try:
            r = fetch_url(url, None, via_proxy=True)
            debug.append(f"{name} {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(card_sel)
            debug.append(f"{name} {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a:
                    continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"):
                    href = f"https://{domain}" + href
                price_el = card.select_one(price_sel)
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                desc = card.get_text(" ", strip=True)
                add_item(results, name, loc["name"], title, desc, price, href, "", max_price)
        except Exception as e:
            debug.append(f"{name} error {loc['name']}: {e}")
    return results

def send_telegram(text, reply_markup=None):
    if not TG_TOKEN or not TG_CHAT_ID:
        return False
    payload = {"chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
    if reply_markup:
        payload["reply_markup"] = reply_markup
    r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", json=payload, timeout=20)
    print("Telegram status:", r.status_code, r.text[:200])
    return r.status_code == 200

def clean_title(title):
    t = (title or "").strip()
    t = re.sub(r"^(prodej bytu|prodám byt|prodam byt)\s*", "", t, flags=re.I)
    t = re.sub(r"\s+", " ", t)
    return t[:45]

def build_page_text(items, page, city_idx=3, max_price=6_000_000):
    start = (page - 1) * PAGE_SIZE
    chunk = items[start:start + PAGE_SIZE]
    total_pages = max(1, (len(items) + PAGE_SIZE - 1) // PAGE_SIZE)
    cities = ["Praha", "Hradec Králové", "Pardubice", "Всі міста"]
    lines = [
        f"📄 <b>Сторінка {page}/{total_pages}</b> ({cities[city_idx]})",
        f"Знайдено: {len(items)} | до {max_price/1_000_000:g} млн Kč | ціна ↑",
        ""
    ]
    for i, it in enumerate(chunk, start + 1):
        t = html.escape(clean_title(it.get("title")), quote=False)
        p = it.get("price_kc") or f"{it['price']:,}".replace(",", " ")
        u = html.escape(it.get("url") or "", quote=True)
        lines.append(f"{i}. <b>{html.escape(it['city'])}</b> — {t}\n💰 <b>{p} Kč</b> | {it['source']} | <a href=\"{u}\">🔗 Відкрити</a>\n")
    text = "\n".join(lines)
    kb = {
        "inline_keyboard": [
            [
                {"text": "◀️", "callback_data": f"pg:{city_idx}:{max(1, page-1)}"},
                {"text": f"{page}/{total_pages}", "callback_data": "noop"},
                {"text": "▶️", "callback_data": f"pg:{city_idx}:{min(total_pages, page+1)}"}
            ],
            [
                {"text": "Praha", "callback_data": "pg:0:1"},
                {"text": "Hradec", "callback_data": "pg:1:1"},
                {"text": "Pardubice", "callback_data": "pg:2:1"},
                {"text": "Всі", "callback_data": "pg:3:1"}
            ]
        ]
    }
    return text, kb

def main():
    debug = []
    config = load_json(CONFIG_FILE, {"max_price": 6000000, "min_price": 200000, "paused": False})
    if MAX_PRICE_OVERRIDE.isdigit():
        max_price = int(MAX_PRICE_OVERRIDE)
    else:
        max_price = int(config.get("max_price", 6000000))

    if config.get("paused") and TRIGGER_EVENT == "schedule" and SEARCH_MODE != "all":
        print("Paused. Exit.")
        return

    seen = load_seen()
    all_items = []
    fetchers = [fetch_idnes, fetch_bezrealitky, fetch_bazos, fetch_sreality, fetch_domonaut]
    for fn in fetchers:
        all_items.extend(fn(debug, max_price))
    for site in GENERIC_SITES:
        all_items.extend(fetch_generic(debug, max_price, site))

    filtered = []
    used_ids = set()
    for item in all_items:
        if item["id"] in used_ids:
            continue
        text_check = f"{item['title']} {item['desc']} {item['seller']}"
        if is_bad(text_check) or is_agency(text_check) or not is_flat(item["title"], item["desc"]):
            continue
        if SEARCH_MODE != "all" and item["id"] in seen:
            continue
        item["price_kc"] = f"{item['price']:,}".replace(",", " ")
        filtered.append(item)
        used_ids.add(item["id"])

    filtered.sort(key=lambda x: x["price"])

    now = datetime.datetime.utcnow() + datetime.timedelta(hours=2)
    date_str = now.strftime("%d.%m.%Y %H:%M")
    limit_str = f"{max_price/1_000_000:g} млн Kč"

    save_json(LATEST_FILE, {"updated": date_str, "max_price": max_price, "items": filtered})

    if not filtered:
        if TRIGGER_EVENT == "schedule" and SEARCH_MODE != "all":
            print("No new items (schedule). Silent.")
            return
        msg = (f"<b>Звіт ({date_str})</b>\n"
               f"Нових приватних оголошень (особиста власність) до {limit_str} не знайдено.\n\n"
               f"<i>Діагностика:</i>\n" + html.escape("\n".join(debug[:20])))
        send_telegram(msg)
    else:
        text, kb = build_page_text(filtered, 1, 3, max_price)
        header = f"<b>Приватні квартири (особиста власність) до {limit_str} ({date_str})</b>\n"
        full = header + text
        if len(full) > 4000:
            lines = full.split("\n")
            part = ""
            parts = []
            for ln in lines:
                if len(part) + len(ln) + 1 > 3800:
                    parts.append(part)
                    part = ln
                else:
                    part = (part + "\n" + ln).strip()
            if part:
                parts.append(part)
            for idx, ptxt in enumerate(parts, 1):
                send_telegram(f"<i>(част. {idx}/{len(parts)})</i>\n" + ptxt, reply_markup=kb if idx == len(parts) else None)
                time.sleep(1)
        else:
            send_telegram(full, reply_markup=kb)
        for it in filtered:
            seen.add(it["id"])

    save_seen(seen)
    print("DEBUG:", debug)
    print(f"Done. Sent: {len(filtered)}")

if __name__ == "__main__":
    main()
