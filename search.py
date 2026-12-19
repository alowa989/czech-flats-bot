import os
import json
import re
import datetime
import requests
from bs4 import BeautifulSoup

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
SEEN_FILE = "seen.json"

MAX_PRICE = 3_000_000

LOCATIONS = [
    {"name": "Praha", "sreality": "Praha", "bezrealitky": "Hlavní město Praha", "bazos": "Praha"},
    {"name": "Hradec Králové", "sreality": "Hradec Králové", "bezrealitky": "Královéhradecký kraj", "bazos": "Hradec Králové"},
    {"name": "Pardubice", "sreality": "Pardubice", "bezrealitky": "Pardubický kraj", "bazos": "Pardubice"},
]

BAD_WORDS = [
    "suterén", "suterenní", "podzemní podlaží", "podzemni podlazi",
    "nebytový", "nebytovy", "komerční prostor",
    "ateliér", "atelier", "bez oken", "bez denního světla",
    "garáž", "garaz", "sklad", "kancelář", "kancelar"
]

AGENCY_WORDS = [
    "realitní kancelář", "realitni kancelar", "makléř", "makler",
    "s.r.o", "a.s.", "century 21", "remax", "re/max",
    "keller williams", "engel & völkers", "coldwell", "m&m reality"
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

def is_bad_text(text):
    t = (text or "").lower()
    return any(w in t for w in BAD_WORDS)

def looks_like_agency(text):
    t = (text or "").lower()
    return any(w in t for w in AGENCY_WORDS)

def is_residential_flat(title, desc):
    t = f"{title} {desc}".lower()
    return ("byt" in t) or bool(re.search(r"\b[1-5]\+(kk|1)\b", t))

def parse_price(text):
    if not text:
        return 0
    m = re.search(r"([\d\s]{5,})\s*(?:Kč|Kc)", text)
    if m:
        return int(re.sub(r"\D", "", m.group(1)))
    return 0

def fetch_sreality(debug):
    results = []
    for loc in LOCATIONS:
        try:
            r_loc = requests.get(
                "https://www.sreality.cz/api/cs/v2/localities",
                params={"phrase": loc["sreality"]},
                headers=HEADERS, timeout=20
            )
            debug.append(f"Sreality localities {loc['name']}: HTTP {r_loc.status_code}")
            if r_loc.status_code != 200:
                continue
            locs = r_loc.json().get("_embedded", {}).get("localities", [])
            if not locs:
                continue
            entity_id = locs[0].get("id")
            params = {
                "category_main_cb": 1,
                "category_type_cb": 1,
                "price_max": MAX_PRICE,
                "locality_entity_id": entity_id,
                "locality_distance": 10,
                "per_page": 60,
                "page": 1,
            }
            r = requests.get(
                "https://www.sreality.cz/api/cs/v2/estates",
                params=params, headers=HEADERS, timeout=25
            )
            debug.append(f"Sreality estates {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            data = r.json()
            estates = data.get("_embedded", {}).get("estates", [])
            debug.append(f"Sreality {loc['name']}: знайдено {len(estates)}")
            for est in estates:
                title = est.get("name", "")
                price = est.get("price", 0) or 0
                desc = est.get("description", "") or ""
                ownership = est.get("ownership")
                if ownership is not None and ownership != 1:
                    continue
                hash_id = est.get("hash_id")
                seo = est.get("seo", {})
                slug = seo.get("slug") if isinstance(seo, dict) else None
                url_item = f"https://www.sreality.cz/detail/{slug}" if slug else f"https://www.sreality.cz/hledani/prodej/byty?hash={hash_id}"
                results.append({
                    "source": "Sreality",
                    "city": loc["name"],
                    "title": title,
                    "desc": desc,
                    "price": price,
                    "url": url_item,
                    "seller": "",
                    "id": f"sreality_{hash_id}",
                })
        except Exception as e:
            debug.append(f"Sreality error {loc['name']}: {e}")
    return results

def fetch_bazos(debug):
    results = []
    for loc in LOCATIONS:
        url = "https://reality.bazos.cz/prodej/byt/"
        params = {
            "hledat": "",
            "rubriky": "reality",
            "hlokalita": loc["bazos"],
            "maxvzdalenost": 10,
            "cenado": MAX_PRICE,
        }
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=25)
            debug.append(f"Bazos {loc['name']}: HTTP {r.status_code}")
            if r.status_code != 200:
                continue
            soup = BeautifulSoup(r.text, "html.parser")
            cards = soup.select(".inzeraty")
            debug.append(f"Bazos {loc['name']}: карток {len(cards)}")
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
                results.append({
                    "source": "Bazos",
                    "city": loc["name"],
                    "title": title,
                    "desc": f"{desc} {locality}",
                    "price": price,
                    "url": href,
                    "seller": "",
                    "id": f"bazos_{href}",
                })
        except Exception as e:
            debug.append(f"Bazos error {loc['name']}: {e}")
    return results

def send_telegram(text):
    if not TG_TOKEN or not TG_CHAT_ID:
        print("Missing TG_TOKEN or TG_CHAT_ID")
        return
    url = f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage"
    payload = {
        "chat_id": TG_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    r = requests.post(url, json=payload, timeout=20)
    print("Telegram status:", r.status_code, r.text[:300])

def main():
    debug = []
    seen = load_seen()
    all_items = []
    all_items.extend(fetch_sreality(debug))
    all_items.extend(fetch_bazos(debug))

    new_items = []
    for item in all_items:
        if not item.get("url") or not item.get("id"):
            continue
        if item["id"] in seen:
            continue
        price = item.get("price") or 0
        if price <= 0 or price > MAX_PRICE:
            continue
        text_check = item.get("title", "") + " " + item.get("desc", "") + " " + item.get("seller", "")
        if is_bad_text(text_check):
            continue
        if looks_like_agency(text_check):
            continue
        if not is_residential_flat(item.get("title", ""), item.get("desc", "")):
            continue
        item["price_kc"] = f"{price:,}".replace(",", " ")
        new_items.append(item)
        seen.add(item["id"])

    now = datetime.datetime.utcnow() + datetime.timedelta(hours=2)
    date_str = now.strftime("%d.%m.%Y")

    if not new_items:
        msg = (
            f"<b>Щоденний звіт: квартири до 3 млн Kč ({date_str})</b>\n\n"
            f"Нових оголошень, що відповідають критеріям, не знайдено.\n\n"
            f"<i>Діагностика:</i>\n" + "\n".join(debug[:8])
        )
    else:
        lines = [f"<b>Щоденний звіт: квартири до 3 млн Kč ({date_str})</b>", ""]
        for i, item in enumerate(new_items[:25], 1):
            title = (item.get("title") or "").replace("<", "&lt;").replace(">", "&gt;")
            desc = (item.get("desc") or "")[:160].replace("<", "&lt;").replace(">", "&gt;")
            lines.append(
                f"{i}. <b>{item['city']}</b> — {title}\n"
                f"Ціна: <b>{item['price_kc']} Kč</b>\n"
                f"Джерело: {item['source']}\n"
                f"{desc}\n"
                f"🔗 {item['url']}\n"
            )
        msg = "\n".join(lines)

    send_telegram(msg)
    save_seen(seen)
    print("DEBUG:", debug)
    print(f"Done. New items: {len(new_items)}")

if __name__ == "__main__":
    main()
