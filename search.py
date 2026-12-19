import os, json, re, datetime, requests
from bs4 import BeautifulSoup

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
SEEN_FILE = "seen.json"
MAX_PRICE = 3_000_000

LOCATIONS = [
    {"name": "Praha", "sreality_id": 1, "domonaut_region": "Hlavní město Praha", "idnes": "praha"},
    {"name": "Hradec Králové", "sreality_id": 2, "domonaut_region": "Královéhradecký kraj", "idnes": "hradec-kralove"},
    {"name": "Pardubice", "sreality_id": 3, "domonaut_region": "Pardubický kraj", "idnes": "pardubice"},
]

BAD_WORDS = ["suterén", "suterenní", "podzemní podlaží", "nebytový", "komerční prostor", "ateliér", "bez oken", "bez denního světla", "garáž", "sklad", "kancelář"]
AGENCY_WORDS = ["realitní kancelář", "makléř", "s.r.o", "a.s.", "century 21", "remax", "re/max", "keller williams", "engel & völkers", "coldwell", "m&m reality"]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8",
}

def load_seen():
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f: return set(json.load(f))
        except: return set()
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(seen))[-5000:], f, ensure_ascii=False, indent=2)

def is_bad(text): return any(w in (text or "").lower() for w in BAD_WORDS)
def is_agency(text): return any(w in (text or "").lower() for w in AGENCY_WORDS)
def is_flat(title, desc):
    t = f"{title} {desc}".lower()
    return "byt" in t or bool(re.search(r"\b[1-5]\+(kk|1)\b", t))

def parse_price(text):
    if not text: return 0
    m = re.search(r"([\d\s]{5,})\s*(?:Kč|Kc)", text)
    return int(re.sub(r"\D", "", m.group(1))) if m else 0

def add_item(results, source, city, title, desc, price, url, seller=""):
    if not url or price <= 0 or price > MAX_PRICE: return
    uid = f"{source}_{hash(url)}"
    results.append({
        "source": source, "city": city, "title": title, "desc": desc,
        "price": price, "url": url, "seller": seller, "id": uid
    })

