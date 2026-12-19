import os, json, re, time, datetime, html, hashlib, requests
from bs4 import BeautifulSoup

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
SEEN_FILE = "seen.json"
MIN_PRICE = 200_000
MAX_PRICE = int(os.environ.get("MAX_PRICE", "6000000"))
PAGE_SIZE = 30

LOCATIONS = [
    {"name": "Praha", "idnes": "praha"},
    {"name": "Hradec Králové", "idnes": "hradec-kralove"},
    {"name": "Pardubice", "idnes": "pardubice"},
]

BAD_WORDS = [
    "suterén", "suterenní", "podzemní podlaží", "podzemni podlazi", "1. pp", "1.pp",
    "nebyt", "nebytový", "nebytovy", "komerční", "komerční prostor",
    "ateliér", "atelier", "bez oken", "bez denního světla", "tmavá", "tmava",
    "garáž", "garaz", "sklad", "kancelář", "kancelar",
    "pronájem", "pronajem", "nájem", "najem", "rent",
    "družstevní", "družstevni", "družstvo", "podíl", "podil"
]

AGENCY_WORDS = [
    "reality", "realitní", "realitni", "realitka", "makléř", "makler",
    "s.r.o", "a.s.", "century 21", "remax", "re/max", "keller williams",
    "engel & völkers", "coldwell", "m&m", "mmsreality", "bezrealitky"
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "cs-CZ,cs;q=0.9,en;q=0.8",
}

def load_seen():
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def save_seen(seen):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(seen))[-5000:], f, ensure_ascii=False, indent=2)

def is_bad(text):
    t = (text or "").lower()
    return any(w in t for w in BAD_WORDS)

def is_agency(text):
    t = (text or "").lower()
    return any(w in t for w in AGENCY_WORDS)

def is_flat(title, desc):
    t = f"{title} {desc}".lower()
    if "nebyt" in t or "pronájem" in t or "pronajem" in t:
        return False
    return bool(re.search(r"\b(byt|bytu|byty)\b", t)) or bool(re.search(r"\b[1-7]\+(kk|1)\b", t))

def parse_price(text):
    if not text:
        return 0
    m = re.search(r"([\d\s]{5,})\s*(?:Kč|Kc)", text)
    return int(re.sub(r"\D", "", m.group(1))) if m else 0

def make_id(source, url):
    h = hashlib.md5(url.encode("utf-8")).hexdigest()
    return f"{source}_{h}"

def add_item(results, source, city, title, desc, price, url, seller=""):
    if not url or price < MIN_PRICE or price > MAX_PRICE:
        return
    uid = make_id(source, url)
    results.append({
        "source": source, "city": city, "title": title, "desc": desc,
        "price": price, "url": url, "seller": seller, "id": uid
    })

def fetch_idnes(debug):
    results = []
    for loc in LOCATIONS:
        url = f"https://reality.idnes.cz/s/prodej/byty/{loc['idnes']}/"
        try:
            r = requests.get(url, headers=HEADERS, timeout=25)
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
                add_item(results, "iDNES", loc["name"], title, desc, price, href)
        except Exception as e:
            debug.append(f"iDNES error {loc['name']}: {e}")
    return results

