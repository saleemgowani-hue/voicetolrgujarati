"""SN Voice LR - bolkar Transport LR (Bilty) bharein.
Mic -> Whisper (Hindi) -> Claude (fields) -> editable form -> SQLite -> PDF."""
import io, json, re, sqlite3, difflib, datetime as dt
import pandas as pd
import re
import streamlit as st
from reportlab.lib.pagesizes import A4, landscape
from reportlab.pdfgen import canvas

st.set_page_config(page_title="SN Voice LR", page_icon="🚚", layout="centered")
try:
    S = dict(st.secrets)
except Exception:
    S = {}
import os
PW_ROW = "__APP_PASSWORD__"   # Supabase mein password ka hash isi naam ki row mein (LR list mein nahi dikhti)
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lr.db")

# ---------- database ----------
def db():
    c = sqlite3.connect(DB)
    c.execute("create table if not exists parties(name text primary key)")
    c.execute("create table if not exists settings(k text primary key, v text)")
    c.execute("create table if not exists kv(k text primary key, v text, updated text)")
    c.execute("""create table if not exists lr(id integer primary key autoincrement,
        lr_no text, date text, consignor text, consignee text, frm text, to_ text,
        truck text, packages text, packing text, descr text, weight text, cweight text,
        ftype text, freight text, advance text, created text)""")
    have = [r[1] for r in c.execute("pragma table_info(lr)")]
    for col in ("rate", "stch", "gench", "value", "invoice", "items", "data", "updated"):
        if col not in have:
            c.execute(f"alter table lr add column {col} text")
    return c

def parties():
    with db() as c:
        return [r[0] for r in c.execute("select name from parties order by name")]

def cfg(key, default=""):
    """Pehle app ki Company Details (database), phir secrets.toml, phir default."""
    with db() as c:
        r = c.execute("select v from settings where k=?", (key,)).fetchone()
    return r[0] if r and r[0] not in (None, "") else str(S.get(key, default))

# ---------- LR storage (laptop: SQLite file | online: Supabase, taaki restart par LR na mitein) ----------
def _sb():
    u, k = str(S.get("SUPABASE_URL", "")).strip().rstrip("/"), str(S.get("SUPABASE_KEY", "")).strip()
    if not (u and k):
        return None
    h = {"apikey": k, "Content-Type": "application/json"}
    if not k.startswith("sb_"):   # purani (JWT) keys ko Authorization bhi chahiye; naye sb_secret_/sb_publishable_ keys ko nahi
        h["Authorization"] = "Bearer " + k
    return u, h

def sb_table():
    """Har customer ka alag table (Secrets: SUPABASE_TABLE = "lr_ahmedabad"). Na diya ho to purana 'lr_store'."""
    t = re.sub(r"[^a-z0-9_]+", "_", str(S.get("SUPABASE_TABLE", "") or "lr_store").strip().lower()).strip("_")[:50]
    return t if t and t[0].isalpha() else "lr_" + (t or "store")

def sb_create_sql():
    t = sb_table()
    return (f"create table if not exists public.{t} (\n  lr_no text primary key,\n  data text not null,\n"
            f"  updated timestamptz default now()\n);\nalter table public.{t} enable row level security;\n"
            f"grant all on table public.{t} to service_role;")

def storage_mode():
    return f"Supabase (online, surakshit) - table: {sb_table()}" if _sb() else "Is computer ki file (lr.db)"

def _chk(r):
    if r.status_code >= 400:
        if r.status_code == 404 or "PGRST205" in r.text or "does not exist" in r.text:
            raise RuntimeError(f"Supabase mein table '{sb_table()}' nahi mila. Supabase > SQL Editor mein ye Run karein (ek baar):\n\n```sql\n" + sb_create_sql() + "\n```")
        raise RuntimeError(f"Supabase {r.status_code}: {r.text[:300]}")

def lr_pack(d):
    o = {k: d.get(k, "") for k in KEYS + EXTRA + ["cweight", "date", "ftype", "wunit", "cunit"]}
    o["sign"] = bool(d.get("sign", True)); o["items"] = d.get("items") or []
    return o

def _from_row(r):
    if r.get("data"):
        d = json.loads(r["data"])
    else:   # purane LR (jo naye format se pehle save hue)
        d = {k: r.get(k) or "" for k in KEYS + ["date", "ftype"]}
        d["frm"], d["to"] = r.get("frm") or "", r.get("to_") or ""
        d["items"] = json.loads(r["items"]) if r.get("items") else [{"packages": r.get("packages") or "", "packing": r.get("packing") or "", "descr": r.get("descr") or ""}]
        d["sign"] = True
    d.setdefault("wunit", "KG"); d.setdefault("cunit", "KG")
    for k in KEYS + EXTRA + ["date", "ftype"]:
        d.setdefault(k, "")
    d["packages"], d["packing"], d["descr"] = items_summary(d["items"])
    d["_updated"] = r.get("updated") or r.get("created") or ""
    return d

def lr_all():
    """Saare saved LR, sabse naya pehle."""
    sb = _sb()
    if sb:
        import requests
        r = requests.get(sb[0] + f"/rest/v1/{sb_table()}?select=lr_no,data,updated&order=updated.desc&limit=2000", headers=sb[1], timeout=20)
        _chk(r)
        return [_from_row({"data": x["data"], "updated": x.get("updated")}) for x in r.json() if not str(x.get("lr_no", "")).startswith("__")]
    with db() as c:
        c.row_factory = sqlite3.Row
        rows = [dict(x) for x in c.execute("select * from lr order by coalesce(updated, created) desc, id desc")]
    return [_from_row(x) for x in rows]

def _norm_no(no):
    return str(no or "").strip().upper()

def lr_exists(no):
    n = _norm_no(no)
    return bool(n) and any(_norm_no(x["lr_no"]) == n for x in lr_all())

@st.cache_data(ttl=60, show_spinner=False)
def lr_numbers():
    """Live duplicate warning ke liye saved LR numbers (1 min cache, save par turant refresh)."""
    try:
        return {_norm_no(x["lr_no"]) for x in lr_all()}
    except Exception:
        return set()

