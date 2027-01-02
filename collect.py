# -*- coding: utf-8 -*-
"""
Συλλέκτης τιμών – διαβάζει το products.json, επισκέπτεται τη σελίδα κάθε προϊόντος
στα e-shop και γράφει τις τιμές στο prices.json που διαβάζει η εφαρμογή.
Τρέχει αυτόματα κάθε πρωί από το GitHub Actions (.github/workflows/update-prices.yml).
"""
import json, re, os, time, html as htmllib, datetime
from zoneinfo import ZoneInfo

try:
    import requests
except ImportError:
    requests = None

DELAY_SECONDS = float(os.environ.get("DELAY", 3))   # παύση ανάμεσα στις σελίδες
TIMEOUT = 25
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept-Language": "el-GR,el;q=0.9,en;q=0.5",
}
UNAVAILABLE = ["μη διαθέσιμο", "δεν ειναι προσωρινά διαθέσιμο", "δεν είναι προσωρινά διαθέσιμο",
               "δεν υπάρχει απόθεμα", "εξαντλήθηκε", "out of stock"]
BLOCKED = ["access denied", "you don't have permission", "captcha", "are you a robot"]

NUM = r"(\d{1,4}(?:[.,]\d{1,3})?)"
FIRST_EURO = NUM + r"\s*€"
SPLIT_EURO = r"€\s*(\d{1,3}\s*[.,]?\s*\d{2})(?!\d)(?!\s*/)"     # π.χ. «€ 7 49» (ΑΒ, My market)

# Κανόνες ανά αλυσίδα: ποιο «μοτίβο» τιμής ψάχνουμε μετά τον τίτλο του προϊόντος
STORE_RULES = {
    "skl": {"τεμ": [NUM + r"\s*€\s*/\s*(?:τεμ|συσκ)"], "kg": [NUM + r"\s*€\s*/\s*κιλ"]},
    "mas": {"τεμ": [FIRST_EURO],                      "kg": [NUM + r"\s*€\s*/\s*κιλ"]},
    "ab":  {"τεμ": [SPLIT_EURO],                      "kg": [r"€\s*(\d{1,3}\s*[.,]?\s*\d{2})\s*/\s*κιλ"]},
    "mym": {"τεμ": [SPLIT_EURO],                      "kg": [NUM + r"\s*€\s*Τιμή κιλού"]},
}
# Αλυσίδες που δείχνουν τιμή ακόμα κι όταν το προϊόν δεν έχει απόθεμα online
KEEP_PRICE_WHEN_OOS = {"mym", "ab"}

LAST_CTX = {"ctx": "", "disc": None}

PCT = r"(?<![\d.,])[-−–]\s?(\d{1,2})\s?%"     # σήμα έκπτωσης, π.χ. «-25%»

def pct_off(old, new):
    if old and new and old > new and old < new * 4:
        p = round((old - new) / old * 100)
        return p if 3 <= p <= 80 else None
    return None

def detect_discount(text, m, v):
    """Ψάχνει ένδειξη έκπτωσης κοντά στην τιμή: «-25%» ή παλιά (διαγραμμένη) τιμή δίπλα στη νέα."""
    best = None
    win = text[max(0, m.start() - 300): m.end() + 80]
    for x in re.finditer(PCT, win):
        p = int(x.group(1))
        if 3 <= p <= 80:
            best = max(best or 0, p)
    # Παλιά τιμή ακριβώς μετά τη νέα (π.χ. «€ 2 15 € 2,65»), όχι τιμή κιλού/λίτρου
    after = text[m.end(): m.end() + 30]
    x = re.match(r"\s*(?:€\s*(\d{1,3}\s*[.,]?\s*\d{2})|" + NUM + r"\s*€)(?!\s*(?:/|τιμή|ανά))", after, re.I)
    if x:
        old = to_float(x.group(1) or x.group(2))
        p = pct_off(old, v)
        if p: best = max(best or 0, p)
    return best

def to_float(s):
    s = s.strip()
    m = re.fullmatch(r"(\d{1,3})\s+(\d{2})", s)        # «7 49» -> 7.49
    if m:
        s = m.group(1) + "." + m.group(2)
    s = s.replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", ".")
    try:
        v = float(s)
        return v if 0 < v < 1000 else None
    except ValueError:
        return None

def page_text(raw):
    """Κρατάει το κείμενο της σελίδας από τον τίτλο (<h1>) και μετά."""
    i = raw.lower().find("<h1")
    part = raw[i:] if i >= 0 else raw
    part = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", part)
    part = re.sub(r"(?s)<[^>]+>", " ", part)
    return re.sub(r"\s+", " ", htmllib.unescape(part))

def _ctx(text, m):
    a, b = max(0, m.start() - 70), min(len(text), m.end() + 30)
    return text[a:b]

