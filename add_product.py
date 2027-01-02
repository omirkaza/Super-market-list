# -*- coding: utf-8 -*-
"""
Διαβάζει τη φόρμα «Νέο προϊόν» (GitHub issue), ελέγχει τα links και:
 - είτε προσθέτει νέο προϊόν στο products.json (το όνομα το βρίσκει από τη σελίδα),
 - είτε, αν έχει συμπληρωθεί το «Υπάρχον προϊόν», προσθέτει τα νέα σούπερ μάρκετ σε αυτό.
Γράφει reply.md (απάντηση στο issue) και outputs για το workflow.
"""
import json, os, re, unicodedata, html as htmllib
from urllib.parse import urlparse

ALLOWED = {"mas": "masoutis.gr", "ab": "ab.gr", "mym": "mymarket.gr"}
STORE_NAMES = {"mas": "Μασούτης", "ab": "ΑΒ", "mym": "My market"}
LABELS = {"mas": "Link Μασούτη", "ab": "Link ΑΒ Βασιλόπουλου", "mym": "Link My market"}
SKL_LABEL = "Link Σκλαβενίτη (προαιρετικό)"   # μόνο για το 🔎 της εφαρμογής, όχι για τιμές
_SRC = "αβγδεζηθικλμνξοπρστυφχψωάέήίόύώϊϋΐΰς"
_DST = ["a","v","g","d","e","z","i","th","i","k","l","m","n","x","o","p","r","s","t","y","f","ch","ps","o",
        "a","e","i","i","o","y","o","i","y","i","y","s"]
GREEK = str.maketrans(dict(zip(_SRC, _DST)))
GENERIC = ("online supermarket", "masoutis", "mymarket", "σκλαβενιτης", "ab βασιλόπουλος", "αρχική")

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

def clean_skl(v):
    """Κρατά μόνο το link του Σκλαβενίτη (ακόμα κι αν επικολλήθηκε μαζί με άλλο κείμενο)."""
    v = (v or "").strip()
    if not v:
        return ""
    m = re.search(r"https?://(?:www\.)?sklavenitis\.gr/[^\s<>\"']*", v, re.I)
    if not m:
        raise ValueError(f"Το link «{v}» δεν είναι από το sklavenitis.gr.")
    return re.sub(r"^http:", "https:", m.group(0), flags=re.I).rstrip("=")


def name_from_html(raw):
    """Όνομα προϊόντος: πρώτα από την επικεφαλίδα (<h1>), μετά από og:title / <title>.
    Αγνοεί γενικούς τίτλους όπως «Online SuperMarket | Masoutis»."""
    cands = [re.sub(r"(?s)<[^>]+>", " ", m.group(1)) for m in re.finditer(r"(?is)<h1[^>]*>(.*?)</h1>", raw)]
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
    if not name:   # σελίδα που φτιάχνεται με JavaScript (π.χ. Μασούτης): άνοιγμα σε κανονικό browser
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

def known_urls(p):
    known = set((p.get("urls") or {}).values())
    for opts in (p.get("options") or {}).values():
        known |= {o.get("url") for o in opts}
    return {u for u in known if u}

def out(k, v):
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"{k}={v}\n")

def reply(text, added=False, name=""):
    open("reply.md", "w", encoding="utf-8").write(text)
    out("added", "yes" if added else "no")
    if name:
        out("name", re.sub(r"[\r\n]", " ", name))

def save(cfg):
    with open("products.json", "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)

def main():
    body = os.environ.get("ISSUE_BODY", "")
    with open("products.json", encoding="utf-8") as f:
        cfg = json.load(f)
    try:
        urls = {s: clean_url(section(body, LABELS[s]), s) for s in ALLOWED}
        skl = clean_skl(section(body, SKL_LABEL))
    except ValueError as e:
        return reply(f"❌ {e}\n\nΔοκίμασε ξανά με το σωστό link.")
    existing_id = section(body, "Υπάρχον προϊόν").strip()
    if not any(urls.values()) and not (existing_id and skl):
        return reply("❌ Δεν έβαλες κανένα link. Χρειάζεται τουλάχιστον ένα από Μασούτη, ΑΒ ή My market.")

    # ---------- Νέα σούπερ μάρκετ σε υπάρχον προϊόν ----------
    if existing_id:
        p = next((x for x in cfg["products"] if x["id"] == existing_id), None)
        if not p:
            return reply(f"❌ Δεν βρέθηκε το προϊόν «{existing_id}». Πάτα ξανά «🔗 + σούπερ μάρκετ» από την εφαρμογή.")
        if p.get("options") and any(urls.values()):
            return reply(f"ℹ️ Το **{p['name']}** συγκρίνεται ανά μεζούρα με πολλές συσκευασίες. "
                         "Αυτά τα links τα προσθέτουμε χειροκίνητα, στείλ' τα στη συνομιλία μας.")
        for other in cfg["products"]:
            if other is p:
                continue
            clash = [u for u in urls.values() if u and u in known_urls(other)]
            if clash:
                return reply(f"❌ Το link υπάρχει ήδη σε άλλο προϊόν: **{other['name']}**.")
        if not p.get("options"):
            p.setdefault("urls", {s: "" for s in ALLOWED})
        added, replaced = [], []
        for s, u in urls.items():
            if not u or p["urls"].get(s) == u:
                continue
            (replaced if p["urls"].get(s) else added).append(STORE_NAMES[s])
            p["urls"][s] = u
        if skl and p.get("skl") != skl:
            (replaced if p.get("skl") else added).append("Σκλαβενίτης (link)")
            p["skl"] = skl
        if not added and not replaced:
            return reply(f"ℹ️ Το **{p['name']}** έχει ήδη αυτά τα links. Δεν άλλαξε τίποτα.")
        save(cfg)
        lines = [f"✅ Ενημερώθηκε: **{p['name']}**", ""]
        if added: lines.append(f"Νέα σούπερ μάρκετ: {', '.join(added)}")
        if replaced: lines.append(f"Άλλαξε το link για: {', '.join(replaced)}")
        lines += ["", "Οι τιμές ενημερώθηκαν. Θα το δεις στην εφαρμογή σε 1–3 λεπτά."]
        return reply("\n".join(lines), True, p["name"])

    # ---------- Νέο προϊόν ----------
    for p in cfg["products"]:
        if any(u and u in known_urls(p) for u in urls.values()):
            return reply(f"ℹ️ Το προϊόν υπάρχει ήδη: **{p['name']}**. Το βρίσκεις στο **➕ Προσθήκη → Τα προϊόντα μου**.")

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

    item = {"id": pid, "name": name, "cat": cat, "unit": unit, "urls": urls}
    if skl:
        item["skl"] = skl
    cfg["products"].append(item)
    save(cfg)
    stores = [STORE_NAMES[s] for s in ALLOWED if urls[s]] + (["Σκλαβενίτης (link για το 🔎)"] if skl else [])
    reply(f"✅ Προστέθηκε: **{name}** ({cat}{', χύμα/κιλό' if unit == 'kg' else ''})\n\n"
          f"Σούπερ μάρκετ: {', '.join(stores)}\n\n"
          "Οι τιμές ενημερώθηκαν. Άνοιξε την εφαρμογή → **➕ Προσθήκη → Τα προϊόντα μου** για να το βάλεις στη λίστα σου.",
          True, name)

if __name__ == "__main__":
    main()