def lr_save(d):
    """Naya LR jodta hai ya wahi LR number ho to usi ko update karta hai."""
    data = json.dumps(lr_pack(d), ensure_ascii=False)
    now = dt.datetime.now().isoformat(timespec="seconds")
    with db() as c:
        for p in (d["consignor"], d["consignee"]):
            c.execute("insert or ignore into parties values(?)", (p,))
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        r = requests.post(sb[0] + f"/rest/v1/{sb_table()}?on_conflict=lr_no", headers=h, timeout=20,
                          json={"lr_no": d["lr_no"], "data": data, "updated": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"})
        _chk(r)
        lr_numbers.clear()
        return
    cols = ["lr_no", "date", "consignor", "consignee", "frm", "to_", "truck", "packages", "packing", "descr",
            "weight", "cweight", "ftype", "freight", "advance", "value", "invoice"]
    vals = [wtxt(d, "weight") if c_ == "weight" else wtxt(d, "cweight") if c_ == "cweight" else d.get("to" if c_ == "to_" else c_, "") for c_ in cols]
    vals += [json.dumps(d.get("items") or [], ensure_ascii=False), data, now]
    with db() as c:
        row = c.execute("select id from lr where lr_no=?", (d["lr_no"],)).fetchone()
        if row:
            c.execute("update lr set " + ",".join(f"{x}=?" for x in cols + ["items", "data", "updated"]) + " where id=?", vals + [row[0]])
        else:
            c.execute(f"insert into lr({','.join(cols)},items,data,updated,created) values({','.join('?' * (len(cols) + 4))})", vals + [now])
    lr_numbers.clear()

def next_lr_no():
    pre = gcfg("GU_LR_PREFIX")
    try:
        nums = [int(m.group(1)) for x in lr_all() if x["lr_no"].startswith(pre) and (m := re.search(r"(\d+)$", x["lr_no"]))]
    except Exception:
        nums = []
    return f"{pre}{max(nums + [1000]) + 1}"

def match_party(name):
    if not name:
        return name
    p = parties()
    low = {x.lower(): x for x in p}
    m = difflib.get_close_matches(name.lower(), list(low), n=1, cutoff=0.75)
    return low[m[0]] if m else name

# ---------- voice + AI ----------
# Model band ho jaaye (404) to agle model par apne aap chala jaata hai
GEM_MODELS = [m for m in [S.get("GEMINI_MODEL"), "gemini-3.5-flash-lite", "gemini-flash-latest"] if m]

@st.cache_resource
def _gem():
    # client ko cache mein sambhal ke rakhte hain, warna request ke beech band ho jaata hai
    from google import genai
    return genai.Client(api_key=S["GEMINI_API_KEY"])

def _gen(**kw):
    last = None
    for m in GEM_MODELS:
        try:
            return _gem().models.generate_content(model=m, **kw)
        except Exception as e:
            last = e
            if "404" in str(e) or "NOT_FOUND" in str(e):
                continue
            raise
    raise last

def transcribe(audio_bytes, mime="audio/wav", name="voice.wav"):
    if S.get("GEMINI_API_KEY"):
        from google.genai import types
        r = _gen(contents=[
            "Transcribe this Hindi/Hinglish/Marathi/Gujarati transport LR dictation exactly. "
            "Write names in English letters, numbers as digits. Return only the text.",
            types.Part.from_bytes(data=audio_bytes, mime_type=mime)])
        return r.text.strip()
    from openai import OpenAI
    cl = OpenAI(api_key=S["OPENAI_API_KEY"])
    r = cl.audio.transcriptions.create(
        model="whisper-1", file=(name, audio_bytes), language="hi",
        prompt="Transport LR bilty: from, to, consignor, consignee, packages, wooden box, "
               "weight kg, freight, TBB, To Pay, Paid, truck number, advance")
    return r.text

PROMPT = """Extract transport LR (consignment note) fields from the spoken text (Hindi/Hinglish/Marathi/Gujarati/English).
Return ONLY a JSON object with these keys; use "" if not said, never guess:
lr_no, date (YYYY-MM-DD or ""), consignor, consignee, frm, to, truck (uppercase, no spaces, e.g. MH31AB1234),
items (LIST, one entry per different goods/item mentioned; each entry is an object with: packages (number), packing (e.g. wooden box, bori, drum), descr (goods name); example: "2 wooden box copper rod aur 5 bori chawal" gives two entries), weight (actual weight, number exactly as said, do NOT convert), wunit (unit of actual weight: "KG", "MT" (ton/tonne/metric ton) or "Fixed" if the weight is said to be fixed; "" if not said), cweight (charged weight, number exactly as said), cunit (unit of charged weight: "KG", "MT" or "Fixed"; "" if not said),
ftype (one of TBB, To Pay, Paid, or ""), freight (rupees number), advance (rupees number), value (declared value of goods as said, text, e.g. "As per challan" or an amount), invoice (INVOICE NUMBER(S) / bill number as text, exactly as said, e.g. INV-2456; several invoices separated by comma).
Also: c_gst (consignor GST number, uppercase, no spaces), e_gst (consignee GST number), rate (bhav/rate as said),
sc_chg (Sc charge rupees), labour (labour/hamali charge rupees), bilty (bilty charge rupees), gst_chg (GST charge rupees),
delivery ("GODOWN DELIVERY" or "DOOR DELIVERY" if said, else "").
Charged weight is not needed: put the weight in weight and leave cweight empty. If a weight has no unit said, leave its unit "". Write names in English letters. Text: """

def extract(text):
    if S.get("GEMINI_API_KEY"):
        from google.genai import types
        r = _gen(contents=PROMPT + text,
            config=types.GenerateContentConfig(response_mime_type="application/json"))
        raw = r.text
    else:
        import anthropic
        cl = anthropic.Anthropic(api_key=S["ANTHROPIC_API_KEY"])
        m = cl.messages.create(model=S.get("CLAUDE_MODEL", "claude-haiku-5-5"), max_tokens=500,
                               messages=[{"role": "user", "content": PROMPT + text}])
        raw = m.content[0].text
    raw = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
    return json.loads(raw)

# ---------- form state ----------
MAXI = 8   # ek LR mein max item lines
KEYS = ["lr_no", "consignor", "consignee", "frm", "to", "truck",
        "weight", "freight", "advance", "value", "invoice"]
def init():
    for k in KEYS:
        st.session_state.setdefault("f_" + k, "")
    st.session_state.setdefault("n_items", 1)
    for i in range(MAXI):
        for p in ("ipk", "ipack", "idesc"):
            st.session_state.setdefault(f"f_{p}_{i}", "")
    st.session_state.setdefault("f_ftype", "TBB")
    st.session_state.setdefault("f_date", now_ist().date())
    for k, v in extra_defaults().items():
        st.session_state.setdefault("f_" + k, v)
    if not st.session_state["f_lr_no"]:
        st.session_state["f_lr_no"] = next_lr_no()
    if not st.session_state["f_frm"]:
        st.session_state["f_frm"] = gcfg("GU_FROM")

LABEL = {"lr_no": "LR No.", "consignor": "Consignor", "consignee": "Consignee", "frm": "From", "to": "To",
         "truck": "Truck No.",
         "weight": "Weight Actual", "cweight": "Weight Charged", "freight": "Freight Rs.", "advance": "Advance",
         "value": "Value", "invoice": "Invoice No.",
         "c_gst": "Consignor GST", "e_gst": "Consignee GST", "rate": "Rate (ભાવ)", "sc_chg": "Sc Chg",
         "labour": "Labour Chg", "bilty": "Bilty Chg", "gst_chg": "GST Chg", "delivery": "Delivery", "clerk": "Booked by", "time": "Time"}
GU_HIDE = ("truck", "advance", "value", "invoice")   # Gujarati LR par ye nahi chhapte

def apply(d):
    """Sirf wahi fields bharta hai jo bole gaye; baaki jaise hain waise rehte hain."""
    filled = []
    for k in KEYS:
        v = str(d.get(k, "") or "").strip()
        if k in ("consignor", "consignee"):
            v = match_party(v)
        if v:
            st.session_state["f_" + k] = v
            filled.append(LABEL[k])
    for k in ("c_gst", "e_gst", "rate", "sc_chg", "labour", "bilty", "gst_chg"):
        v = str(d.get(k, "") or "").strip()
        if v:
            st.session_state["f_" + k] = v.upper().replace(" ", "") if k.endswith("gst") else v
            filled.append(LABEL[k])
    if str(d.get("delivery", "")).upper() in DELIVERY:
        st.session_state["f_delivery"] = str(d["delivery"]).upper()
        filled.append("Delivery")
    items = d.get("items")
    if not isinstance(items, list):
        items = []
    if not items and any(d.get(x) for x in ("packages", "packing", "descr")):
        items = [{"packages": d.get("packages", ""), "packing": d.get("packing", ""), "descr": d.get("descr", "")}]
    items = [it for it in items if isinstance(it, dict) and any(str(it.get(x, "") or "").strip() for x in ("packages", "packing", "descr"))][:MAXI]
    if items:
        st.session_state["n_items"] = len(items)
        for i in range(MAXI):
            it = items[i] if i < len(items) else {}
            st.session_state[f"f_ipk_{i}"] = str(it.get("packages", "") or "").strip()
            st.session_state[f"f_ipack_{i}"] = str(it.get("packing", "") or "").strip()
            st.session_state[f"f_idesc_{i}"] = str(it.get("descr", "") or "").strip()
        filled.append(f"Items ({len(items)})")
    w = str(d.get("weight", "") or "").strip() or str(d.get("cweight", "") or "").strip()
    u = str(d.get("wunit", "") or "").strip() or str(d.get("cunit", "") or "").strip()
    if w or u:
        st.session_state["f_weight"] = parse_wt(f"{w} {u}")[0]
        if "Weight Actual" not in filled:
            filled.append("Weight Actual")
    if d.get("ftype") in ("TBB", "To Pay", "Paid"):
        st.session_state["f_ftype"] = d["ftype"]
        filled.append("Freight type")
    try:
        if d.get("date"):
            st.session_state["f_date"] = dt.date.fromisoformat(d["date"])
    except ValueError:
        pass
    return filled

def num(x):
    try:
        return float(str(x).replace(",", "") or 0)
    except ValueError:
        return 0.0

def get_items(ss):
    out = []
    for i in range(int(ss.get("n_items", 1))):
        it = {"packages": str(ss.get(f"f_ipk_{i}", "")).strip(), "packing": str(ss.get(f"f_ipack_{i}", "")).strip(),
              "descr": str(ss.get(f"f_idesc_{i}", "")).strip()}
        if any(it.values()):
            out.append(it)
    return out

def parse_wt(text):
    """Actual Wt box ka text ('2 MT', '500 kg', '2.5 ton', 'Fixed', '5 MT fixed') ->
    (chhapne wala text, unit 'KG'/'MT'/'Fixed'). Unit na likha ho to KG."""
    t = str(text or "").strip()
    if not t:
        return "", "KG"
    low = t.lower()
    m = re.search(r"\d[\d,]*(?:\.\d+)?", t)
    n = m.group(0).replace(",", "") if m else ""
    fixed = "fix" in low
    low = re.sub(r"fix(ed)?", " ", low)   # '3mtfixed' jaisa likha ho to bhi MT pakde
    # number se chipka unit bhi chalega: 3MT, 3mt, 2.5ton, 500kg
    if re.search(r"(?<![a-z])(mt|m\.\s*t\.?|tons?|tonnes?|tn)(?![a-z])|टन", low):
        base = "MT"
    elif re.search(r"(kg|kgs|kilo|किलो)", low):
        base = "KG"
    else:
        base = "KG" if n else ""
    if fixed:
        return (f"{n} {base} FIXED".replace("  ", " ") if n else "FIXED"), "Fixed"
    return (f"{n} {base}" if n else t), (base or "KG")

def wtxt(d, which="weight"):
    """Chhapa jaane wala text. Actual: '2 MT', '500 KG', 'Fixed'. Charged: sirf unit - 'MT', 'KG' ya 'FIXED'."""
    wunit = d.get("wunit") or "KG"
    v = str(d.get("weight", "") or "").strip()
    if which == "weight":
        if wunit == "Fixed" and not v:
            return "FIXED"
        if v and not re.search(r"[A-Za-z\u0900-\u097F]", v):   # purane LR: sirf number + alag unit
            return f"{v} {wunit}"
        return v
    unit = d.get("cunit") or wunit
    if not v and unit != "Fixed":
        return ""
    return {"Fixed": "FIXED"}.get(unit, unit)

def items_summary(items):
    """DB / list / WhatsApp ke liye chhota saar."""
    pk = [it["packages"] for it in items if it["packages"]]
    try:
        total = f"{sum(float(x) for x in pk):g}" if pk else ""
    except ValueError:
        total = " + ".join(pk)
    packing = ", ".join(dict.fromkeys(it["packing"] for it in items if it["packing"]))
    descr = "; ".join(it["descr"] for it in items if it["descr"])
    return total, packing, descr

# ---------- QR code ----------
def lr_qr_text(d):
    """QR mein LR ki zaroori details (scan karne par text dikhta hai)."""
    try:
        dd = dt.date.fromisoformat(d["date"]).strftime("%d-%m-%Y")
    except ValueError:
        dd = d["date"]
    goods = "; ".join(" ".join(x for x in (it["packages"], it["packing"], it["descr"]) if x) for it in (d.get("items") or []))
    g = lambda k: str(d.get(k, "") or "")
    rows = [("LR No", g("lr_no")), ("Date", dd), ("From", g("frm")), ("To", g("to")), ("Consignor", g("consignor")),
            ("Consignee", g("consignee")), ("Goods", goods[:70]), ("Wt", wtxt(d)),
            ("Freight", (g("ftype") + " " + g("freight")).strip()), ("Total", f"{gu_total(d):.2f}")]
    return "\n".join(f"{k}: {v}" for k, v in rows if v)

import re, base64, hmac, hashlib, zlib

_F = ["lr_no", "date", "frm", "to", "consignor", "consignee", "truck", "weight", "cweight", "ftype",
      "freight", "advance", "rate", "stch", "gench", "value", "invoice"]

def _qr_secret():
    return str(S.get("QR_SECRET") or "sn-voice-lr").encode()

def _clean(x):
    return str(x or "").replace("\x1f", " ").replace("\x1e", " ").replace("\x1d", " ")

def lr_token(d, descr_max=None):
    """LR ki saari details ek chhote, signed token mein (database ke bina link se LR wapas ban jaata hai)."""
    items = d.get("items") or []
    rows = []
    for it in items:
        ds = _clean(it["descr"])
        rows.append("\x1f".join([_clean(it["packages"]), _clean(it["packing"]), ds[:descr_max] if descr_max else ds]))
    head = "\x1f".join(_clean(d.get(k, "")) for k in _F) + "\x1f" + ("1" if d.get("sign", True) else "0") + "\x1f" + _clean(d.get("wunit") or "KG") + "\x1f" + _clean(d.get("cunit") or "KG")
    head += "".join("\x1f" + _clean(d.get(k, "")) for k in EXTRA)
    raw = (head + "\x1d" + "\x1e".join(rows)).encode("utf-8")
    co = zlib.compressobj(9, zlib.DEFLATED, -15)
    comp = co.compress(raw) + co.flush()
    sig = hmac.new(_qr_secret(), comp, hashlib.sha256).digest()[:6]
    return base64.urlsafe_b64encode(sig + comp).decode().rstrip("=")

def lr_from_token(tok):
    b = base64.urlsafe_b64decode(tok + "=" * (-len(tok) % 4))
    sig, comp = b[:6], b[6:]
    if not hmac.compare_digest(sig, hmac.new(_qr_secret(), comp, hashlib.sha256).digest()[:6]):
        raise ValueError("signature galat")
    do = zlib.decompressobj(-15)
    raw = do.decompress(comp, 20000).decode("utf-8")
    head, _, rest = raw.partition("\x1d")
    p = head.split("\x1f")
    d = {k: p[i] if i < len(p) else "" for i, k in enumerate(_F)}
    d["sign"] = (p[len(_F)] != "0") if len(p) > len(_F) else True
    d["wunit"] = p[len(_F) + 1] if len(p) > len(_F) + 1 and p[len(_F) + 1] else "KG"
    d["cunit"] = p[len(_F) + 2] if len(p) > len(_F) + 2 and p[len(_F) + 2] else "KG"
    for i, k in enumerate(EXTRA):
        d[k] = p[len(_F) + 3 + i] if len(p) > len(_F) + 3 + i else ""
    items = []
    for r in rest.split("\x1e") if rest else []:
        q = (r.split("\x1f") + ["", "", ""])[:3]
        items.append({"packages": q[0], "packing": q[1], "descr": q[2]})
    d["items"] = items
    d["packages"], d["packing"], d["descr"] = items_summary(items)
    return d

def lr_qr_payload(d):
    """APP_URL ho to QR mein LR kholne ka link, warna LR ki details ka text."""
    base = str(cfg("APP_URL")).strip().rstrip("/")
    if base:
        if not base.startswith("http"):
            base = "https://" + base
        url = base + "/?lr=" + lr_token(d)
        if len(url) > 520:
            url = base + "/?lr=" + lr_token(d, descr_max=40)
        return url
    return lr_qr_text(d)

def pdf_name(d):
    """PDF ki file ka naam = Consignor + LR number + date (search karna aasaan)."""
    import unicodedata
    def clean(x, n):
        t = "".join(ch if (unicodedata.category(ch)[0] in "LMN" or ch in " .-_") else " " for ch in str(x or ""))
        return re.sub(r"\s+", " ", t).strip(" .")[:n]
    try:
        ds = dt.date.fromisoformat(str(d.get("date"))).strftime("%d-%m-%Y")
    except Exception:
        ds = ""
    return " ".join(x for x in (clean(d.get("consignor"), 50), clean(d.get("lr_no"), 20), ds) if x) + ".pdf"

def pdf_to_png(pdf_bytes):
    try:
        try:
            import pymupdf as fz
        except ImportError:
            import fitz as fz
        doc = fz.open(stream=pdf_bytes, filetype="pdf")
        return doc[0].get_pixmap(dpi=140).tobytes("png")
    except Exception:
        return None

def pdf_pages_png(pdf_bytes, dpi=220):
    """Print ke liye LR ke saare page (copies) PNG mein."""
    try:
        try:
            import pymupdf as fz
        except ImportError:
            import fitz as fz
        doc = fz.open(stream=pdf_bytes, filetype="pdf")
        return [pg.get_pixmap(dpi=dpi).tobytes("png") for pg in doc]
    except Exception:
        return []

def print_widget(pdf_bytes, auto=False, n=0, size=None):
    """🖨️ Seedha print: LR ki image browser ke print dialog mein khulti hai (computer aur mobile dono par)."""
    import base64 as _b64
    import streamlit.components.v1 as components
    pages = pdf_pages_png(pdf_bytes)
    if not pages:
        st.warning("Print ki image nahi bani - PDF download karke print karein.")
        return
    if not size:
        size = "A4 portrait" if gcfg("GU_PRINT_SIZE").strip().upper().startswith("A4") else "236mm 113mm"
    margin = "8mm" if size.startswith("A4") else "0"
    imgs = "".join(f'<img src="data:image/png;base64,{_b64.b64encode(pg).decode()}">' for pg in pages)
    components.html(f"""<!-- print {n} -->
<style>
  body {{ margin:0; font-family: sans-serif; }}
  #p {{ display:none; }}
  button {{ width:100%; padding:10px; font-size:16px; border-radius:8px; border:1px solid #2b4aa0; background:#eef3ff; color:#1d3a8a; cursor:pointer; }}
  @media print {{
    @page {{ size: {size}; margin: {margin}; }}
    button, .note {{ display:none !important; }}
    #p {{ display:block; }}
    #p img {{ width:100%; display:block; page-break-after:always; break-after:page; }}
    #p img:last-child {{ page-break-after:auto; break-after:auto; }}
  }}
</style>
<button onclick="go()">🖨️ Print {'dobara ' if auto else ''}karein</button>
<div id="p">{imgs}</div>
<script>
  function go() {{ window.focus(); window.print(); }}
  {"window.addEventListener('load', function(){ setTimeout(go, 300); });" if auto else ""}
</script>""", height=52)

def _qr(text):
    """QR banata hai reportlab ke apne encoder se (koi extra library nahi chahiye)."""
    from reportlab.graphics.barcode import qrencoder
    q = qrencoder.QRCode(None, qrencoder.QRErrorCorrectLevel.L)
    q.addData(text)
    q.make()
    return q

def qr_matrix(text):
    q = _qr(text)
    n = q.getModuleCount()
    return [[bool(q.isDark(r, c)) for c in range(n)] for r in range(n)]

def qr_png(text, box=12, border=4):
    from PIL import Image
    m = qr_matrix(text)
    n = len(m)
    im = Image.new("1", ((n + 2 * border) * box,) * 2, 1)
    px = im.load()
    for r, row in enumerate(m):
        for c, v in enumerate(row):
            if v:
                for y in range((r + border) * box, (r + border + 1) * box):
                    for x in range((c + border) * box, (c + border + 1) * box):
                        px[x, y] = 0
    buf = io.BytesIO()
    im.convert("L").save(buf, "PNG")
    return buf.getvalue()

SIGN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "signature.png")

# ---------- LR format: sirf Gujarati (Ahmedabad Transport Co. jaisa) ----------
FMT_GU = "Gujarati"

def lr_format():
    return FMT_GU

# Gujarati format ki company details (alag keys, taaki English format ki details na badlein)
GU_DEFAULTS = {
    "GU_COMPANY_EN": "Ahmedabad Transport Co. (Bhavnagar)",
    "GU_COMPANY_GU": "અમદાવાદ ટ્રાન્સપોર્ટ કું. (ભાવનગર)",
    "GU_TAGLINE": "...ટ્રાન્સપોર્ટ કોન્ટ્રાક્ટર એન્ડ કમીશન એજન્ટ...",
    "GU_ADDRESS": "હેડ ઓફિસ : લાતી કુવારાવાળો ખાંચો, સુતારવાડ, ભાવનગર-૩૬૪૦૦૧. ફોન : ઓ. (૦૨૭૮) ૨૪૨૪૨૭૨, ૨૫૧૬૭૦૩ મો. ૯૪૨૭૬૪૧૪૫૪ / ૯૪૨૯૫૫૪૧૬૬",
    "GU_JURIS": "Bhavnagar",
    "GU_TRANSPORTER_ID": "24ADLPP6283C3ZE",
    "GU_BANK1": "AXIS BANK : Lokhand Bazar, Bhavnagar.",
    "GU_BANK2": "A/c. No. 919020076931984 IFSC Code : UTIB0002576",
    "GU_NOTE": "નોંધ : તુટફુટ તથા લીકેજની જવાબદારી ટ્રાન્સપોર્ટ કં.ની રહેશે નહીં. પાછળ આપવામાં આવેલ નિયમોને અનુસરીને આ રસીદ આપવામાં આવે છે.",
    "GU_VATI": "અમદાવાદ ટ્રાન્સપોર્ટ કું. (ભાવનગર) વતી,",
    "GU_COPIES": "મોકલનાર કોપી",
    "GU_LR_PREFIX": "AHM - ",
    "GU_FROM": "AHMEDABAD",
    "GU_CLERK": "Chandanbhai",
    "GU_BILTY": "5",
    "GU_QR": "Haan",
    "GU_PRINT_SIZE": "LR",
}

def gcfg(k):
    return cfg(k, GU_DEFAULTS.get(k, ""))

# Gujarati LR ke extra fields (English format mein inki zaroorat nahi)
EXTRA = ["c_gst", "e_gst", "rate", "sc_chg", "labour", "bilty", "gst_chg", "delivery", "clerk", "time"]
DELIVERY = ["GODOWN DELIVERY", "DOOR DELIVERY"]

def now_ist():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) + dt.timedelta(hours=5, minutes=30)