def from_jsonld(raw):
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', raw):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d); continue
            if not isinstance(d, dict):
                continue
            offers = d.get("offers")
            if offers:
                for o in (offers if isinstance(offers, list) else [offers]):
                    if isinstance(o, dict):
                        for k in ("price", "lowPrice"):
                            if o.get(k) is not None:
                                v = to_float(str(o[k]))
                                if v: return v
            stack.extend(v for v in d.values() if isinstance(v, (dict, list)))
    return None

def from_meta(raw):
    m = re.search(r'(?is)<meta[^>]+(?:itemprop="price"|property="product:price:amount")[^>]+content="([^"]+)"', raw)
    return to_float(m.group(1)) if m else None

def extract(raw, store, unit):
    """Επιστρέφει (τιμή, κατάσταση)."""
    text = page_text(raw)
    LAST_CTX["ctx"] = f"[μέγεθος σελίδας {len(raw)} χαρ., h1: {'ναι' if '<h1' in raw.lower() else 'όχι'}] " + text[:250]
    low = text[:1500].lower()
    if len(raw) < 3000 and any(w in low for w in BLOCKED):
        return None, "μπλοκάρει την αυτόματη πρόσβαση"
    oos = any(w in low for w in UNAVAILABLE)
    if oos and store not in KEEP_PRICE_WHEN_OOS:
        return None, "unavailable"
    okst = "ok (χωρίς απόθεμα online)" if oos else "ok"
    pats = list(STORE_RULES.get(store, {}).get(unit, []))
    if unit == "kg":
        pats.append(NUM + r"\s*€\s*/\s*κιλ")
    for pat in pats:
        for m in re.finditer(pat, text):
            v = to_float(m.group(1))
            if v:
                LAST_CTX["disc"] = detect_discount(text, m, v)
                # Μασούτης σε προσφορά: «2.65€ 2.15€» -> η δεύτερη είναι η τελική τιμή
                if store == "mas" and unit == "τεμ":
                    nxt = re.match(r"\s*" + NUM + r"\s*€(?!\s*/)", text[m.end():m.end() + 20])
                    if nxt and to_float(nxt.group(1)) and to_float(nxt.group(1)) < v:
                        new = to_float(nxt.group(1))
                        p = pct_off(v, new)
                        if p: LAST_CTX["disc"] = max(LAST_CTX["disc"] or 0, p)
                        v = new
                LAST_CTX["ctx"] = _ctx(text, m)
                return v, okst
    if unit == "τεμ":
        v = from_jsonld(raw) or from_meta(raw)
        if v:
            LAST_CTX["ctx"] = "(από τα δομημένα δεδομένα της σελίδας)"
            return v, okst
    for m in re.finditer(FIRST_EURO, text):
        v = to_float(m.group(1))
        if v:
            LAST_CTX["ctx"] = _ctx(text, m)
            return v, okst
    return None, "notfound"

_browser = None
def render(url):
    """Αν η σελίδα φτιάχνεται με JavaScript, την ανοίγει σε κανονικό browser."""
    global _browser
    try:
        from playwright.sync_api import sync_playwright
        if _browser is None:
            _browser = sync_playwright().start().chromium.launch()
        page = _browser.new_page(locale="el-GR", user_agent=HEADERS["User-Agent"])
    except Exception:
        return None
    try:
        page.goto(url, timeout=TIMEOUT * 1000, wait_until="networkidle")
        return page.content()
    except Exception:
        return None
    finally:
        page.close()

def fetch(url):
    if requests is None:
        return None, "error"
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}"
        r.encoding = r.encoding or "utf-8"
        return r.text, "ok"
    except Exception as e:
        return None, type(e).__name__

def get_price(url, store, unit):
    """Διαβάζει μία σελίδα προϊόντος. Επιστρέφει (τιμή, κατάσταση, τι διάβασε)."""
    LAST_CTX["ctx"] = ""; LAST_CTX["disc"] = None
    raw, st = fetch(url)
    price, status = (extract(raw, store, unit) if raw else (None, st))
    if price is None and status == "notfound" or (raw is None and price is None):
        rendered = render(url)
        if rendered:
            price, status = extract(rendered, store, unit)
    time.sleep(DELAY_SECONDS)
    return price, status, LAST_CTX["ctx"], (LAST_CTX["disc"] if price else None)

def candidates(p, store_id):
    """Οι συσκευασίες που ελέγχουμε σε ένα κατάστημα, από τη μεγαλύτερη στη μικρότερη."""
    opts = (p.get("options") or {}).get(store_id)
    if opts:
        return sorted([o for o in opts if o.get("url")], key=lambda o: -float(o.get("size", 0)))
    url = (p.get("urls") or {}).get(store_id, "").strip()
    return [{"url": url}] if url else []

