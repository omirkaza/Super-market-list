# -*- coding: utf-8 -*-
"""
Διαβάζει τη φόρμα «Νέο προϊόν» (GitHub issue), ελέγχει τα links,
βρίσκει το όνομα από τη σελίδα και προσθέτει το προϊόν στο products.json.
Γράφει reply.md (απάντηση στο issue) και outputs για το workflow.
"""
import json, os, re, unicodedata, html as htmllib
from urllib.parse import urlparse

ALLOWED = {"mas": "masoutis.gr", "ab": "ab.gr", "mym": "mymarket.gr"}
LABELS = {"mas": "Link Μασούτη", "ab": "Link ΑΒ Βασιλόπουλου", "mym": "Link My market"}
_SRC = "αβγδεζηθικλμνξοπρστυφχψωάέήίόύώϊϋΐΰς"
_DST = ["a","v","g","d","e","z","i","th","i","k","l","m","n","x","o","p","r","s","t","y","f","ch","ps","o",
        "a","e","i","i","o","y","o","i","y","i","y","s"]
GREEK = str.maketrans(dict(zip(_SRC, _DST)))

def section(body, label):
    """Παίρνει την τιμή ενός πεδίου της φόρμας («### Label» και από κάτω η τιμή)."""
    m = re.search(r"###\s*" + re.escape(label) + r"\s*\n+(.*?)(?=\n###|\Z)", body, re.S)
    v = (m.group(1).strip() if m else "")
    return "" if v in ("_No response_", "None") else v

def clean_url(u, store):
    u = u.strip().strip("<>").rstrip("=")
    if not u:
        return ""
    p = urlparse(u)
    host = p.netloc.lower()
    if p.scheme != "https" or not (host == ALLOWED[store] or host.endswith("." + ALLOWED[store])):
        raise ValueError(f"Το link «{u}» δεν είναι από το {ALLOWED[store]}.")
    return u

GENERIC = ("online supermarket", "masoutis", "mymarket", "σκλαβενιτης", "ab βασιλόπουλος", "αρχική")

def name_from_html(raw):
    """Βρίσκει το όνομα του προϊόντος: πρώτα από τον τίτλο της σελίδας (<h1>), μετά από og:title / <title>.
    Αγνοεί γενικούς τίτλους όπως «Online SuperMarket | Masoutis»."""
    cands = []
    for m in re.finditer(r"(?is)<h1[^>]*>(.*?)</h1>", raw):
        cands.append(re.sub(r"(?s)<[^>]+>", " ", m.group(1)))
    m = re.search(r'(?is)<meta[^>]+property="og:title"[^>]+content="([^"]+)"', raw)
    if m: cands.append(m.group(1))
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
    if m: cands.append(m.group(1))
    for c in cands:
        t = re.sub(r"\s+", " ", htmllib.unescape(c)).strip()
        parts = [x.strip() for x in t.split("|")]
        parts = [x for x in parts if x and x.lower() not in ("ab", "mymarket.gr", "masoutis", "σκλαβενιτης")]
        t = " ".join(parts).strip()
        if len(t) >= 4 and not any(g in t.lower() for g in GENERIC):
            return t[:120]
    return ""

def page_title(url):
    raw = ""
    try:
        import requests
        from collect import HEADERS, TIMEOUT
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.encoding = r.encoding or "utf-8"
        raw = r.text
    except Exception:
        pass
    name = name_from_html(raw)
    if not name:   # η σελίδα φτιάχνεται με JavaScript (π.χ. Μασούτης): άνοιγμα σε κανονικό browser
        try:
            from collect import render
            name = name_from_html(render(url) or "")
        except Exception:
            pass
    return name

def slug(name, existing):
    s = unicodedata.normalize("NFC", name.lower()).translate(GREEK)
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:50] or "proion"
    base, i = s, 2
    while s in existing:
        s, i = f"{base}-{i}", i + 1
    return s

def out(k, v):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"{k}={v}\n")

def main():
    body = os.environ.get("ISSUE_BODY", "")
    with open("products.json", encoding="utf-8") as f:
        cfg = json.load(f)
    try:
        urls = {s: clean_url(section(body, LABELS[s]), s) for s in ALLOWED}
    except ValueError as e:
        open("reply.md", "w", encoding="utf-8").write(f"❌ {e}\n\nΔοκίμασε ξανά με το σωστό link.")
        out("added", "no"); return
    if not any(urls.values()):
        open("reply.md", "w", encoding="utf-8").write("❌ Δεν έβαλες κανένα link. Χρειάζεται τουλάχιστον ένα.")
        out("added", "no"); return

    # Υπάρχει ήδη;
    for p in cfg["products"]:
        known = set((p.get("urls") or {}).values())
        for opts in (p.get("options") or {}).values():
            known |= {o.get("url") for o in opts}
        if any(u and u in known for u in urls.values()):
            open("reply.md", "w", encoding="utf-8").write(f"ℹ️ Το προϊόν υπάρχει ήδη: **{p['name']}**. Το βρίσκεις στο **➕ Προσθήκη → Τα προϊόντα μου**.")
            out("added", "no"); return

    name = section(body, "Όνομα (προαιρετικό)")
    if not name:
        for s in ("mas", "mym", "ab"):
            if urls[s]:
                name = page_title(urls[s])
                if name:
                    break
    if not name:   # εφεδρικά: από το ίδιο το link
        u = next(v for v in urls.values() if v)
        name = re.sub(r"[-_]+", " ", urlparse(u).path.rstrip("/").split("/")[-1]).strip().capitalize()
    name = (name or "Νέο προϊόν")[:120]
    unit = "kg" if re.search(r"-\s*\[x\]\s*Χύμα", body, re.I) else "τεμ"
    cat = section(body, "Κατηγορία") or "Άλλο"
    pid = slug(name, {p["id"] for p in cfg["products"]})

    cfg["products"].append({"id": pid, "name": name, "cat": cat, "unit": unit, "urls": urls})
    with open("products.json", "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)

    stores = [n for s, n in (("mas", "Μασούτης"), ("ab", "ΑΒ"), ("mym", "My market")) if urls[s]]
    open("reply.md", "w", encoding="utf-8").write(
        f"✅ Προστέθηκε: **{name}** ({cat}{', χύμα/κιλό' if unit == 'kg' else ''})\n\n"
        f"Σούπερ μάρκετ: {', '.join(stores)}\n\n"
        "Οι τιμές ενημερώθηκαν. Άνοιξε την εφαρμογή → **➕ Προσθήκη → Τα προϊόντα μου** για να το βάλεις στη λίστα σου.")
    out("added", "yes")
    out("name", re.sub(r"[\r\n]", " ", name))

if __name__ == "__main__":
    main()