def extra_defaults():
    return {"c_gst": "", "e_gst": "", "rate": "", "sc_chg": "", "labour": "", "bilty": gcfg("GU_BILTY"),
            "gst_chg": "", "delivery": DELIVERY[0], "clerk": gcfg("GU_CLERK"), "time": now_ist().strftime("%H:%M")}

def gu_total(d):
    return sum(num(d.get(k, "")) for k in ("freight", "sc_chg", "labour", "bilty", "gst_chg"))

def make_pdf(d):
    return make_pdf_gu(d)

_PDF_GU_SRC = r'''
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib.utils import ImageReader
try:
    from reportlab.pdfbase.ttfonts import shapeStr
except Exception:
    shapeStr = None
_FD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
GUJ_OK = False
try:
    pdfmetrics.registerFont(TTFont("Guj", os.path.join(_FD, "NotoSansGujarati-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Guj-Bold", os.path.join(_FD, "NotoSansGujarati-Bold.ttf")))
    GUJ_OK = True
except Exception:
    pass
GUJ_RE = re.compile(r"[઀-૿‌‍]+(?:\s+[઀-૿‌‍]+)*")

def make_pdf_gu(d):
    OX, OY, K = 118, 158, 0.5
    PWg, PHg = 1340 * K, 640 * K
    BL = (0.13, 0.27, 0.62); LN = (0.25, 0.45, 0.78); OR = (0.93, 0.33, 0.13); RD = (0.86, 0.22, 0.10); INK = (0, 0, 0)
    X = lambda x: (x - OX) * K
    Y = lambda y: PHg - (y - OY) * K
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(PWg, PHg))

    def runs(s, bold, sz):
        lat = "Helvetica-Bold" if bold else "Helvetica"
        guj = "Guj-Bold" if bold else "Guj"
        out, i = [], 0
        for m in (GUJ_RE.finditer(s) if GUJ_OK else []):
            if m.start() > i:
                out.append((s[i:m.start()], lat))
            g = m.group()
            if shapeStr:
                try:
                    g = shapeStr(g, guj, sz)
                except Exception:
                    pass
            out.append((g, guj)); i = m.end()
        if i < len(s):
            out.append((s[i:], lat))
        return out

    def T(x, y, s, sz=19, bold=False, rgb=INK, al="l", maxw=None):
        s = str(s or "")
        if not s:
            return
        pt = sz * K
        while True:
            rr = runs(s, bold, pt)
            w = sum(pdfmetrics.stringWidth(t, f, pt) for t, f in rr)
            if not maxw or w <= maxw * K or pt <= 4:
                break
            pt -= 0.4
        x0 = X(x) - (w if al == "r" else w / 2 if al == "c" else 0)
        c.setFillColorRGB(*rgb)
        for t, f in rr:
            c.setFont(f, pt); c.drawString(x0, Y(y), t)
            x0 += pdfmetrics.stringWidth(t, f, pt)

    def L(x1, y1, x2, y2, w=1.3, rgb=LN):
        c.setStrokeColorRGB(*rgb); c.setLineWidth(w * K); c.line(X(x1), Y(y1), X(x2), Y(y2))

    def RR(x1, y1, x2, y2, r=0, fill=None, stroke=LN, w=1.3):
        if fill:
            c.setFillColorRGB(*fill)
        if stroke:
            c.setStrokeColorRGB(*stroke); c.setLineWidth(w * K)
        if r:
            c.roundRect(X(x1), Y(y2), (x2 - x1) * K, (y2 - y1) * K, r * K, stroke=1 if stroke else 0, fill=1 if fill else 0)
        else:
            c.rect(X(x1), Y(y2), (x2 - x1) * K, (y2 - y1) * K, stroke=1 if stroke else 0, fill=1 if fill else 0)

    def f2(v, zero=True):
        v = str(v or "").strip()
        if not v:
            return "0.00" if zero else ""
        try:
            return f"{float(v.replace(',', '')):.2f}"
        except ValueError:
            return v

    try:
        dd = dt.date.fromisoformat(d["date"]).strftime("%d/%m/%Y")
    except ValueError:
        dd = d["date"]
    wt = wtxt(d, "weight")
    if wt.endswith(" KG"):
        wt = wt[:-3]
    items = d.get("items") or []
    copies = [x.strip() for x in gcfg("GU_COPIES").split(",") if x.strip()] or [""]

    for copy in copies:
        c.setFillColorRGB(1, 1, 1); c.rect(0, 0, PWg, PHg, fill=1, stroke=0)
        RR(133, 172, 1442, 775, w=1.8)
        # ---- header (left) ----
        T(563, 191, f"Subject to {gcfg('GU_JURIS')} Jurisdiction", 12.5, False, BL, "c")
        L(462, 194, 664, 194, 0.8, BL)
        T(558, 233, gcfg("GU_COMPANY_EN"), 42, True, RD, "c", maxw=820)
        RR(320, 249, 796, 292, r=21, fill=OR, stroke=None)
        T(558, 281, gcfg("GU_COMPANY_GU"), 25, True, (1, 1, 1), "c", maxw=450)
        T(558, 314, gcfg("GU_TAGLINE"), 22, True, BL, "c", maxw=470)
        if copy:
            RR(810, 291, 967, 324, r=10, stroke=RD, w=2.2)
            T(888, 316, copy, 20, True, RD, "c", maxw=145)
        RR(137, 327, 980, 357, fill=(0.16, 0.2, 0.55), stroke=None)
        T(143, 348, gcfg("GU_ADDRESS"), 14.5, True, (1, 1, 1), maxw=832)
        # ---- header (right) table ----
        L(980, 172, 980, 358); L(1097, 193, 1097, 358)
        for yy in (237, 276, 316):
            L(980, yy, 1442, yy)
        L(980, 193, 1442, 193)
        for yy, lab, val, b in [(225, "બુકિંગ ઓફિસ :", d["frm"].upper(), False), (264, "To,", d["to"].upper(), False),
                                (304, "નંબર :", d["lr_no"], True), (342, "તારીખ :", (dd + "   " + str(d.get("time", ""))).strip(), False)]:
            T(1038, yy, lab, 20, True, BL, "c", maxw=110)
            T(1165, yy, val, 19, b, INK, maxw=270)
        L(133, 358, 1442, 358)
        # ---- consignor / consignee ----
        L(805, 358, 805, 440)
        T(143, 384, "મોકલનાર :", 20, True, BL)
        T(280, 381, d["consignor"].upper(), 20, True, INK, maxw=520)
        T(258, 413, d.get("c_gst", "").upper(), 19, False, INK, maxw=540)
        T(818, 390, "લેનાર :", 20, True, BL)
        T(1062, 383, d["consignee"].upper(), 20, True, INK, maxw=375)
        T(918, 414, (d.get("e_gst") or "NA").upper(), 19, False, INK, maxw=500)
        L(133, 440, 1442, 440)
        # ---- table ----
        for xx in (218, 893, 1035, 1168, 1305):
            L(xx, 440, xx, 697 if xx < 1100 else 690)
        L(133, 488, 1442, 488)
        T(178, 472, "દાગીના", 20, True, BL, "c", maxw=78)
        T(555, 470, "માલની વિગત પાર્ટીના જણાવ્યા મુજબ", 20, True, BL, "c", maxw=660)
        T(965, 470, "ભાવ", 20, True, BL, "c")
        T(1101, 472, "વજન આશરે", 20, True, BL, "c", maxw=125)
        T(1237, 472, "ભાડું", 20, True, BL, "c")
        T(1372, 476, (d.get("ftype") or "").upper(), 19, True, INK, "c", maxw=128)
        show_qr = gcfg("GU_QR").strip().lower() not in ("na", "nahi", "no", "0", "")
        y = 515; step = 19 if len(items) > 6 else 24
        tot_pk = 0.0; pk_ok = True
        for it in items:
            T(170, y, it["packages"], 19, False, INK, "c", maxw=90)
            T(275, y, (" ".join(x for x in (it["packing"], it["descr"]) if x)).upper(), 19, False, INK, maxw=520 if show_qr else 610)
            y += step
            try:
                tot_pk += float(it["packages"] or 0)
            except ValueError:
                pk_ok = False
        T(965, 513, d.get("rate", ""), 19, False, INK, "c", maxw=135)
        T(1090, 513, wt, 19, False, INK, "c", maxw=125)
        for yy, lab, k, z in [(513, "Freight", "freight", True), (537, "Sc Chg", "sc_chg", False), (561, "Labour Chg", "labour", True),
                              (586, "Bilty Chg", "bilty", True), (610, "GST Chg", "gst_chg", True)]:
            T(1218, yy, lab, 18.5, False, INK, "c")
            T(1362, yy, f2(d.get(k), z), 19, False, INK, "c", maxw=130)
        L(218, 652, 893, 652)
        L(1168, 645, 1442, 645)
        T(1237, 682, "ટોટલ", 25, True, BL, "c")
        T(1362, 684, f"{gu_total(d):.2f}", 19.5, False, INK, "c")
        if items and pk_ok and tot_pk:
            T(162, 684, f"{tot_pk:g}", 19, False, INK, "c")
        T(270, 685, d.get("delivery", ""), 20, True, INK, maxw=610)
        L(1168, 690, 1442, 690)
        T(1320, 706, d.get("clerk", ""), 17.5, False, INK, "c", maxw=230)
        if d.get("sign", True) and os.path.exists(SIGN):
            c.drawImage(ImageReader(SIGN), X(1180), Y(745), 240 * K, 36 * K, preserveAspectRatio=True, anchor="c", mask="auto")
        T(1236, 758, gcfg("GU_VATI"), 16.5, True, BL, "c", maxw=390)
        if show_qr:
            try:
                mat = qr_matrix(lr_qr_payload(d)); nq = len(mat); qs = 78.0; cq = qs / nq; qx, qy = 808, 567
                c.setFillColorRGB(0, 0, 0)
                for r_, row_ in enumerate(mat):
                    for k_, v_ in enumerate(row_):
                        if v_:
                            c.rect(X(qx + k_ * cq), Y(qy + (r_ + 1) * cq), cq * K + 0.15, cq * K + 0.15, stroke=0, fill=1)
            except Exception:
                pass
        # ---- footer ----
        L(133, 697, 1035, 697); L(1035, 690, 1035, 775); L(515, 697, 515, 742); L(133, 742, 1035, 742)
        T(142, 731, "Transporter ID : " + gcfg("GU_TRANSPORTER_ID"), 21, True, BL, maxw=365)
        T(770, 714, gcfg("GU_BANK1"), 16.5, True, BL, "c", maxw=500)
        T(770, 733, gcfg("GU_BANK2"), 16.5, True, BL, "c", maxw=500)
        T(142, 764, gcfg("GU_NOTE"), 15.5, True, BL, maxw=885)
        c.showPage()
    c.save()
    return buf.getvalue()
'''
exec(compile(_PDF_GU_SRC, 'pdf_gu_code', 'exec'), globals())