# 1. Sreality API (з параметром locality)
def fetch_sreality(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://www.sreality.cz/api/cs/v2/estates"
        params = {
            "category_main_cb": 1,
            "category_type_cb": 1,
            "price_max": MAX_PRICE,
            "locality": loc["name"],
            "per_page": 60,
            "page": 1,
        }
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"Sreality {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200: continue
            data = r.json()
            estates = data.get("_embedded", {}).get("estates", [])
            debug.append(f"Sreality {loc['name']}: {len(estates)}")
            for est in estates:
                title = est.get("name", "")
                price = est.get("price", 0) or 0
                desc = est.get("description", "") or ""
                ownership = est.get("ownership")
                if ownership is not None and ownership != 1: continue
                hash_id = est.get("hash_id")
                seo = est.get("seo", {})
                slug = seo.get("slug") if isinstance(seo, dict) else None
                url_item = f"https://www.sreality.cz/detail/{slug}" if slug else f"https://www.sreality.cz/hledani/prodej/byty?hash={hash_id}"
                add_item(results, "Sreality", loc["name"], title, desc, price, url_item)
        except Exception as e:
            debug.append(f"Sreality error {loc['name']}: {e}")
    return results

# 2. Domonaut API
def fetch_domonaut(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://domonaut.cz/api/offers.php"
        headers = {
            **HEADERS,
            "X-Domonaut-Agent": "CzechFlatsBot",
            "X-Domonaut-Email": "bot@example.com",
        }
        params = {
            "limit": 500,
            "region": loc["domonaut_region"],
            "price_max": MAX_PRICE,
        }
        try:
            r = requests.get(url, params=params, headers=headers, timeout=25)
            debug.append(f"Domonaut {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200: continue
            data = r.json()
            offers = data.get("offers", [])
            debug.append(f"Domonaut {loc['name']}: {len(offers)}")
            for offer in offers:
                title = offer.get("title", "")
                price = offer.get("cena", 0) or 0
                desc = offer.get("popis", "") or ""
                url_item = offer.get("url", "")
                add_item(results, "Domonaut", loc["name"], title, desc, price, url_item)
        except Exception as e:
            debug.append(f"Domonaut error {loc['name']}: {e}")
    return results

# 3. Bezrealitky GraphQL
def fetch_bezrealitky(debug):
    results = []
    url = "https://api.bezrealitky.cz/graphql/"
    query = """
    query SearchAdverts($input: AdvertSearchInput!) {
      searchAdverts(input: $input) {
        adverts {
          id
          title
          price
          url
          description
          user { name company }
        }
      }
    }
    """
    for loc in LOCATIONS:
        variables = {
            "input": {
                "offerType": "PRODEJ",
                "estateType": "BYT",
                "priceTo": MAX_PRICE,
                "region": loc["name"],
                "distance": 10,
            }
        }
        try:
            r = requests.post(url, json={"query": query, "variables": variables}, headers=HEADERS, timeout=25)
            debug.append(f"Bezrealitky {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200: continue
            data = r.json()
            adverts = data.get("data", {}).get("searchAdverts", {}).get("adverts", [])
            debug.append(f"Bezrealitky {loc['name']}: {len(adverts)}")
            for ad in adverts:
                user = ad.get("user") or {}
                if user.get("company"): continue
                add_item(results, "Bezrealitky", loc["name"], ad.get("title", ""), ad.get("description", ""), ad.get("price", 0), ad.get("url", ""), user.get("name", ""))
        except Exception as e:
            debug.append(f"Bezrealitky error {loc['name']}: {e}")
    return results

# 4. iDNES HTML (оновлені селектори)
def fetch_idnes(debug):
    results = []
    for loc in LOCATIONS:
        url = f"https://reality.idnes.cz/s/prodej/byty/{loc['idnes']}/"
        try:
            r = requests.get(url, headers=HEADERS, timeout=25)
            debug.append(f"iDNES {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200: continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".c-item") or soup.select(".list-item") or soup.select("article")
            debug.append(f"iDNES {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a: continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"): href = "https://reality.idnes.cz" + href
                price_el = card.select_one(".c-item__price") or card.select_one(".price") or card.select_one("[class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                add_item(results, "iDNES", loc["name"], title, "", price, href)
        except Exception as e:
            debug.append(f"iDNES error {loc['name']}: {e}")
    return results

# 5. Ceskereality HTML
def fetch_ceskereality(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://www.ceskereality.cz/prodej/byty/"
        params = {"locality": loc["name"], "price_max": MAX_PRICE}
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"CeskeReality {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200: continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".property") or soup.select(".inzerat") or soup.select("article")
            debug.append(f"CeskeReality {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a: continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"): href = "https://www.ceskereality.cz" + href
                price_el = card.select_one(".price") or card.select_one(".cena") or card.select_one("[class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                add_item(results, "CeskeReality", loc["name"], title, "", price, href)
        except Exception as e:
            debug.append(f"CeskeReality error {loc['name']}: {e}")
    return results

# 6. Realingo HTML
def fetch_realingo(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://www.realingo.cz/prodej_byty/"
        params = {"location": loc["name"], "price_max": MAX_PRICE}
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"Realingo {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200: continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".property-item") or soup.select(".card") or soup.select("article")
            debug.append(f"Realingo {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a: continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"): href = "https://www.realingo.cz" + href
                price_el = card.select_one(".price") or card.select_one(".cena") or card.select_one("[class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                add_item(results, "Realingo", loc["name"], title, "", price, href)
        except Exception as e:
            debug.append(f"Realingo error {loc['name']}: {e}")
    return results

# 7. GlovatoReal HTML
def fetch_glovatoreal(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://glovatoreal.cz/vypis.php"
        params = {"location": loc["name"], "price_max": MAX_PRICE}
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"GlovatoReal {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200: continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".inzerat") or soup.select(".property") or soup.select("article")
            debug.append(f"GlovatoReal {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a: continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"): href = "https://glovatoreal.cz" + href
                price_el = card.select_one(".price") or card.select_one(".cena") or card.select_one("[class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                add_item(results, "GlovatoReal", loc["name"], title, "", price, href)
        except Exception as e:
            debug.append(f"GlovatoReal error {loc['name']}: {e}")
    return results

def send_telegram(text):
    if not TG_TOKEN or not TG_CHAT_ID: return
    requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", json={
        "chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True
    }, timeout=20)

def main():
    debug = []
    seen = load_seen()
    all_items = []
    for fetcher in [fetch_sreality, fetch_domonaut, fetch_bezrealitky, fetch_idnes, fetch_ceskereality, fetch_realingo, fetch_glovatoreal]:
        all_items.extend(fetcher(debug))

    new_items = []
    for item in all_items:
        if item["id"] in seen: continue
        text_check = f"{item['title']} {item['desc']} {item['seller']}"
        if is_bad(text_check) or is_agency(text_check) or not is_flat(item["title"], item["desc"]): continue
        item["price_kc"] = f"{item['price']:,}".replace(",", " ")
        new_items.append(item)
        seen.add(item["id"])

    now = datetime.datetime.utcnow() + datetime.timedelta(hours=2)
    date_str = now.strftime("%d.%m.%Y")

    if not new_items:
        msg = f"<b>Щоденний звіт ({date_str})</b>\nНових оголошень не знайдено.\n\n<i>Діагностика:</i>\n" + "\n".join(debug[:15])
    else:
        lines = [f"<b>Щоденний звіт: квартири до 3 млн Kč ({date_str})</b>", ""]
        for i, item in enumerate(new_items[:25], 1):
            lines.append(f"{i}. <b>{item['city']}</b> — {item['title']}\nЦіна: <b>{item['price_kc']} Kč</b>\nДжерело: {item['source']}\n{item['desc'][:160]}\n🔗 {item['url']}\n")
        msg = "\n".join(lines)

    send_telegram(msg)
    save_seen(seen)
    print("DEBUG:", debug)
    print(f"Done. New items: {len(new_items)}")

if __name__ == "__main__":
    main()
