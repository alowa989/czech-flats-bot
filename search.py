import os, json, re, datetime, requests
from bs4 import BeautifulSoup

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
SEEN_FILE = "seen.json"
MAX_PRICE = 3_000_000

LOCATIONS = [
    {"name": "Praha", "bezrealitky": "Hlavní město Praha"},
    {"name": "Hradec Králové", "bezrealitky": "Královéhradecký kraj"},
    {"name": "Pardubice", "bezrealitky": "Pardubický kraj"},
]

BAD_WORDS = ["suterén", "suterenní", "podzemní podlaží", "nebytový", "komerční prostor", "ateliér", "bez oken", "bez denního světla", "garáž", "sklad", "kancelář"]
AGENCY_WORDS = ["realitní kancelář", "makléř", "s.r.o", "a.s.", "century 21", "remax", "re/max", "keller williams", "engel & völkers", "coldwell", "m&m reality"]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36",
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

def fetch_bezrealitky(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://www.bezrealitky.cz/vyhledat"
        params = {"offerType": "PRODEJ", "estateType": "BYT", "priceTo": MAX_PRICE, "region": loc["bezrealitky"], "distance": 10}
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"Bezrealitky {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200: continue
            soup = BeautifulSoup(r.text, "html.parser")
            script = soup.find("script", id="__NEXT_DATA__")
            if not script: continue
            data = json.loads(script.string)
            adverts = data.get("props", {}).get("pageProps", {}).get("adverts", [])
            debug.append(f"Bezrealitky {loc['name']}: карток {len(adverts)}")
            for ad in adverts:
                title = ad.get("title", "")
                price = ad.get("price", 0)
                desc = ad.get("description", "")
                uri = ad.get("uri", "")
                if uri and not uri.startswith("http"): uri = "https://www.bezrealitky.cz" + uri
                user = ad.get("user") or {}
                if user.get("company"): continue  # агенція
                results.append({
                    "source": "Bezrealitky", "city": loc["name"], "title": title, "desc": desc,
                    "price": price, "url": uri, "seller": user.get("name", ""), "id": f"bezrealitky_{ad.get('id')}"
                })
        except Exception as e:
            debug.append(f"Bezrealitky error {loc['name']}: {e}")
    return results

def send_telegram(text):
    if not TG_TOKEN or not TG_CHAT_ID: return
    requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", json={
        "chat_id": TG_CHAT_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True
    }, timeout=20)

def main():
    debug = []
    seen = load_seen()
    all_items = fetch_bezrealitky(debug)

    new_items = []
    for item in all_items:
        if not item.get("url") or item["id"] in seen: continue
        if not (0 < item["price"] <= MAX_PRICE): continue
        text_check = f"{item['title']} {item['desc']} {item['seller']}"
        if is_bad(text_check) or is_agency(text_check) or not is_flat(item["title"], item["desc"]): continue
        item["price_kc"] = f"{item['price']:,}".replace(",", " ")
        new_items.append(item)
        seen.add(item["id"])

    now = datetime.datetime.utcnow() + datetime.timedelta(hours=2)
    date_str = now.strftime("%d.%m.%Y")

    if not new_items:
        msg = f"<b>Щоденний звіт ({date_str})</b>\nНових оголошень не знайдено.\n\n<i>Діагностика:</i>\n" + "\n".join(debug[:5])
    else:
        lines = [f"<b>Щоденний звіт: квартири до 3 млн Kč ({date_str})</b>", ""]
        for i, item in enumerate(new_items[:20], 1):
            lines.append(f"{i}. <b>{item['city']}</b> — {item['title']}\nЦіна: <b>{item['price_kc']} Kč</b>\n{item['desc'][:160]}\n🔗 {item['url']}\n")
        msg = "\n".join(lines)

    send_telegram(msg)
    save_seen(seen)
    print("DEBUG:", debug)
    print(f"Done. New items: {len(new_items)}")

if __name__ == "__main__":
    main()