_PDF_SUM_SRC = r"""
def _gt(c, x, y, s, pt, bold=False, rgb=(0, 0, 0), al="l", maxw=None):
    s = str(s or "")
    if not s:
        return
    lat, guj = ("Helvetica-Bold", "Guj-Bold") if bold else ("Helvetica", "Guj")
    while True:
        rr, i = [], 0
        for m in (GUJ_RE.finditer(s) if GUJ_OK else []):
            if m.start() > i:
                rr.append((s[i:m.start()], lat))
            g = m.group()
            if shapeStr:
                try:
                    g = shapeStr(g, guj, pt)
                except Exception:
                    pass
            rr.append((g, guj)); i = m.end()
        if i < len(s):
            rr.append((s[i:], lat))
        w = sum(pdfmetrics.stringWidth(t, f, pt) for t, f in rr)
        if not maxw or w <= maxw or pt <= 4:
            break
        pt -= 0.3
    x0 = x - (w if al == "r" else w / 2 if al == "c" else 0)
    c.setFillColorRGB(*rgb)
    for t, f in rr:
        c.setFont(f, pt); c.drawString(x0, y, t)
        x0 += pdfmetrics.stringWidth(t, f, pt)

def make_summary_pdf(h, rows):
    from reportlab.lib.pagesizes import A4, landscape
    W, H = landscape(A4)
    BL = (0.13, 0.27, 0.62); LN = (0.25, 0.45, 0.78); RD = (0.86, 0.22, 0.10)
    buf = io.BytesIO(); c = canvas.Canvas(buf, pagesize=(W, H))
    M = 24; X0, X1 = M, W - M
    cols = [("રસીદ નં.", 0.085, "c"), ("વેપારીનું નામ", 0.225, "l"), ("ગામ", 0.10, "l"), ("નંગ", 0.05, "c"),
            ("કીલો ગ્રામ", 0.075, "c"), ("લારી ભાડું", 0.07, "r"), ("માલની વિગત", 0.165, "l"),
            ("રૂ.", 0.08, "r"), ("પૈસા", 0.045, "c"), ("રીમાર્ક", 0.105, "c")]
    xs = [X0]
    for _, f, _a in cols:
        xs.append(xs[-1] + f * (X1 - X0))
    RH, PER = 21, 19
    pages = [rows[i:i + PER] for i in range(0, len(rows), PER)] or [[]]
    try:
        dd = dt.date.fromisoformat(str(h.get("date"))).strftime("%d/%m/%Y")
    except ValueError:
        dd = str(h.get("date", ""))
    tn = sum(r["_nang"] for r in rows); tk = sum(r["_kg"] for r in rows)
    tl = sum(num(r["lari"]) for r in rows); tb = sum(r["bhadu"] for r in rows)
    def L(x1, y1, x2, y2, w=0.8):
        c.setStrokeColorRGB(*LN); c.setLineWidth(w); c.line(x1, y1, x2, y2)
    for pi, pr in enumerate(pages):
        last = pi == len(pages) - 1
        # ---- header ----
        _gt(c, X0, H - 32, gcfg("GU_ADDRESS"), 7.5, False, BL, maxw=X1 - X0 - 120)
        _gt(c, X1, H - 30, "No.  " + str(h.get("no", "")), 15, True, RD, "r")
        _gt(c, W / 2, H - 68, gcfg("GU_COMPANY_EN").upper(), 25, True, BL, "c", maxw=520)
        _gt(c, W / 2, H - 86, "* " + gcfg("GU_COMPANY_GU") + " *", 13, True, BL, "c", maxw=520)
        _gt(c, X1, H - 70, "તારીખ : " + dd, 11.5, True, BL, "r")
        if len(pages) > 1:
            _gt(c, X1, H - 86, f"Page {pi + 1}/{len(pages)}", 8.5, False, BL, "r")
        y = H - 112
        L(X0, y - 6, X1, y - 6, 0.6)
        _gt(c, X0, y, "ડ્રાઈવરનું નામ :", 11, True, BL)
        _gt(c, X0 + 92, y, h.get("driver", ""), 12, True, (0, 0, 0), maxw=200)
        _gt(c, X0 + 305, y, "ટ્રક નં. :", 11, True, BL)
        _gt(c, X0 + 357, y, str(h.get("truck", "")).upper(), 12, True, (0, 0, 0), maxw=140)
        _gt(c, X0 + 510, y, "સરનામું :", 11, True, BL)
        _gt(c, X0 + 565, y, str(h.get("route", "")).upper(), 12, True, (0, 0, 0), maxw=X1 - X0 - 565)
        # ---- table head ----
        top = y - 16; hy = top - 30
        c.setStrokeColorRGB(*LN); c.setLineWidth(1.2); c.rect(X0, hy, X1 - X0, top - hy)
        for i, (lab, _, _a) in enumerate(cols):
            cx = (xs[i] + xs[i + 1]) / 2
            if i == 7:
                _gt(c, (xs[7] + xs[9]) / 2, top - 11, "ભાડું", 10.5, True, BL, "c")
                L(xs[7], top - 15, xs[9], top - 15)
                _gt(c, cx, hy + 6, lab, 10, True, BL, "c")
            elif i == 8:
                _gt(c, cx, hy + 6, lab, 10, True, BL, "c")
            else:
                _gt(c, cx, hy + 11, lab, 10.5, True, BL, "c", maxw=xs[i + 1] - xs[i] - 4)
        # ---- rows ----
        nrow = PER if not last else max(len(pr), 1)
        bot = hy - RH * nrow - (RH + 2 if last else 0)
        c.setLineWidth(1.2); c.rect(X0, bot, X1 - X0, hy - bot)
        for i in range(1, len(cols)):
            L(xs[i], top if i not in (8,) else top - 15, xs[i], bot, 0.8)
        for k in range(1, nrow + 1):
            L(X0, hy - RH * k, X1, hy - RH * k, 0.5)
        for k, r in enumerate(pr):
            yy = hy - RH * k - 14.5
            rs, ps = (f"{r['bhadu']:.2f}".split(".") if r["bhadu"] else ("", ""))
            vals = [r["rasid"], r["name"], r["gam"], r["nang"], r["kilo"], (f"{num(r['lari']):.2f}" if str(r["lari"]).strip() else ""),
                    r["maal"], rs, ps, r["remark"]]
            for i, (v, (_, _f, al)) in enumerate(zip(vals, cols)):
                x = xs[i] + 4 if al == "l" else xs[i + 1] - 4 if al == "r" else (xs[i] + xs[i + 1]) / 2
                _gt(c, x, yy, v, 10.5, i in (0, 1), (0, 0, 0), al, maxw=xs[i + 1] - xs[i] - 6)
        if last:
            ty = bot + 7
            L(X0, bot + RH + 2, X1, bot + RH + 2, 1.2)
            _gt(c, xs[1] + 4, ty, f"ટોટલ  ({len(rows)} LR)", 11.5, True, BL)
            _gt(c, (xs[3] + xs[4]) / 2, ty, f"{tn:g}" if tn else "", 11, True, (0, 0, 0), "c")
            _gt(c, (xs[4] + xs[5]) / 2, ty, f"{tk:g}" if tk else "", 11, True, (0, 0, 0), "c")
            _gt(c, xs[6] - 4, ty, f"{tl:.2f}" if tl else "", 11, True, (0, 0, 0), "r")
            rs, ps = f"{tb:.2f}".split(".")
            _gt(c, xs[8] - 4, ty, rs, 11.5, True, (0, 0, 0), "r")
            _gt(c, (xs[8] + xs[9]) / 2, ty, ps, 11.5, True, (0, 0, 0), "c")
            sy = max(bot - 42, 18)
            _gt(c, X0 + 10, sy, "ડ્રાઈવરની સહી", 10.5, True, BL)
            _gt(c, X1 - 10, sy, gcfg("GU_VATI"), 10.5, True, BL, "r")
            if os.path.exists(SIGN):
                from reportlab.lib.utils import ImageReader
                c.drawImage(ImageReader(SIGN), X1 - 190, sy + 10, 170, 26, preserveAspectRatio=True, anchor="e", mask="auto")
        c.showPage()
    c.save()
    return buf.getvalue()
"""
exec(compile(_PDF_SUM_SRC, "pdf_sum_code", "exec"), globals())



