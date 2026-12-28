"""Δοκιμάζει τρόπους πρόσβασης στον Σκλαβενίτη από το GitHub, καθώς και
την αυτόματη εύρεση προϊόντος μέσω της αναζήτησης του site.
Τα αποτελέσματα εμφανίζονται σε πίνακα στη σελίδα του Action."""
import os, re, time
from urllib.parse import quote

URL = "https://www.sklavenitis.gr/eidi-proinoy-rofimata/kafedes-rofimata-afepsimata"
SEARCH = "https://www.sklavenitis.gr/apotelesmata-anazitisis/?Query=" + quote("fage total 2%")
EKAT = "https://e-katanalotis.gov.gr/"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HDR = {"User-Agent": UA, "Accept-Language": "el-GR,el;q=0.9,en;q=0.8",
       "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
BLOCK = ["δεν λειτουργεί προσωρινά", "Just a moment", "Access denied", "cf-chl"]


def verdict(status, html):
    html = html or ""
    if any(b in html for b in BLOCK):
        return "❌ μπλοκαρισμένο"
    prices = re.findall(r"\d+,\d{2}\s*€", html)
    if status == 200 and len(prices) >= 3:
        return f"✅ ΔΟΥΛΕΥΕΙ ({len(prices)} τιμές)"
    return f"❌ status {status}, {len(prices)} τιμές"


def titles(html):
    t = re.findall(r'product__title[^>]*>\s*<a[^>]*>\s*([^<]+?)\s*<', html or "")
    if not t:
        pairs = re.findall(r'<a[^>]+href="/[^"]+"[^>]*>\s*([^<]{8,140}?)\s*</a>', html or "")
        t = [x for x in pairs if "FAGE" in x.upper()]
    return t


def m_requests(url):
    import requests
    r = requests.get(url, headers=HDR, timeout=30)
    return r.status_code, r.text


def m_curl_cffi(url):
    from curl_cffi import requests as cr
    r = cr.get(url, headers={"Accept-Language": HDR["Accept-Language"]},
               impersonate="chrome", timeout=30)
    return r.status_code, r.text


def m_cloudscraper(url):
    import cloudscraper
    s = cloudscraper.create_scraper(browser={"browser": "chrome", "platform": "windows"})
    r = s.get(url, timeout=30)
    return r.status_code, r.text


def m_playwright(url, stealth=False):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True,
                              args=["--disable-blink-features=AutomationControlled"])
        ctx = b.new_context(user_agent=UA, locale="el-GR", timezone_id="Europe/Athens",
                            viewport={"width": 1366, "height": 900})
        page = ctx.new_page()
        if stealth:
            page.add_init_script(
                "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});")
        resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
        time.sleep(8)
        html = page.content()
        st = resp.status if resp else 0
        b.close()
        return st, html


METHODS = [
    ("1. Απλό αίτημα (requests)", m_requests),
    ("2. Μίμηση Chrome (curl_cffi)", m_curl_cffi),
    ("3. cloudscraper", m_cloudscraper),
    ("4. Κανονικός browser (Playwright)", m_playwright),
    ("5. Browser + απόκρυψη αυτοματισμού", lambda u: m_playwright(u, True)),
]


def run():
    rows, working = [], []
    for name, fn in METHODS:
        try:
            st, html = fn(URL)
            v = verdict(st, html)
            if v.startswith("✅"):
                working.append((name, fn))
        except Exception as e:
            v = f"⚠️ σφάλμα: {type(e).__name__}"
        rows.append((name, v))

    if working:
        name, fn = working[0]
        try:
            st, html = fn(SEARCH)
            found = titles(html)
            v = (f"✅ {len(found)} αποτελέσματα: " + "; ".join(found[:3])) if found \
                else f"❌ status {st}, δεν βρέθηκαν προϊόντα"
        except Exception as e:
            v = f"⚠️ σφάλμα: {type(e).__name__}"
        rows.append((f"6. Αυτόματη αναζήτηση «FAGE Total 2%» (με μέθοδο {name[:2]})", v))
    else:
        rows.append(("6. Αυτόματη αναζήτηση", "— δεν δοκιμάστηκε (καμία μέθοδος δεν πέρασε)"))

    try:
        st, html = m_requests(EKAT)
        rows.append(("7. e-katanalotis (κρατική πλατφόρμα)",
                     "✅ προσβάσιμο" if st == 200 else f"❌ status {st}"))
    except Exception as e:
        rows.append(("7. e-katanalotis (κρατική πλατφόρμα)", f"⚠️ σφάλμα: {type(e).__name__}"))

    out = ["## 🧪 Δοκιμή πρόσβασης στον Σκλαβενίτη", "",
           "| Μέθοδος | Αποτέλεσμα |", "|---|---|"]
    out += [f"| {n} | {v} |" for n, v in rows]
    text = "\n".join(out)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    run()