def fmt_unit(v, per):
    return f"{v:.3f} €/{per}" if v < 1 else f"{v:.2f} €/{per}"

def main():
    with open("products.json", encoding="utf-8") as f:
        cfg = json.load(f)
    old = {}
    if os.path.exists("prices.json"):
        try:
            with open("prices.json", encoding="utf-8") as f:
                old = {p["id"]: p for p in json.load(f).get("products", [])}
        except Exception:
            old = {}

    stores = cfg["stores"]
    out, report = [], []
    for p in cfg["products"]:
        prices, notes, packs, stock, disc = {}, {}, {}, {}, {}
        per, ref = p.get("per"), p.get("ref")
        for s in stores:
            sid = s["id"]
            cands = candidates(p, sid)
            if not cands:
                prices[sid] = None
                continue
            chosen, fallback, last = None, None, (None, "notfound", "", None)
            # Η μεγαλύτερη συσκευασία με απόθεμα online. Αν καμία δεν έχει, η μεγαλύτερη που δείχνει τιμή.
            for o in cands:
                price, status, ctx, dsc = get_price(o["url"], sid, p["unit"])
                last = (price, status, ctx, dsc)
                if price is None:
                    continue
                if "χωρίς απόθεμα" not in status:
                    chosen = (o, price, status, ctx, dsc)
                    break
                if fallback is None:
                    fallback = (o, price, status, ctx, dsc)
            chosen = chosen or fallback

            if chosen:
                o, pack_price, status, ctx, dsc = chosen
                value = pack_price
                if dsc:
                    disc[sid] = dsc
                    status += f" · έκπτωση -{dsc}%"
                if "χωρίς απόθεμα" in status:
                    stock[sid] = False
                if per and ref and o.get("size"):
                    unit_price = pack_price / float(o["size"])
                    # Για το συνολικό καλάθι: κόστος για την ίδια ποσότητα σε όλα τα καταστήματα
                    value = round(unit_price * float(ref), 2)
                    packs[sid] = {"label": o.get("label", ""), "size": o["size"],
                                  "price": pack_price, "per_unit": round(unit_price, 4)}
                    status += f" · {o.get('label', '')}"
                adj = (p.get("adjust") or {}).get(sid)
                if adj:
                    value = round(value * float(adj.get("factor", 1)), 2)
                    status += f" · {adj.get('note', 'προσαρμοσμένη τιμή')}"
                    notes[sid] = adj.get("note", "")
            else:
                value, status, ctx = None, last[1], last[2]
                if status != "unavailable":
                    prev = (old.get(p["id"], {}).get("prices") or {}).get(sid)
                    if prev:
                        value, status = prev, f"κράτησα την προηγούμενη τιμή ({status})"
                        pp = (old.get(p["id"], {}).get("packs") or {}).get(sid)
                        if pp:
                            packs[sid] = pp
            prices[sid] = value
            pk = packs.get(sid)
            report.append((p["name"], s["name"], pk["price"] if pk else value,
                           fmt_unit(pk["per_unit"], per) if pk else "", status, ctx))
        item = {"id": p["id"], "name": p["name"], "cat": p.get("cat", ""),
                "unit": p["unit"], "prices": prices, "notes": notes, "stock": stock, "disc": disc}
        if per and ref:
            item.update({"per": per, "ref": ref, "packs": packs})
        if p.get("skl"):
            item["skl"] = p["skl"]   # link Σκλαβενίτη για το 🔎 της εφαρμογής (χωρίς τιμή)
        out.append(item)

    now = datetime.datetime.now(ZoneInfo("Europe/Athens")).strftime("%d/%m/%Y %H:%M")
    with open("prices.json", "w", encoding="utf-8") as f:
        json.dump({"updated": now, "stores": stores, "products": out}, f, ensure_ascii=False, indent=1)

    lines = ["## Αποτελέσματα ενημέρωσης τιμών", "", f"Ώρα: {now}", "",
             "| Προϊόν | Σούπερ μάρκετ | Τιμή | Ανά μονάδα | Κατάσταση |", "|---|---|---|---|---|"]
    for name, store, price, unit_txt, status, ctx in report:
        lines.append(f"| {name} | {store} | {'%.2f €' % price if price else '—'} | {unit_txt} | {status} |")
    lines += ["", "### Λεπτομέρειες (τι «διάβασε» το πρόγραμμα)", ""]
    for name, store, price, unit_txt, status, ctx in report:
        clean = (ctx or "").replace("|", "/").replace("`", "'")
        lines.append(f"- **{name} – {store}:** `{clean}`")
    summary = "\n".join(lines)
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(summary + "\n")

if __name__ == "__main__":
    main()