# ---------- Summary sheet (ચલણ / truck ki LR list) ----------
CH_PREFIX = "__CH__"   # summary bhi LR wale table mein isi naam se (LR list mein nahi dikhti)

def kv_set(key, value):
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        _chk(requests.post(sb[0] + f"/rest/v1/{sb_table()}?on_conflict=lr_no", headers=h, timeout=20,
                           json={"lr_no": key, "data": value, "updated": now}))
        return
    with db() as c:
        c.execute("insert or replace into kv values(?,?,?)", (key, value, now))

def kv_list(prefix):
    sb = _sb()
    if sb:
        import requests
        r = requests.get(sb[0] + f"/rest/v1/{sb_table()}?select=lr_no,data,updated&lr_no=like.{prefix}*&order=updated.desc&limit=500",
                         headers=sb[1], timeout=20)
        _chk(r)
        return [(x["lr_no"], x["data"]) for x in r.json() if str(x["lr_no"]).startswith(prefix)]
    with db() as c:
        return [(k, v) for k, v in c.execute("select k, v from kv where k like ? order by updated desc", (prefix + "%",))]

def challans():
    out = []
    for _, v in kv_list(CH_PREFIX):
        try:
            out.append(json.loads(v))
        except Exception:
            pass
    return out

def next_challan_no(chs=None):
    nums = [int(m.group(1)) for c_ in (chs if chs is not None else challans()) if (m := re.search(r"(\d+)$", str(c_.get("no", ""))))]
    return str(max(nums) + 1) if nums else "1"

def challan_save(h):
    kv_set(CH_PREFIX + str(h["no"]).strip(), json.dumps(h, ensure_ascii=False))

def wt_kg(d):
    t = wtxt(d, "weight").upper()
    m = re.search(r"\d[\d,]*(?:\.\d+)?", t)
    if not m:
        return 0.0
    n = float(m.group(0).replace(",", ""))
    return n * 1000 if " MT" in t or t.endswith("MT") else (0.0 if "FIXED" in t and "KG" not in t else n)

def sum_rows(lrs):
    rows = []
    for d in lrs:
        pk, _, descr = items_summary(d.get("items") or [])
        w = wtxt(d, "weight")
        rows.append({"rasid": d["lr_no"], "name": (d.get("consignee") or "").upper(), "gam": (d.get("to") or "").upper(),
                     "nang": pk, "kilo": w[:-3] if w.endswith(" KG") else w, "lari": d.get("labour", ""),
                     "maal": descr.upper(), "bhadu": gu_total(d), "remark": (d.get("ftype") or "").upper(),
                     "_kg": wt_kg(d), "_nang": num(pk)})
    return rows

def prep_png(data, ink=None, max_w=700):
    """Logo/signature ki photo ko transparent PNG banata hai (light ya kaale background se)."""
    from PIL import Image, ImageFilter, ImageDraw
    im = Image.open(io.BytesIO(data))
    im.load()
    if im.width > 1100:
        im = im.resize((1100, int(im.height * 1100 / im.width)), Image.LANCZOS)
    if im.mode in ("RGBA", "LA") and im.getchannel("A").getextrema()[0] < 250:
        out = im.convert("RGBA")
    else:
        g = im.convert("L")
        mean = g.resize((1, 1), Image.BOX).getpixel((0, 0))
        if mean > 100:      # halka background (safed/copy ka kaagaz), gehri lakeer
            import numpy as np
            a = np.asarray(im.convert("RGB")).astype(np.float32)
            gg = a.mean(axis=2)
            gi = Image.fromarray(gg.astype(np.uint8))
            bg = np.asarray(gi.filter(ImageFilter.MaxFilter(23)).filter(ImageFilter.GaussianBlur(18))).astype(np.float32)
            al = np.clip((np.clip(bg - gg, 0, 255) - 38) / 45.0, 0, 1)
            al = al ** 0.7                               # halki lakeer thodi gehri
            strong = al > 0.8
            if ink:
                col = tuple(ink)                         # signature: tay kiya hua ink rang
            else:                                        # logo: photo ka apna rang (aam taur par kaala)
                col = tuple(int(x) for x in (np.median(a[strong], axis=0) if strong.sum() > 50 else (0, 0, 0)))
            out = Image.new("RGBA", im.size, col + (0,))
            out.putalpha(Image.fromarray((al * 255).astype(np.uint8)))
        else:               # kaala background, patli outline wali lakeer
            mask = g.point(lambda v: 255 if v > 8 else 0).filter(ImageFilter.MaxFilter(3))
            fl = mask.copy()
            ImageDraw.floodfill(fl, (0, 0), 128)
            filled = fl.point(lambda v: 0 if v == 128 else 255).filter(ImageFilter.MinFilter(3))
            alpha = filled.filter(ImageFilter.GaussianBlur(1.2))
            out = Image.new("RGBA", im.size, tuple(ink or (10, 25, 140)) + (0,))
            out.putalpha(alpha)
    box = out.getchannel("A").point(lambda v: 255 if v > 20 else 0).getbbox()
    if box:
        m = 6
        out = out.crop((max(0, box[0] - m), max(0, box[1] - m), min(out.width, box[2] + m), min(out.height, box[3] + m)))
    if out.width > max_w:
        out = out.resize((max_w, int(out.height * max_w / out.width)), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()

# ---------- WhatsApp par PDF bhejna (Meta WhatsApp Cloud API) ----------
def wa_ready():
    return bool(S.get("WA_TOKEN") and S.get("WA_PHONE_ID"))

def wa_number(raw):
    n = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return "91" + n if len(n) == 10 else n

def send_wa(pdf_bytes, fname, to, caption, summary):
    """PDF ko WhatsApp par bhejta hai. WA_TEMPLATE ho to approved template (kabhi bhi chalta hai),
    warna seedha document (sirf tab jab samne wale ne pichhle 24 ghante mein business number ko message kiya ho)."""
    import requests
    ver = S.get("WA_API_VERSION", "v25.0")
    base = f"https://graph.facebook.com/{ver}/{S['WA_PHONE_ID']}"
    head = {"Authorization": "Bearer " + str(S["WA_TOKEN"])}
    r = requests.post(base + "/media", headers=head, timeout=60,
                      data={"messaging_product": "whatsapp", "type": "application/pdf"},
                      files={"file": (fname, pdf_bytes, "application/pdf")})
    if r.status_code >= 300:
        raise RuntimeError("PDF upload fail: " + r.text[:300])
    media_id = r.json()["id"]
    to = wa_number(to)
    if S.get("WA_TEMPLATE"):
        msg = {"messaging_product": "whatsapp", "to": to, "type": "template",
               "template": {"name": S["WA_TEMPLATE"], "language": {"code": S.get("WA_LANG", "en")},
                            "components": [
                                {"type": "header", "parameters": [{"type": "document", "document": {"id": media_id, "filename": fname}}]},
                                {"type": "body", "parameters": [{"type": "text", "text": summary}]}]}}
    else:
        msg = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "document",
               "document": {"id": media_id, "filename": fname, "caption": caption}}
    r = requests.post(base + "/messages", headers=head, json=msg, timeout=60)
    if r.status_code >= 300:
        raise RuntimeError(r.text[:400])
    return r.json()