def fetch_bezrealitky(debug):
    results = []
    url = "https://api.bezrealitky.cz/graphql/"
    query = """
    query SearchAdverts($input: AdvertSearchInput!) {
      searchAdverts(input: $input) {
        adverts { id title price url description user { name company } }
      }
    }
    """
    for loc in LOCATIONS:
        variables = {"input": {
            "offerType": "PRODEJ", "estateType": "BYT",
            "priceTo": MAX_PRICE, "region": loc["name"], "distance": 10
        }}
        try:
            r = requests.post(url, json={"query": query, "variables": variables}, headers=HEADERS, timeout=25)
            debug.append(f"Bezrealitky {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            adverts = r.json().get("data", {}).get("searchAdverts", {}).get("adverts", [])
            debug.append(f"Bezrealitky {loc['name']}: {len(adverts)}")
            for ad in adverts:
                user = ad.get("user") or {}
                if user.get("company"):
                    continue
                add_item(results, "Bezrealitky", loc["name"], ad.get("title",""), ad.get("description",""), ad.get("price",0), ad.get("url",""), user.get("name",""))
        except Exception as e:
            debug.append(f"Bezrealitky error {loc['name']}: {e}")
    return results

def fetch_glovatoreal(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://glovatoreal.cz/vypis.php"
        params = {"location": loc["name"], "price_max": MAX_PRICE}
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"GlovatoReal {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".inzerat") or soup.select(".property") or soup.select("article")
            debug.append(f"GlovatoReal {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a:
                    continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://glovatoreal.cz" + href
                price_el = card.select_one(".price") or card.select_one(".cena") or card.select_one("[class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                add_item(results, "GlovatoReal", loc["name"], title, "", price, href)
        except Exception as e:
            debug.append(f"GlovatoReal error {loc['name']}: {e}")
    return results

def fetch_ceskereality(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://www.ceskereality.cz/prodej/byty/"
        params = {"locality": loc["name"], "price_max": MAX_PRICE}
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"CeskeReality {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".property") or soup.select(".inzerat") or soup.select("article")
            debug.append(f"CeskeReality {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a:
                    continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://www.ceskereality.cz" + href
                price_el = card.select_one(".price") or card.select_one(".cena") or card.select_one("[class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                add_item(results, "CeskeReality", loc["name"], title, "", price, href)
        except Exception as e:
            debug.append(f"CeskeReality error {loc['name']}: {e}")
    return results

def fetch_realingo(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://www.realingo.cz/prodej_byty/"
        params = {"location": loc["name"], "price_max": MAX_PRICE}
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"Realingo {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".property-item") or soup.select(".card") or soup.select("article")
            debug.append(f"Realingo {loc['name']}: {len(cards)}")
            for card in cards:
                a = card.select_one("a")
                if not a:
                    continue
                title = a.get_text(" ", strip=True)
                href = a.get("href", "")
                if href and not href.startswith("http"):
                    href = "https://www.realingo.cz" + href
                price_el = card.select_one(".price") or card.select_one(".cena") or card.select_one("[class*='price']")
                price = parse_price(price_el.get_text(" ", strip=True) if price_el else "")
                add_item(results, "Realingo", loc["name"], title, "", price, href)
        except Exception as e:
            debug.append(f"Realingo error {loc['name']}: {e}")
    return results

def send_telegram_chunk(text):
    if not TG_TOKEN or not TG_CHAT_ID:
        print("Missing TG_TOKEN or TG_CHAT_ID")
        return False
    r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", json={
        "chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True
    }, timeout=20)
    print("Telegram status:", r.status_code, r.text[:200])
    return r.status_code == 200

def send_telegram_long(full_text):
    MAX_LEN = 3800
    parts = []
    current = ""
    for block in full_text.split("\n\n"):
        if len(current) + len(block) + 2 > MAX_LEN:
            if current:
                parts.append(current.strip())
            current = block
        else:
            current = (current + "\n\n" + block).strip() if current else block
    if current:
        parts.append(current.strip())
    for idx, part in enumerate(parts, 1):
        if len(parts) > 1:
            part = f"<i>(част. {idx}/{len(parts)})</i>\n\n" + part
        send_telegram_chunk(part)
        if idx < len(parts):
            time.sleep(1)

def main():
    debug = []
    seen = load_seen()
    all_items = []
    for fetcher in [fetch_bezrealitky, fetch_idnes, fetch_glovatoreal, fetch_ceskereality, fetch_realingo]:
        all_items.extend(fetcher(debug))

    # Унікальність + фільтри
    filtered = []
    used_ids = set()
    for item in all_items:
        if item["id"] in seen or item["id"] in used_ids:
            continue
        text_check = f"{item['title']} {item['desc']} {item['seller']}"
        if is_bad(text_check) or is_agency(text_check) or not is_flat(item["title"], item["desc"]):
            continue
        item["price_kc"] = f"{item['price']:,}".replace(",", " ")
        filtered.append(item)
        used_ids.add(item["id"])

    # СОРТУВАННЯ ПО ЦІНІ (від дешевших до дорожчих)
    filtered.sort(key=lambda x: x["price"])

    now = datetime.datetime.utcnow() + datetime.timedelta(hours=2)
    date_str = now.strftime("%d.%m.%Y")
    limit_str = f"{MAX_PRICE/1_000_000:g} млн Kč"

    if not filtered:
        msg = (
            f"<b>Щоденний звіт ({date_str})</b>\n"
            f"Нових оголошень до {limit_str} не знайдено.\n\n"
            f"<i>Діагностика:</i>\n" + html.escape("\n".join(debug[:12]))
        )
        send_telegram_long(msg)
    else:
        total = len(filtered)
        pages = [filtered[i:i + PAGE_SIZE] for i in range(0, total, PAGE_SIZE)]
        print(f"Total new: {total}, pages: {len(pages)}")

        for p_idx, page_items in enumerate(pages, 1):
            start_n = (p_idx - 1) * PAGE_SIZE + 1
            end_n = start_n + len(page_items) - 1
            blocks = [
                f"📄 <b>Сторінка {p_idx}/{len(pages)}</b> (№{start_n}–№{end_n} з {total})\n"
                f"<b>Квартири до {limit_str} ({date_str})</b>\n"
                f"<i>Сортування: від дешевших до дорожчих</i>"
            ]
            for idx, item in enumerate(page_items, start_n):
                title = html.escape(item.get("title") or "")
                desc = html.escape((item.get("desc") or "")[:100])
                url = html.escape(item.get("url") or "")
                blocks.append(
                    f"{idx}. <b>{html.escape(item['city'])}</b> — {title}\n"
                    f"Ціна: <b>{item['price_kc']} Kč</b> | {item['source']}\n"
                    f"{desc}\n"
                    f"🔗 {url}"
                )
            send_telegram_long("\n\n".join(blocks))
            time.sleep(1)

    # Позначаємо як переглянуті тільки ті, що увійшли у звіт
    for item in filtered:
        seen.add(item["id"])

    save_seen(seen)
    print("DEBUG:", debug)
    print(f"Done. New items: {len(filtered)}")

if __name__ == "__main__":
    main()