def wa_after_download(pdf_bytes, fname, to, caption, summary):
    try:
        send_wa(pdf_bytes, fname, to, caption, summary)
        st.session_state["msg2"] = ("success", f"PDF WhatsApp par {wa_number(to)} ko bhej diya gaya.")
    except Exception as e:
        st.session_state["msg2"] = ("error", f"WhatsApp par nahi gaya: {e}")

MIME = {"wav": "audio/wav", "mp3": "audio/mp3", "m4a": "audio/aac", "aac": "audio/aac",
        "ogg": "audio/ogg", "opus": "audio/ogg", "oga": "audio/ogg", "flac": "audio/flac"}

def do_fill():
    ss = st.session_state
    text = ss.get("spoken", "").strip()
    g = ss.get("audio_gen", 0)
    up, mic = ss.get(f"upl_{g}"), ss.get(f"mic_{g}")
    src = up or mic
    try:
        if not (S.get("GEMINI_API_KEY") or S.get("ANTHROPIC_API_KEY")):
            ss["msg"] = ("error", "API key nahi mili. .streamlit/secrets.toml mein GEMINI_API_KEY daalein, phir app dobara chalayein. Tab tak form haath se bhar sakte hain.")
            return
        if src is not None:
            data = src.getvalue()
            h = hash(data)
            if ss.get("last_audio") != h or not text:
                ext = (src.name.rsplit(".", 1)[-1].lower() if up else "wav")
                mime = MIME.get(ext, "audio/wav")
                fname = "voice." + ("ogg" if ext in ("opus", "oga") else ext)
                ss["spoken"] = text = transcribe(data, mime, fname)
                ss["last_audio"] = h
        if not text:
            ss["msg"] = ("warning", "Pehle bolein, audio file upload karein ya likhein.")
            return
        filled = apply(extract(text))
        hide = GU_HIDE
        empty = [LABEL[k] for k in KEYS if not ss["f_" + k] and k != "lr_no" and k not in hide]
        if not get_items(ss):
            empty.insert(0, "Items")
        if filled:
            m = f"{len(filled)} field bhare: " + ", ".join(filled) + "."
            if empty:
                m += " Baaki haath se bharein: " + ", ".join(empty) + "."
            ss["msg"] = ("success", m + " Check karke theek karein.")
        else:
            ss["msg"] = ("warning", "Awaaz/text mein koi field nahi mila. Form haath se bhar sakte hain, ya dobara bolkar dekhein.")
    except Exception as e:
        ss["msg"] = ("error", f"Error: {e}")

def add_item():
    if st.session_state["n_items"] < MAXI:
        st.session_state["n_items"] += 1

def del_item():
    n = st.session_state["n_items"]
    if n > 1:
        for p in ("ipk", "ipack", "idesc"):
            st.session_state[f"f_{p}_{n - 1}"] = ""
        st.session_state["n_items"] = n - 1

def save_current(d, auto=False):
    """LR ko save/update karta hai. auto=True: PDF download par apne aap."""
    ss = st.session_state
    no = str(d.get("lr_no", "")).strip()
    if not no or not d["consignor"] or not d["consignee"]:
        ss["msg2"] = ("warning" if auto else "error", "LR No, Consignor aur Consignee zaroori hain" + (" - isliye LR save nahi hua." if auto else "."))
        return False
    try:
        if lr_exists(no) and ss.get("edit_lr") != no:
            ss["msg2"] = ("error", f"LR {no} pehle se saved hai, naya save nahi hua. LR number badlein, ya 'Saved LR' se use edit karein.")
            return False
        was = ss.get("edit_lr") == no
        lr_save(d)
        ss["edit_lr"] = no
        ss["msg2"] = ("success", f"LR {no} " + ("update ho gaya." if was else "save ho gaya."))
        return True
    except Exception as e:
        ss["msg2"] = ("error", f"LR save nahi hua: {e}")
        return False

def print_cb(d):
    save_current(d, auto=True)
    st.session_state["do_print"] = st.session_state.get("print_n", 0) + 1
    st.session_state["print_n"] = st.session_state["do_print"]

def dl_cb(d, *wa):
    save_current(d, auto=True)
    if wa:
        wa_after_download(*wa)

def edit_lr_cb(d):
    ss = st.session_state
    for k in KEYS:
        ss["f_" + k] = str(d.get(k, "") or "")
    items = d.get("items") or []
    ss["n_items"] = max(1, min(len(items), MAXI))
    for i in range(MAXI):
        it = items[i] if i < len(items) else {}
        ss[f"f_ipk_{i}"] = str(it.get("packages", "") or "")
        ss[f"f_ipack_{i}"] = str(it.get("packing", "") or "")
        ss[f"f_idesc_{i}"] = str(it.get("descr", "") or "")
    ss["f_ftype"] = d.get("ftype") if d.get("ftype") in ("TBB", "To Pay", "Paid") else "TBB"
    ss["f_weight"] = wtxt(d, "weight")
    ss["f_sign"] = bool(d.get("sign", True))
    for k, v in extra_defaults().items():
        ss["f_" + k] = str(d.get(k) or "") if k in d else v
    try:
        ss["f_date"] = dt.date.fromisoformat(str(d.get("date")))
    except ValueError:
        ss["f_date"] = dt.date.today()
    ss["edit_lr"] = d["lr_no"]
    ss["page"] = "Naya LR"

def reset_form():
    st.session_state["edit_lr"] = None
    st.session_state["n_items"] = 1
    for i in range(MAXI):
        for p in ("ipk", "ipack", "idesc"):
            st.session_state[f"f_{p}_{i}"] = ""
    for k in KEYS:
        st.session_state["f_" + k] = ""
    st.session_state["f_ftype"] = "TBB"
    st.session_state["f_date"] = now_ist().date()
    for k, v in extra_defaults().items():
        st.session_state["f_" + k] = v
    st.session_state["f_frm"] = gcfg("GU_FROM")
    st.session_state["f_lr_no"] = next_lr_no()
    st.session_state["spoken"] = ""
    st.session_state["last_audio"] = None
    # mic recording aur upload ki hui file bhi hatao: naya key = naya khaali widget
    _g = st.session_state.get("audio_gen", 0)
    for _k in (f"mic_{_g}", f"upl_{_g}"):
        st.session_state.pop(_k, None)
    st.session_state["audio_gen"] = _g + 1

# ---------- QR viewer: QR scan karne par LR khulta hai ----------
if "lr" in st.query_params:
    try:
        _d = lr_from_token(str(st.query_params["lr"]))
        st.title("🚚 " + (gcfg("GU_COMPANY_EN") or "LR"))
        st.subheader(f"LR No: {_d['lr_no']}")
        _pdf = make_pdf(_d)
        _png = pdf_to_png(_pdf)
        if _png:
            st.image(_png, use_container_width=True)
        else:
            st.info(f"{_d['frm']} se {_d['to']} | {_d['consignor']} -> {_d['consignee']} | Truck {_d['truck']}")
        st.download_button("📄 LR PDF download karein", _pdf, file_name=pdf_name(_d), mime="application/pdf",
                           use_container_width=True, type="primary")
        print_widget(_pdf)
    except Exception:
        st.error("Ye LR link sahi nahi hai ya badal diya gaya hai. Nayi QR scan karein.")
    st.stop()

# ---------- Password (login ID nahi, sirf password) ----------
import secrets as _secrets

def _pw_hash(pw, salt=None):
    salt = salt or _secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()
    return f"{salt}${h}"

def _pw_ok(pw, stored):
    try:
        salt, h = stored.split("$", 1)
        return hmac.compare_digest(_pw_hash(pw, salt).split("$", 1)[1], h)
    except Exception:
        return False

def pw_get():
    """Saved password ka hash ('' = abhi password nahi bana). Online ho to Supabase, warna lr.db."""
    sb = _sb()
    if sb:
        import requests
        r = requests.get(sb[0] + f"/rest/v1/{sb_table()}?select=data&lr_no=eq.{PW_ROW}", headers=sb[1], timeout=20)
        _chk(r)
        rows = r.json()
        return rows[0]["data"] if rows else ""
    with db() as c:
        r = c.execute("select v from settings where k='APP_PASSWORD_HASH'").fetchone()
    return r[0] if r and r[0] else ""

def pw_set(pw):
    hv = _pw_hash(pw)
    sb = _sb()
    if sb:
        import requests
        h = dict(sb[1]); h["Prefer"] = "resolution=merge-duplicates"
        r = requests.post(sb[0] + f"/rest/v1/{sb_table()}?on_conflict=lr_no", headers=h, timeout=20,
                          json={"lr_no": PW_ROW, "data": hv, "updated": dt.datetime.utcnow().isoformat(timespec="seconds") + "Z"})
        _chk(r)
        return
    with db() as c:
        c.execute("insert or replace into settings values('APP_PASSWORD_HASH', ?)", (hv,))

def pw_check(pw, stored):
    """Saved password, ya secrets ka MASTER_PASSWORD (password bhool jaane par)."""
    master = str(S.get("MASTER_PASSWORD", "")).strip()
    return bool(pw) and ((stored and _pw_ok(pw, stored)) or (master and hmac.compare_digest(pw, master)))

def login_gate():
    ss = st.session_state
    if ss.get("auth"):
        return
    try:
        stored = pw_get()
    except Exception as e:
        st.error(f"Password check nahi ho paya: {e}")
        st.stop()
    st.title("🚚 " + (gcfg("GU_COMPANY_EN") or "SN Voice LR"))
    if not stored:
        st.subheader("🔐 Naya password banayein")
        st.caption("Pehli baar: app ke liye password rakhein. Aage se app kholne par sirf yahi password daalna hoga.")
        with st.form("pw_new"):
            p1 = st.text_input("Naya password", type="password")
            p2 = st.text_input("Password dobara", type="password")
            if st.form_submit_button("✅ Password set karein", type="primary", use_container_width=True):
                if len(p1) < 4:
                    st.error("Password kam se kam 4 akshar ka rakhein.")
                elif p1 != p2:
                    st.error("Dono password ek jaise nahi hain.")
                else:
                    try:
                        pw_set(p1); ss["auth"] = True; st.rerun()
                    except Exception as e:
                        st.error(f"Password save nahi hua: {e}")
    else:
        st.subheader("🔐 Password daalein")
        with st.form("pw_login"):
            p = st.text_input("Password", type="password")
            if st.form_submit_button("🔓 Kholein", type="primary", use_container_width=True):
                if pw_check(p, stored):
                    ss["auth"] = True; st.rerun()
                else:
                    st.error("Password galat hai.")
    st.stop()

login_gate()

# ---------- UI ----------
init()   # yahan, taaki saare helper functions pehle ban chuke hon (warna agla LR number galat aata tha)
st.title("🚚 Bolkar LR Bharein")
st.caption(gcfg("GU_COMPANY_EN"))
page = st.radio("Menu", ["Naya LR", "Saved LR", "📋 Summary", "Company Details", "🔐 Password"], horizontal=True, key="page", label_visibility="collapsed")

if page == "🔐 Password":
    st.subheader("Password badlein")
    with st.form("pw_change", clear_on_submit=True):
        old = st.text_input("Purana password", type="password")
        n1 = st.text_input("Naya password", type="password")
        n2 = st.text_input("Naya password dobara", type="password")
        if st.form_submit_button("💾 Password badlein", type="primary", use_container_width=True):
            try:
                if not pw_check(old, pw_get()):
                    st.error("Purana password galat hai.")
                elif len(n1) < 4:
                    st.error("Naya password kam se kam 4 akshar ka rakhein.")
                elif n1 != n2:
                    st.error("Naye dono password ek jaise nahi hain.")
                else:
                    pw_set(n1)
                    st.success("Password badal gaya. Agli baar naya password daalein.")
            except Exception as e:
                st.error(f"Password nahi badla: {e}")
    st.caption("Password bhool jaayein to Streamlit Secrets mein MASTER_PASSWORD = \"koi password\" daalkar usse khol sakte hain, phir yahan naya password rakh dein.")
    st.divider()
    if st.button("🚪 Logout", use_container_width=True):
        st.session_state["auth"] = False
        st.rerun()

if page == "Naya LR":
    if st.session_state.get("edit_lr"):
        st.info(f"✏️ Edit mode: LR {st.session_state['edit_lr']} - badlav karke PDF download karein, LR apne aap update ho jaayega.")
    _g = st.session_state.get("audio_gen", 0)
    st.audio_input("🎤 Mic dabake bolein, phir rok dein", key=f"mic_{_g}")
    st.file_uploader("📁 Ya voice file upload karein (WhatsApp voice note, mp3, m4a, wav, ogg, opus)",
                     type=["wav", "mp3", "m4a", "aac", "ogg", "opus", "oga", "flac"], key=f"upl_{_g}")
    st.text_area("Ya yahan type karein / bola hua text edit karein", key="spoken", height=80)
    st.button("🤖 Form bharein", type="primary", use_container_width=True, on_click=do_fill)
    if "msg" in st.session_state:
        kind, txt = st.session_state.pop("msg")
        getattr(st, kind)(txt)

    st.subheader("LR Form (ગુજરાતી LR)")
    plist = parties()
    c1, c2, c3 = st.columns([1.4, 1.2, 0.8])
    c1.text_input("LR No. (નંબર)", key="f_lr_no")
    c2.date_input("Date (તારીખ)", key="f_date", format="DD/MM/YYYY")
    c3.text_input("Time", key="f_time")
    _no = _norm_no(st.session_state["f_lr_no"])
    if _no and _no in lr_numbers() and _norm_no(st.session_state.get("edit_lr")) != _no:
        st.warning(f"⚠️ LR {st.session_state['f_lr_no'].strip()} pehle se ban chuki hai! Naya LR number daalein, "
                   "ya purani LR badalni ho to 'Saved LR' se Edit karein.")
    c1, c2 = st.columns(2)
    c1.text_input("Booking Office / From (બુકિંગ ઓફિસ)", key="f_frm"); c2.text_input("To", key="f_to")
    c1, c2 = st.columns([1.6, 1])
    c1.text_input("Consignor (મોકલનાર)", key="f_consignor"); c2.text_input("Consignor GSTIN", key="f_c_gst")
    c1, c2 = st.columns([1.6, 1])
    c1.text_input("Consignee (લેનાર)", key="f_consignee"); c2.text_input("Consignee GSTIN (khaali = NA)", key="f_e_gst")
    st.markdown("**Items** (દાગીના · Packing · માલની વિગત · વજન sirf pehli line mein)")
    for i in range(int(st.session_state["n_items"])):
        a, b, c, w1 = st.columns([1, 1.6, 3, 1.5])
        hide = "visible" if i == 0 else "collapsed"
        a.text_input("Packages", key=f"f_ipk_{i}", label_visibility=hide, placeholder="Pkgs")
        b.text_input("Method of Packing", key=f"f_ipack_{i}", label_visibility=hide, placeholder="Packing")
        c.text_input("Description (said to contain)", key=f"f_idesc_{i}", label_visibility=hide, placeholder="Description")
        if i == 0:   # Actual / Charged weight sirf pehle item ke saath; 2nd, 3rd item mein khaali
            w1.text_input("Weight (વજન આશરે)", key="f_weight", placeholder="150 / 2 MT",
                          help="Sirf number likha to KG maana jaayega (LR par sirf number chhapega). MT ho to '2 MT' likhein.")
    i1, i2 = st.columns(2)
    i1.button("➕ Item jodein", use_container_width=True, on_click=add_item, disabled=st.session_state["n_items"] >= MAXI)
    i2.button("➖ Aakhri item hatayein", use_container_width=True, on_click=del_item, disabled=st.session_state["n_items"] <= 1)
    c1, c2, c3 = st.columns(3)
    c1.selectbox("Freight type", ["To Pay", "Paid", "TBB"], key="f_ftype")
    c2.text_input("Rate (ભાવ)", key="f_rate"); c3.text_input("Freight Rs.", key="f_freight")
    c1, c2, c3, c4 = st.columns(4)
    c1.text_input("Sc Chg", key="f_sc_chg"); c2.text_input("Labour Chg", key="f_labour")
    c3.text_input("Bilty Chg", key="f_bilty"); c4.text_input("GST Chg", key="f_gst_chg")
    c1, c2 = st.columns(2)
    if st.session_state["f_delivery"] not in DELIVERY:
        st.session_state["f_delivery"] = DELIVERY[0]
    c1.selectbox("Delivery", DELIVERY, key="f_delivery")
    c2.text_input("Booked by (LR par naam)", key="f_clerk")
    st.write(f"**ટોટલ (Total): Rs {gu_total({k: st.session_state['f_' + k] for k in ('freight', 'sc_chg', 'labour', 'bilty', 'gst_chg')}):.2f}**")

    st.checkbox("✍️ Digital signature lagayein", value=os.path.exists(SIGN), key="f_sign")
    d = {k: st.session_state["f_" + k] for k in KEYS}
    d["items"] = get_items(st.session_state)
    d["packages"], d["packing"], d["descr"] = items_summary(d["items"])
    d["sign"] = st.session_state["f_sign"]
    d["weight"], d["wunit"] = parse_wt(st.session_state["f_weight"])
    d["cweight"] = ""; d["cunit"] = d["wunit"]
    d["ftype"] = st.session_state["f_ftype"]; d["date"] = str(st.session_state["f_date"])
    for k in EXTRA:
        d[k] = str(st.session_state.get("f_" + k, "") or "").strip()
    b1, b2, b3 = st.columns(3)
    editing = st.session_state.get("edit_lr")
    b1.button("💾 Update LR" if editing else "💾 Save LR", use_container_width=True, on_click=save_current, args=(d,))
    pdf = make_pdf(d)
    fname = pdf_name(d)
    wa_to = cfg("WA_TO", "")
    if wa_ready() and wa_number(wa_to):
        st.checkbox(f"📲 PDF download karte hi WhatsApp par {wa_number(wa_to)} ko bhejein", value=True, key="f_wa")
    send = wa_ready() and wa_number(wa_to) and st.session_state.get("f_wa", True)
    if send:
        summary = f"{d['lr_no']} | {d['frm']} se {d['to']} | {d['consignor']}"[:200]
        caption = f"LR No: {d['lr_no']}\n{d['frm']} to {d['to']}\nConsignor: {d['consignor']}\nConsignee: {d['consignee']}\nTruck: {d['truck']}\nGoods: {d['packages']} {d['packing']} {d['descr']}"
        b2.download_button("📄 PDF + WhatsApp", pdf, file_name=fname, mime="application/pdf", use_container_width=True,
                           on_click=dl_cb, args=(d, pdf, fname, wa_to, caption, summary))
    else:
        b2.download_button("📄 PDF", pdf, file_name=fname, mime="application/pdf", use_container_width=True, on_click=dl_cb, args=(d,))
        if not wa_ready():
            st.caption("WhatsApp par apne aap bhejne ke liye secrets mein WA_TOKEN aur WA_PHONE_ID daalein.")
    b3.button("🖨️ Print", use_container_width=True, on_click=print_cb, args=(d,), type="primary",
              help="LR save hoga aur seedha printer ka dialog khulega")
    _pn = st.session_state.pop("do_print", 0)
    if _pn:
        print_widget(pdf, auto=True, n=_pn)
        st.caption("Print dialog na khule to upar wala 🖨️ button dabayein. Printer settings mein 'Scale: Fit' / 'Margins: None' rakhein.")
    try:
        st.download_button("🔳 QR (PNG)", qr_png(lr_qr_payload(d)), file_name=f"{d['lr_no']}_QR.png", mime="image/png")
    except Exception as e:
        st.caption(f"QR nahi bana: {e}")
    if "msg2" in st.session_state:
        kind, txt = st.session_state.pop("msg2")
        getattr(st, kind)(txt)
    st.button("➕ Naya LR (form saaf)", use_container_width=True, on_click=reset_form)

if page == "Saved LR":
    st.caption("Storage: " + storage_mode())
    try:
        rows = lr_all()
    except Exception as e:
        rows = []
        st.error(f"Saved LR nahi mil paye: {e}")
    if not rows:
        st.info("Abhi koi LR save nahi hua. PDF download karte hi LR apne aap save ho jaata hai.")
    else:
        q = st.text_input("🔎 Khojein (LR number, party, truck, city...)", key="lr_q").strip().lower()
        def _line(r):
            return " ".join(str(r.get(k, "")) for k in ("lr_no", "consignor", "consignee", "frm", "to", "truck", "invoice")).lower()
        shown = [r for r in rows if q in _line(r)] if q else rows
        def _dd(x):
            try:
                return dt.date.fromisoformat(str(x)).strftime("%d-%m-%Y")
            except ValueError:
                return str(x)
        df = pd.DataFrame([{"LR No": r["lr_no"], "Date": _dd(r["date"]), "Consignor": r["consignor"], "Consignee": r["consignee"],
                            "From": r["frm"], "To": r["to"], "Nang": r["packages"], "Weight": wtxt(r), "Freight": r["freight"],
                            "Total": f"{gu_total(r):.2f}", "Type": r["ftype"], "Delivery": r.get("delivery", "")} for r in shown])
        st.dataframe(df, use_container_width=True, hide_index=True)
        if shown:
            idx = st.selectbox("Edit karne ke liye LR chunein", range(len(shown)), key="lr_pick",
                               format_func=lambda i: f"{shown[i]['lr_no']} | {_dd(shown[i]['date'])} | {shown[i]['consignee']}")
            st.button("✏️ Ye LR edit karein / PDF dobara banayein", type="primary", use_container_width=True,
                      on_click=edit_lr_cb, args=(shown[idx],))
        else:
            st.warning("Koi LR nahi mila.")
        st.download_button("⬇️ Excel/CSV", df.to_csv(index=False).encode("utf-8-sig"), "lr_list.csv", "text/csv")

if page == "📋 Summary":
    st.subheader("📋 Summary sheet (ચલણ) - truck mein gaye LR ki list")
    ss = st.session_state
    try:
        rows_all = lr_all()
        chs = challans()
    except Exception as e:
        st.error(f"LR nahi mil paye: {e}")
        st.stop()
    if not rows_all:
        st.info("Pehle LR banayein - phir yahan unki summary sheet banegi.")
        st.stop()
    def _load_ch(h):
        ss["sm_no"] = str(h.get("no", "")); ss["sm_driver"] = h.get("driver", ""); ss["sm_truck"] = h.get("truck", "")
        ss["sm_route"] = h.get("route", ""); ss["sm_lrs"] = list(h.get("lrs") or [])
        try:
            ss["sm_date"] = dt.date.fromisoformat(str(h.get("date")))
        except ValueError:
            ss["sm_date"] = now_ist().date()
        try:
            ds = [dt.date.fromisoformat(str(x["date"])) for x in rows_all if x["lr_no"] in ss["sm_lrs"]]
            ss["sm_from"], ss["sm_to"] = min(ds), max(ds)
        except ValueError:
            pass
    def _new_ch():
        for k in ("sm_driver", "sm_truck", "sm_route"):
            ss[k] = ""
        ss["sm_no"] = next_challan_no(chs); ss["sm_lrs"] = None; ss["sm_date"] = now_ist().date()
        ss["sm_from"] = ss["sm_to"] = now_ist().date()
    if chs:
        with st.expander(f"📂 Purani summary kholein ({len(chs)})"):
            pick = st.selectbox("Summary", range(len(chs)), key="sm_pick",
                                format_func=lambda i: f"No. {chs[i].get('no')} | {chs[i].get('date')} | {chs[i].get('driver', '')} | {len(chs[i].get('lrs') or [])} LR")
            a, b = st.columns(2)
            a.button("📂 Ye summary kholein", on_click=_load_ch, args=(chs[pick],), use_container_width=True)
            b.button("➕ Nayi summary", on_click=_new_ch, use_container_width=True)
    ss.setdefault("sm_no", next_challan_no(chs)); ss.setdefault("sm_date", now_ist().date())
    ss.setdefault("sm_from", now_ist().date()); ss.setdefault("sm_to", now_ist().date())
    c1, c2, c3 = st.columns(3)
    c1.text_input("Summary No.", key="sm_no"); c2.date_input("તારીખ", key="sm_date", format="DD/MM/YYYY")
    c3.text_input("ટ્રક નં.", key="sm_truck")
    c1, c2 = st.columns(2)
    c1.text_input("ડ્રાઈવરનું નામ", key="sm_driver"); c2.text_input("સરનામું (kahan ja raha hai)", key="sm_route")
    st.markdown("**Kaunse LR?**")
    c1, c2, c3 = st.columns([1, 1, 2])
    c1.date_input("LR tarikh se", key="sm_from", format="DD/MM/YYYY"); c2.date_input("tak", key="sm_to", format="DD/MM/YYYY")
    def _dt(x):
        try:
            return dt.date.fromisoformat(str(x["date"]))
        except ValueError:
            return None
    inr = [x for x in rows_all if _dt(x) and ss["sm_from"] <= _dt(x) <= ss["sm_to"]]
    keep = set(ss.get("sm_lrs") or [])
    inr += [x for x in rows_all if x["lr_no"] in keep and x not in inr]
    places = sorted({(x.get("to") or "").upper() for x in inr if x.get("to")})
    gsel = c3.multiselect("ગામ (khaali = sab)", places, key="sm_places")
    cand = [x for x in inr if not gsel or (x.get("to") or "").upper() in gsel]
    def _k(x):
        m = re.search(r"(\d+)$", x["lr_no"])
        return (int(m.group(1)) if m else 0, x["lr_no"])
    cand.sort(key=_k)
    if not cand:
        st.warning("In tarikhon mein koi LR nahi mila. Tarikh badal kar dekhein.")
        st.stop()
    pre = ss.get("sm_lrs")
    tab = pd.DataFrame([{"✔": (x["lr_no"] in pre) if pre else True, "રસીદ નં.": x["lr_no"], "વેપારીનું નામ": x["consignee"],
                         "ગામ": x["to"], "નંગ": x["packages"], "વજન": wtxt(x), "ભાડું": f"{gu_total(x):.2f}", "": x["ftype"]} for x in cand])
    ed = st.data_editor(tab, hide_index=True, use_container_width=True, disabled=[c_ for c_ in tab.columns if c_ != "✔"],
                        key=f"sm_tab_{ss['sm_no']}_{ss['sm_from']}_{ss['sm_to']}_{'-'.join(gsel)}")
    chosen = [x for x, on in zip(cand, ed["✔"].tolist()) if on]
    rows = sum_rows(chosen)
    st.write(f"**{len(rows)} LR  |  નંગ {sum(r['_nang'] for r in rows):g}  |  વજન {sum(r['_kg'] for r in rows):g} KG  |  ભાડું ₹ {sum(r['bhadu'] for r in rows):.2f}**")
    if not rows:
        st.stop()
    h = {"no": ss["sm_no"].strip(), "date": str(ss["sm_date"]), "driver": ss["sm_driver"].strip(), "truck": ss["sm_truck"].strip(),
         "route": ss["sm_route"].strip(), "lrs": [x["lr_no"] for x in chosen]}
    spdf = make_summary_pdf(h, rows)
    def _sm_save(prn=False):
        try:
            challan_save(h)
            ss["sm_msg"] = ("success", f"Summary No. {h['no']} save ho gayi.")
        except Exception as e:
            ss["sm_msg"] = ("error", f"Summary save nahi hui: {e}")
        if prn:
            ss["sm_print"] = ss.get("sm_print_n", 0) + 1; ss["sm_print_n"] = ss["sm_print"]
    b1, b2, b3 = st.columns(3)
    b1.download_button("📄 Summary PDF", spdf, file_name=f"Summary {h['no']} {ss['sm_date'].strftime('%d-%m-%Y')}.pdf",
                       mime="application/pdf", use_container_width=True, on_click=_sm_save)
    b2.button("🖨️ Print", type="primary", use_container_width=True, on_click=_sm_save, args=(True,))
    xl = pd.DataFrame([{"રસીદ નં.": r["rasid"], "વેપારીનું નામ": r["name"], "ગામ": r["gam"], "નંગ": r["nang"], "કીલો ગ્રામ": r["kilo"],
                        "લારી ભાડું": r["lari"], "માલની વિગત": r["maal"], "ભાડું": f"{r['bhadu']:.2f}", "રીમાર્ક": r["remark"]} for r in rows])
    b3.download_button("⬇️ Excel/CSV", xl.to_csv(index=False).encode("utf-8-sig"), f"Summary_{h['no']}.csv", "text/csv",
                       use_container_width=True, on_click=_sm_save)
    if "sm_msg" in ss:
        kind, txt = ss.pop("sm_msg"); getattr(st, kind)(txt)
    _sp = ss.pop("sm_print", 0)
    if _sp:
        print_widget(spdf, auto=True, n=_sp, size="A4 landscape")
    png = pdf_to_png(spdf)
    if png:
        st.image(png, caption="Summary ka preview (pehla page)", use_container_width=True)

if page == "Company Details":
    st.caption("Ye details LR ke PDF mein upar chhapti hain. Badalkar Save karein.")
    if True:
        FIELDS = [("GU_COMPANY_EN", "Company ka naam (English, bada lal)"), ("GU_COMPANY_GU", "Company ka naam (Gujarati, orange patti mein)"),
                  ("GU_TAGLINE", "Tagline (Gujarati)"), ("GU_ADDRESS", "Head office / phone line (Gujarati, neeli patti)"),
                  ("GU_JURIS", "Jurisdiction (Subject to ... Jurisdiction)"), ("GU_TRANSPORTER_ID", "Transporter ID"),
                  ("GU_BANK1", "Bank line 1"), ("GU_BANK2", "Bank line 2 (A/c No, IFSC)"), ("GU_NOTE", "Neeche ki નોંધ line"),
                  ("GU_VATI", "Signature ke paas ... વતી line"),
                  ("GU_COPIES", "Copy ke naam, comma se alag (har copy alag page). Jaise: મોકલનાર કોપી, લેનાર કોપી, ઓફિસ કોપી"),
                  ("GU_LR_PREFIX", "LR number ka prefix (jaise AHM - )"), ("GU_FROM", "Booking office (default From)"),
                  ("GU_CLERK", "Booked by (default naam)"), ("GU_BILTY", "Bilty Chg (default Rs)"), ("GU_QR", "QR code chhapein? (Haan / Nahi)"),
                  ("GU_PRINT_SIZE", "Print ka kaagaz: LR (LR pad ki size 236x113mm) ya A4"),
                  ("APP_URL", "App ka online link (QR scan par LR isi se khulega)"),
                  ("WA_TO", "WhatsApp number jis par LR PDF jaana hai (country code ke saath)")]
        FIELDS = [(k, lab, GU_DEFAULTS.get(k, "")) for k, lab in FIELDS]
    with st.form("company"):
        vals = {k: st.text_input(lab, value=cfg(k, dflt), key="cfg_" + k) for k, lab, dflt in FIELDS}
        logo = None
        sign_up = st.file_uploader("Digital signature (png/jpg) - LR ke neeche LR par 'વતી' ke upar lagega", type=["png", "jpg", "jpeg"])
        if st.form_submit_button("💾 Save Company Details", use_container_width=True):
            with db() as c:
                for k, v in vals.items():
                    c.execute("insert or replace into settings values(?,?)", (k, v.strip() if "PREFIX" not in k else v.lstrip()))
            try:
                if sign_up is not None:
                    open(SIGN, "wb").write(prep_png(sign_up.getvalue(), ink=(20, 50, 200), max_w=700))
            except Exception as e:
                st.error(f"Image process nahi hui: {e}")
            st.success("Save ho gaya. Ab se PDF mein ye details aayengi.")
    if os.path.exists(SIGN):
        st.image(SIGN, width=140, caption="Current signature")
