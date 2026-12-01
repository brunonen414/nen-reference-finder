#!/usr/bin/env python3
"""Nen — Reference Finder (deployable). Flask app, password-protected.
Self-contained: reads ./data (JSON) and ./frames (pre-exported JPEGs). No AI deps.
Local:  python app.py   |   Prod: gunicorn app:app   (set APP_PASSWORD env var)
"""
import glob, io, json, os, re
from functools import wraps, lru_cache
from flask import Flask, request, jsonify, send_file, send_from_directory, Response
try:
    from PIL import Image
except Exception:
    Image = None

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data"); DBV = os.path.join(DATA, "videos"); NOV = os.path.join(DATA, "novella")
FRAMES = os.path.join(HERE, "frames"); IMGS = os.path.join(HERE, "imgs")
PASSWORD = os.environ.get("APP_PASSWORD", "nen")   # set this in the host dashboard

P = json.load(open(os.path.join(DATA, "profiles.json"), encoding="utf-8"))
VIDS = P["videos"]; BYID = {v["id"]: v for v in VIDS}
VIBE_VOCAB = sorted({x.lower() for v in VIDS for x in v.get("vibe", [])})
BRAND_STOP = {"please","context","town","humble","metal","variant","reflex","highlight",
              "console","lotus","profound","operand","conversion","paradigm","rox","pylon",
              "cora","edra","matic","coris","aleph","otim","rogo","tilde"}
URL_MAP = {}
for mp in glob.glob(os.path.join(DBV, "*", "meta.json")):
    m = json.load(open(mp, encoding="utf-8")); s = m.get("sheet", {})
    URL_MAP[m.get("video_id")] = s.get("url") or s.get("x_url") or s.get("linkedin_url") or ""
URL_MAP["novella"] = "https://x.com/maxekane/status/2054909691210178968"
def link_for(vid):
    """Source link for a video: meta.json URL if present, else reconstruct from a ref-* id
    (so reclassified-from-ref Nen videos still get an 'original post' link)."""
    u = URL_MAP.get(vid)
    if u: return u
    import re as _re
    m = _re.match(r"^ref-(x|twitter|vimeo|youtube|tiktok|instagram)-(.+)$", vid or "")
    if m:
        plat, pid = m.group(1), m.group(2).split("__")[0]
        if plat in ("x", "twitter"): return f"https://x.com/i/status/{pid}"
        if plat == "vimeo": return f"https://vimeo.com/{pid}"
        if plat == "youtube": return f"https://youtu.be/{pid}"
        if plat == "tiktok": return f"https://www.tiktok.com/video/{pid}"
    return ""
EXCLUDE = {"paraform", "nen-cora-amirliz", "nen-earthflow"} | {v["id"] for v in VIDS if v.get("source") == "inspo"}  # videos NOT produced by Nen — never show in the client recommender/hooks (they DO show in the references browse tab + image search). "nen-cora-amirliz" = Nen's own WIP selects; reachable via its own lower-right "Cora selects" tab (a direct /api/video_frames call), kept out of the main library + client recommender.

def _kind_source(e):
    """Classify an index row as a non-Nen video and resolve its outbound source link.
    External refs store the URL in 'source'; inspo stores its link on the profile 'url'."""
    if e.get("source") == "inspo":
        link = BYID.get(e["vid"], {}).get("url", "")
        return "inspo", (link if str(link).startswith("http") else "")
    if e.get("external"):
        s = e.get("source", "")
        return "ref", (s if str(s).startswith("http") else "")
    return "", ""

GOAL_ARCH = {"awareness": ["Cinematic Narrative","Kinetic / Motion-Graphics","Skit-Hybrid"],
             "leads": ["UI-Walkthrough Demo","Testimonial / Customer-Proof"],
             "thought": ["Founder / Talking-Head Explainer","Cinematic Narrative"]}
ANNOUNCE_HAS = {"funding": "funding", "product": "demo", "feature": "demo"}

def parse_brief(text):
    t = text or ""; tl = t.lower()
    vibe = [w for w in VIBE_VOCAB if re.search(r"\b" + re.escape(w) + r"\b", tl)]
    goals = [g for g in ["awareness","leads","thought leadership","brand","conversions","demand"] if g in tl]
    if re.search(r"\b(raised|raising|funding|seed|series\s?[a-d]|\$\s?\d|million|\bround\b)\b", tl): announce = "funding"
    elif re.search(r"\b(launch|launching|introducing|announcing|unveil|new product)\b", tl): announce = "product"
    elif re.search(r"\b(feature|new capability|update)\b", tl): announce = "feature"
    else: announce = ""
    if re.search(r"\b(motion|animation|animated|kinetic|graphics|\bui\b|on-?screen)\b", tl): motion = "heavy"
    elif re.search(r"\b(minimal|simple|clean|no motion|talking head)\b", tl): motion = "minimal"
    else: motion = None
    brands = []
    for v in VIDS:
        prim = re.split(r"[ (]", v["brand"])[0]
        if prim.lower() in BRAND_STOP or len(prim) < 4: continue
        if re.search(r"\b" + re.escape(prim) + r"\b", t, re.I): brands.append(v["brand"])
    brands = list(dict.fromkeys(brands))
    return ({"product": t, "audience": "", "vibe": vibe, "goals": " ".join(goals),
             "motion": motion, "announce": announce, "example_brands": brands},
            {"vibe": vibe, "goals": goals, "announce": announce, "motion": motion, "refs": brands})

def score(v, b):
    s = 0.0; why = []
    ov = set(x.lower() for x in v["vibe"]) & set(x.lower() for x in b.get("vibe", []))
    if ov: s += 3 * len(ov); why.append("vibe " + "/".join(sorted(ov)))
    vert = (v.get("vertical", "") or "").lower()
    for tok in re.findall(r"[a-z]+", (b.get("product", "") + " " + b.get("audience", "")).lower()):
        if len(tok) > 3 and tok in vert: s += 2; why.append(f"vertical ≈ {tok}"); break
    if b.get("motion") and v["motion_level"] == b.get("motion"): s += 2; why.append("motion match")
    for g, arch in GOAL_ARCH.items():
        if g in (b.get("goals", "") or "").lower() and v["broad"] in arch: s += 2; why.append(g)
    if ANNOUNCE_HAS.get(b.get("announce", "")) in v.get("has", []): s += 2; why.append(b.get("announce", ""))
    if b.get("preferred_arch") and v["broad"] == b["preferred_arch"]: s += 4; why.append("chosen type")
    if v["brand"] in (b.get("example_brands") or []): s += 6; why.append(f"they liked {v['brand']}")
    return s, [w for w in why if w]

def pick_directions(b, n=4):
    scored = sorted(((score(v, b), v) for v in VIDS if v["id"] not in EXCLUDE), key=lambda x: -x[0][0])
    picked, used = [], {}
    for (s, why), v in scored:
        if used.get(v["broad"], 0) >= 1 and len(picked) < n: continue
        picked.append((v, s, why)); used[v["broad"]] = used.get(v["broad"], 0) + 1
        if len(picked) >= n: break
    if len(picked) < n:
        for (s, why), v in scored:
            if v["id"] not in [p[0]["id"] for p in picked]: picked.append((v, s, why))
            if len(picked) >= n: break
    return picked

def video_dir(vid): return NOV if vid == "novella" else os.path.join(DBV, vid)
def esc(s): return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
def fmt(s): m = divmod(int(s), 60); return f"{m[0]}:{m[1]:02d}"

_SEG = {}
def segs_of(vid):
    if vid not in _SEG:
        try: _SEG[vid] = json.load(open(os.path.join(video_dir(vid), "segments.json"), encoding="utf-8"))
        except Exception: _SEG[vid] = []
    return _SEG[vid]

TALK_ARCH = {"Founder / Talking-Head Explainer", "UI-Walkthrough Demo",
             "Testimonial / Customer-Proof", "Kinetic / Motion-Graphics"}
HOOK_CATS = [
 ("raise", "The Raise", "Opens on the funding number itself — “We raised $X…”. Instant credibility and stakes; the fastest scroll-stopper for a launch."),
 ("stat", "Shock Stat", "Leads with a surprising fact or figure (not the raise) that reframes the problem as bigger than the viewer assumed."),
 ("thesis", "Provocative Thesis", "A bold, debatable claim that challenges a belief — it earns attention precisely because it's arguable."),
 ("problem", "Problem-First", "Drops you straight into the pain the audience feels every day; the product then arrives as the relief."),
 ("curiosity", "Curiosity / Question", "Opens a loop — a question or piece of intrigue the viewer needs resolved, pulling them into the next line."),
 ("scene", "Scene / Skit-Style Cold-Open", "Opens on a staged moment, a line of in-scene dialogue, or a playful blooper before the real message — disarms and entertains, then pivots."),
 ("intro", "Direct Introduction", "Warm, human open — “Hi, I'm…” / “Meet…” / “Introducing…”. Works when the founder or product name already carries trust."),
 ("mission", "Mission / Vision", "An aspirational opener that sets the stakes high — best when the brand story matters more than any single feature."),
]
HOOK_OVERRIDE = {
 "li-7361808564790677506": "stat", "li-7384588798766026752": "problem",
 "li-7316127925580300290": "problem", "li-7389300003623833601": "intro",
 "naren-loan": "scene", "x-browserbase-288502": "scene", "post-7465436843": "intro",
 "li-7463268474828591104": "problem", "li-7453129372389003264": "scene",
 "x-josephsemrai-551986": "stat", "x-neiltewari-088657": "scene", "x-neiltewari-671960": "problem",
 "li-7379542048447791104": "problem", "x-ryanjdaniels-571641": "scene", "li-7381736552110063616": "intro",
 "lassie": "scene", "lassie-story": "scene", "x-mercor_ai-536653": "mission",
 "nooks": "stat", "nooks-sdr": "problem", "paraform": "scene",
 "li-7444776027047784448": "scene", "li-7399492221072371712": "problem", "li-7386793491064008704": "scene",
 "x-emkara-217696": "scene", "li-7323365246096633856": "scene", "x-a_reichenbach_-789013": "problem",
 "x-tilderesearch-131334": "curiosity", "x-jgreze-548549": "scene", "x-rronak_-730624": "intro",
 "li-7444773752418025472": "problem", "x-bnj-095039": "scene", "melisatokmak": "problem", "crosby": "scene",
}
def classify_hook(t):
    tl = (t or "").lower().strip()
    if (re.search(r"\b(raised?|raising|bet|backed)\b", tl) and re.search(r"\$|\bmillion\b|\bbillion\b|\bseries\b|\bseed\b|\bm\b", tl)) or re.search(r"\$\s?\d", tl): return "raise"
    if tl.endswith("?") or re.search(r"\bwhat if\b|\bimagine\b|sounds crazy|did you know|ever (wonder|notice)|can you tell", tl): return "curiosity"
    if re.search(r"\d", tl) and re.search(r"%|percent|americans|fortune 500|\bbillion\b|\bmillions?\b", tl): return "stat"
    if re.search(r"\b(drowning|manual|burn(t|ed)? out|burnout|struggl|wasted?|too much|bottleneck|painful|tedious|broken|fails?|chasing|bogged|slow|outdated|nightmare|mess)\b", tl): return "problem"
    if re.search(r"^(hi|hey|hello|i'?m |we'?re |meet |introducing|this is |today,? (we|i))", tl): return "intro"
    if re.search(r"\b(we believe|our mission|on a mission|the future|world where|should never|every (company|person|business|producer|marketer))\b", tl): return "mission"
    return "thesis"

def build_hooks():
    cats = {k: [] for k, _, _ in HOOK_CATS}
    for v in VIDS:
        if v["id"] in EXCLUDE or v["broad"] not in TALK_ARCH: continue
        segs = segs_of(v["id"])
        if not segs: continue
        s0 = segs[0]; txt = (s0.get("text") or "").strip()
        if len(txt) < 30 and len(segs) > 1: txt = (txt + " " + segs[1]["text"]).strip()
        if len(txt) < 16 or len(txt.split()) < 3: continue
        cat = HOOK_OVERRIDE.get(v["id"]) or classify_hook(txt)
        cats.setdefault(cat, []).append({"brand": v["brand"], "vid": v["id"], "text": txt[:200],
                                         "sec": int((s0["start"] + s0["end"]) / 2)})
    return cats
_HOOKS = None
def get_hooks():
    global _HOOKS
    if _HOOKS is None: _HOOKS = build_hooks()
    return _HOOKS

# ---- NEN IMAGE SEARCH index (frames understood via script + CLIP tags + OCR) ----
IMG_STOP = {"the","a","an","to","of","and","for","with","our","we","is","in","on","that","this","it",
            "i","you","they","he","she","at","be","are","was","as","or","but","so","if","my","your",
            "me","us","do","does","can","will","just","not","no","yes","from","by","up","out","about",
            "what","who","when","how","there","here","im","its","re","ve","s","t"}
def _toks(s):
    return [w for w in re.findall(r"[a-z0-9$%.]+", (s or "").lower())
            if w not in IMG_STOP and len(w) > 1]
try:
    IMG_INDEX = json.load(open(os.path.join(DATA, "image_index.json"), encoding="utf-8"))
except Exception:
    IMG_INDEX = []

# Heavy startup work is DEFERRED so the container boots fast (free tier cold-start).
# The homepage + /api/videos + /api/references need none of it; only image_search does.
import numpy as _np  # cheap import

_LEX_READY = False
BRAND_VOCAB = set()   # distinctive brand tokens (len>=5, not a common word) for brand-name search
BRAND_ROWS = {}       # brand token -> np.array of frame rows (vectorized brand boost)
# descriptive words that appear in (mostly reference) brand labels but are NOT company names —
# excluded so a content query like "talking head" isn't hijacked by a brand literally named that.
_BRAND_BOOST_STOP = BRAND_STOP | {
    "aspect", "novella", "series", "brand", "story", "video", "launch", "talking", "head",
    "reference", "commercial", "documentary", "music", "films", "social", "experimental",
    "concept", "kinetic", "motion", "cinematic", "testimonial", "explainer", "walkthrough",
    "founder", "narrative", "assistant", "support", "agents", "agent", "autopilot", "customer",
    "mission", "process", "talent", "boards", "flows", "alpha", "immigration", "launch"}
def _ensure_lex():
    """Tokenize index entries into lookup sets — only needed for lexical search."""
    global _LEX_READY, BRAND_VOCAB, BRAND_ROWS
    if _LEX_READY: return
    rows = {}
    for i, e in enumerate(IMG_INDEX):
        tg = " ".join(e.get("tags", []))
        e["_line"] = set(_toks(e.get("line", "")) + _toks(e.get("ctx", "")))
        e["_ocr"]  = set(_toks(e.get("ocr", "")))
        e["_tags"] = set(_toks(tg))
        e["_arch"] = set(_toks(e.get("arch", "")))
        e["_brand"] = set(_toks(e.get("brand", "")))
        e["_blob"] = (e.get("line","") + " " + e.get("ctx","") + " " + e.get("ocr","") + " " + tg).lower()
        for t in e["_brand"]:
            if len(t) >= 5 and t not in _BRAND_BOOST_STOP:
                BRAND_VOCAB.add(t); rows.setdefault(t, []).append(i)
        # a ref's context (its human description, e.g. "liquid glass live-activity sidebars") is also
        # findable via the brand-boost path, so clean titles don't cost searchability. Cap logic below
        # still keys off _brand only, so ctx matches don't over-expand a single video.
        for t in _toks(e.get("ctx", "")):
            if len(t) >= 5 and t not in _BRAND_BOOST_STOP:
                BRAND_VOCAB.add(t); rows.setdefault(t, []).append(i)
    BRAND_ROWS = {t: _np.array(r, dtype="int64") for t, r in rows.items()}
    _LEX_READY = True

# ---- semantic layer (ONNX CLIP encoder) + content-type steering: loaded on first search ----
SEMANTIC = False
IMG_EMB = None; ID2ROW = {}; _tok = None; _sess = None
TYPE_SCORES = None; TYPES = []; TYPE_TEXT = None; TYPE_IX = {}
_SEM_READY = False
def _ensure_semantic():
    global SEMANTIC, IMG_EMB, ID2ROW, _tok, _sess, TYPE_SCORES, TYPES, TYPE_TEXT, TYPE_IX, _SEM_READY
    if _SEM_READY: return
    _SEM_READY = True
    try:
        import onnxruntime as _ort
        from clip_tokenizer import SimpleTokenizer as _STok
        _tok = _STok(os.path.join(DATA, "bpe_simple_vocab_16e6.txt.gz"))
        _sess = _ort.InferenceSession(os.path.join(DATA, "clip_text_int8.onnx"),
                                      providers=["CPUExecutionProvider"])
        IMG_EMB = _np.load(os.path.join(DATA, "img_emb.npy"))   # kept float16 to fit free-tier RAM; f16@f32 matmul upcasts fine
        _IMG_IDS = json.load(open(os.path.join(DATA, "img_ids.json"), encoding="utf-8"))
        ID2ROW = {fid: i for i, fid in enumerate(_IMG_IDS)}
        SEMANTIC = IMG_EMB.shape[0] == len(_IMG_IDS) > 0
        TYPE_SCORES = _np.load(os.path.join(DATA, "type_scores.npy")).astype("float32")
        TYPES = json.load(open(os.path.join(DATA, "types.json"), encoding="utf-8"))
        TYPE_TEXT = _np.load(os.path.join(DATA, "type_text_vecs.npy")).astype("float32")
        TYPE_IX = {n: i for i, n in enumerate(TYPES)}
    except Exception as _ex:
        print("semantic search disabled:", _ex); SEMANTIC = False
_INTENT = [
    ("talking_head", ["talking head","talking-head","talkinghead","talk head","piece to camera","to camera",
                      "interview","founder","spokesperson","testimonial","speaking to camera","headshot","head shot","person talking"]),
    ("ui",           ["ui","u.i","interface","dashboard","app screen","product screen","screen recording","screenshot",
                      "software","web app","settings page","data table","demo"]),
    ("motion_text",  ["kinetic","typography","text on screen","title card","caption","lower third","lower-third",
                      "quote card","big number","number card","text graphic"]),
    ("broll",        ["b-roll","broll","b roll","footage","cinematic scene","establishing","scenery","landscape"]),
    ("logos",        ["logo wall","logos","investor logos","brand logos","logo bar"]),
    ("people_group", ["group of people","video call","zoom grid","multiple people","team on camera"]),
]
def _detect_type(ql):
    if TYPE_SCORES is None: return None
    for typ, kws in _INTENT:
        for kw in kws:
            if kw in ql: return typ
    return None

# Query encoding is the dominant per-search cost on the free tier's throttled
# CPU (~1.5-2s per CLIP text encode). One template (not a 4-way ensemble) plus an
# LRU cache keeps searches responsive; type-steering + lexical + brand carry quality.
_TEMPLATES = ["a photo of {}"]
@lru_cache(maxsize=2048)
def _query_vec(q, target=None):
    vs = [_sess.run(None, {"tokens": _tok([t.format(q)])})[0][0] for t in _TEMPLATES]
    v = _np.mean(vs, axis=0) if len(vs) > 1 else vs[0]
    if target is not None and TYPE_TEXT is not None and target in TYPE_IX:
        v = v / (_np.linalg.norm(v) or 1.0) + 0.6 * TYPE_TEXT[TYPE_IX[target]]   # steer toward content type
    n = _np.linalg.norm(v)
    return v / n if n else v

PER_VIDEO = 4          # max frames from one video
DUP_COS = 0.93         # drop a result this visually similar to one already picked
RRF_K = 60.0
LEX_W = 0.45           # lexical weight relative to semantic in rank fusion
TYPE_W = 1.6           # content-type weight when the query names a type (dominant)
BRAND_W = 0.06         # direct boost when a short query names a specific brand/company

def _lex_scores(qs, ql):
    out = []
    for e in IMG_INDEX:
        s = (3.0*len(qs & e["_line"]) + 3.2*len(qs & e["_ocr"]) + 2.2*len(qs & e["_tags"])
             + 3.5*len(qs & e["_brand"]) + 1.0*len(qs & e["_arch"]))
        if len(ql) >= 5 and ql in e["_blob"]: s += 6
        out.append(s)
    return out

def image_search(q, k=50, offset=0):
    _ensure_lex(); _ensure_semantic()
    qs = set(_toks(q)); ql = (q or "").lower().strip()
    target = _detect_type(ql)
    qb = (qs & BRAND_VOCAB) if len(qs) <= 3 else set()   # query names a specific brand/company
    lex = _lex_scores(qs, ql)
    use_sem = SEMANTIC and bool(ql)
    if use_sem:
        try:
            qv = _query_vec(q, target)
            sims = (IMG_EMB @ qv).astype("float32")   # row-aligned with IMG_INDEX (one BLAS matvec)
        except Exception:
            use_sem = False
    if use_sem:
        # rank fusion: neither signal can hijack via raw-score scale; semantic is the backbone
        lexa = _np.asarray(lex, dtype="float32")
        rs = _np.empty(len(sims), int); rs[_np.argsort(-sims)] = _np.arange(len(sims))
        rl = _np.empty(len(lexa), int); rl[_np.argsort(-lexa)] = _np.arange(len(lexa))
        fused = 1.0/(RRF_K + rs) + LEX_W * _np.where(lexa > 0, 1.0/(RRF_K + rl), 0.0)
        if target is not None and TYPE_SCORES is not None:   # steer + boost by content type
            tsc = TYPE_SCORES[:, TYPE_IX[target]]            # row-aligned column
            rt = _np.empty(len(tsc), int); rt[_np.argsort(-tsc)] = _np.arange(len(tsc))
            fused = fused + TYPE_W * (1.0 / (RRF_K + rt))
        if qb:                         # short query naming a specific brand -> surface that video
            bmask = _np.zeros(len(IMG_INDEX), dtype="float32")
            for t in qb:
                rws = BRAND_ROWS.get(t)
                if rws is not None: bmask[rws] = 1.0
            fused = fused + BRAND_W * bmask
        cand = [(float(fused[i]), i) for i in _np.argsort(-fused)[:800]]
    else:
        if not qs: return [], False
        cand = sorted(((lex[i], i) for i in range(len(IMG_INDEX)) if lex[i] > 0), key=lambda x: -x[0])
        if not cand: return [], False
    out, per, picked = [], {}, []
    for sc, i in cand:
        e = IMG_INDEX[i]
        cap = 10 if (qb and (e["_brand"] & qb)) else PER_VIDEO   # brand query -> show more of that video
        if per.get(e["vid"], 0) >= cap: continue
        r = ID2ROW.get(e["id"]) if use_sem else None
        if r is not None and picked and max(float(IMG_EMB[r] @ IMG_EMB[p]) for p in picked) > DUP_COS:
            continue                                   # near-duplicate of an already-picked frame
        per[e["vid"]] = per.get(e["vid"], 0) + 1
        if r is not None: picked.append(r)
        _kd, _lk = _kind_source(e)
        out.append({"id": e["id"], "vid": e["vid"], "brand": e["brand"], "arch": e.get("arch",""),
                    "sec": e["sec"], "t": fmt(e["sec"]), "line": e.get("line",""),
                    "tags": e.get("tags", [])[:3], "score": round(sc*1000, 2) if use_sem else round(sc, 1),
                    "external": bool(e.get("external")), "kind": _kd, "source": _lk})
        if len(out) > offset + k: break
    return out[offset:offset+k], len(out) > offset + k

app = Flask(__name__)

# (no auth — unlisted: anyone with the URL can access. Don't share the link publicly.)

@app.route("/")
def index(): return send_from_directory(HERE, "index.html")
@app.route("/style.css")
def style(): return send_from_directory(HERE, "style.css")
@app.route("/fonts/<path:fn>")
def fonts(fn): return send_from_directory(os.path.join(HERE, "fonts"), fn)

# The "nen videos" tab historically pulls hero thumbnails from ./frames, but the
# ingest pipeline only exports HD frames to ./imgs. So /frame now falls back to imgs/
# (exact second, else the nearest kept second for that video) — every video's hero
# renders, old or newly-ingested, and future drops can't reintroduce broken thumbs.
# Optional ?w= downscales (mirrors /img); frames/ hits still serve first (unchanged).
_IMG_SECS = {}
def _img_secs(vid):
    if vid not in _IMG_SECS:
        secs = []
        for fp in glob.glob(os.path.join(IMGS, vid + "__*.jpg")):
            tail = os.path.basename(fp)[len(vid)+2:-4]
            if tail.lstrip("-").isdigit(): secs.append(int(tail))
        _IMG_SECS[vid] = sorted(secs)
    return _IMG_SECS[vid]

@app.route("/frame")
def frame():
    vid = request.args.get("vid", ""); sec = request.args.get("sec", "0")
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+", vid or "") or not sec.lstrip("-").isdigit():
        return ("not found", 404)
    sec = int(sec); fn = f"{vid}__{sec}.jpg"
    p = os.path.join(FRAMES, fn)
    if not (os.path.abspath(p).startswith(os.path.abspath(FRAMES)) and os.path.exists(p)):
        p = os.path.join(IMGS, fn)                       # fallback: HD store (new ingests)
        if not os.path.exists(p):
            secs = _img_secs(vid)                        # final fallback: nearest kept second
            if not secs: return ("not found", 404)
            p = os.path.join(IMGS, f"{vid}__{min(secs, key=lambda s: abs(s - sec))}.jpg")
    w = request.args.get("w", "")
    if w.isdigit() and Image is not None:
        try:
            im = Image.open(p).convert("RGB"); W = min(int(w), im.width)
            if W < im.width: im = im.resize((W, int(im.height*W/im.width)), Image.LANCZOS)
            buf = io.BytesIO(); im.save(buf, "JPEG", quality=82); buf.seek(0)
            return send_file(buf, mimetype="image/jpeg")
        except Exception: pass
    return send_file(p, mimetype="image/jpeg")

@app.route("/img")
def img():
    """Serve an HD master frame by id (vid__sec). Optional ?w= downscales for thumbnails."""
    fid = request.args.get("id", "")
    if not re.fullmatch(r"[A-Za-z0-9_.\-]+__-?\d+", fid or ""): return ("bad id", 400)
    p = os.path.join(IMGS, fid + ".jpg")
    if not os.path.abspath(p).startswith(os.path.abspath(IMGS)) or not os.path.exists(p):
        return ("not found", 404)
    w = request.args.get("w", "")
    if w.isdigit() and Image is not None:
        try:
            im = Image.open(p).convert("RGB"); W = min(int(w), im.width)
            if W < im.width: im = im.resize((W, int(im.height*W/im.width)), Image.LANCZOS)
            buf = io.BytesIO(); im.save(buf, "JPEG", quality=82); buf.seek(0)
            return send_file(buf, mimetype="image/jpeg")
        except Exception: pass
    return send_file(p, mimetype="image/jpeg")

@app.route("/api/image_search")
def api_image_search():
    q = request.args.get("q", ""); k = request.args.get("k", "50"); off = request.args.get("offset", "0")
    k = int(k) if k.isdigit() else 50
    off = int(off) if off.isdigit() else 0
    results, has_more = image_search(q, min(k, 60), off)
    return jsonify({"query": q, "count": len(IMG_INDEX), "results": results, "offset": off, "has_more": has_more})

@app.route("/api/videos")
def api_videos():
    """Full list of Nen videos for the browsable library (each links to its script)."""
    vs = [{"vid": v["id"], "brand": v["brand"], "broad": v["broad"], "fine": v.get("fine", ""),
           "hero_sec": v.get("hero_sec", 1), "orig": link_for(v["id"])} for v in VIDS if v["id"] not in EXCLUDE]
    vs.sort(key=lambda x: x["brand"].lower())
    return jsonify({"count": len(vs), "videos": vs})

@app.route("/api/references")
def api_references():
    """Non-Nen videos people shared, grouped: external refs + inspiration (source=inspo).
    Each with a hero frame + source link. (Inspo is kept out of the client recommender, not out of here.)"""
    refs = {}
    for e in IMG_INDEX:
        kind, link = _kind_source(e)
        if not kind: continue
        v = e["vid"]
        if v not in refs:
            refs[v] = {"vid": v, "brand": e.get("brand", v), "source": link, "kind": kind,
                       "hero": e["id"], "count": 0}
        refs[v]["count"] += 1
    out = sorted(refs.values(), key=lambda x: (x["kind"] != "inspo", x["brand"].lower()))
    return jsonify({"count": len(out), "references": out})

@app.route("/api/video_frames")
def api_video_frames():
    """All indexed frames from one video (for 'see other frames in this video')."""
    vid = request.args.get("vid", "")
    rs = sorted((e for e in IMG_INDEX if e["vid"] == vid), key=lambda e: e["sec"])
    brand = rs[0]["brand"] if rs else (BYID.get(vid, {}).get("brand", vid))
    def _row(e):
        kind, link = _kind_source(e)
        return {"id": e["id"], "vid": e["vid"], "brand": e["brand"],
                "arch": e.get("arch",""), "sec": e["sec"], "t": fmt(e["sec"]),
                "line": e.get("line",""), "tags": e.get("tags", [])[:3],
                "external": bool(e.get("external")), "kind": kind, "source": link}
    return jsonify({"vid": vid, "brand": brand, "count": len(rs), "results": [_row(e) for e in rs]})

@app.route("/api/recommend", methods=["POST"])
def api_recommend():
    text = (request.get_json(force=True) or {}).get("text", "")
    brief, detected = parse_brief(text)
    dirs = pick_directions(brief, 4)
    directions = [{"brand": v["brand"], "broad": v["broad"], "fine": v["fine"], "why": why,
                   "vid": v["id"], "hero_sec": v.get("hero_sec", 1)} for v, s, why in dirs]
    return jsonify({"detected": detected, "directions": directions})

@app.route("/api/search_lines")
def api_search_lines():
    """For the Google Docs add-on: find Nen video frames whose spoken line matches a query."""
    q = (request.args.get("q") or "").lower().strip()
    qa = set(re.findall(r"[a-z0-9]+", q)) - {"the","a","an","to","of","and","for","with","our","we","is","in","on","that","this"}
    out = []
    for v in VIDS:
        if v["id"] in EXCLUDE: continue
        try: sec = json.load(open(os.path.join(video_dir(v["id"]), "sec.json"), encoding="utf-8"))
        except Exception: sec = {}
        for sg in segs_of(v["id"]):
            words = set(re.findall(r"[a-z0-9]+", (sg.get("text") or "").lower()))
            ov = len(qa & words)
            si = sec.get(str(sg["index"]))
            if ov and si is not None:
                out.append({"vid": v["id"], "brand": v["brand"], "sec": si,
                            "line": (sg["text"] or "")[:150], "score": ov,
                            "url": f"/frame?vid={v['id']}&sec={si}"})
    out.sort(key=lambda x: -x["score"])
    return jsonify({"results": out[:30]})

@app.route("/api/hooks")
def api_hooks():
    out = []; hooks = get_hooks()
    for k, title, why in HOOK_CATS:
        hk = sorted(hooks.get(k, []), key=lambda h: h["brand"])
        if hk: out.append({"key": k, "title": title, "why": why, "count": len(hk), "hooks": hk})
    return jsonify({"categories": out})

@app.route("/script")
def script():
    vid = request.args.get("vid", ""); v = BYID.get(vid)
    if not v: return ("unknown video", 404)
    vd = video_dir(vid)
    try: segs = json.load(open(os.path.join(vd, "segments.json"), encoding="utf-8"))
    except Exception: segs = []
    try: sec = json.load(open(os.path.join(vd, "sec.json"), encoding="utf-8"))
    except Exception: sec = {}
    logline = ""
    try:
        yt = json.load(open(os.path.join(vd, "meta.json"), encoding="utf-8")).get("yt", {}) or {}
        logline = (yt.get("title") or "").replace("\n", " ").strip()[:160]
    except Exception: pass
    # Every indexed frame for this video (full 0..end visual coverage, deduped).
    frames = sorted((e for e in IMG_INDEX if e["vid"] == vid and not e.get("external")),
                    key=lambda e: e["sec"])
    def _clean_ocr(s):
        s = re.sub(r"\s+", " ", (s or "")).strip()
        return s[:70] if len(re.sub(r"[^A-Za-z0-9]", "", s)) >= 2 and len(s) >= 3 else ""
    def _nearest(t):  # kept frame closest in time to a spoken line (always has an /img)
        return min(frames, key=lambda e: abs(e["sec"] - t)) if frames else None
    def _seg_at(t):
        for sg in segs:
            if sg["start"] <= t <= sg.get("end", sg["start"] + 4): return sg
        return None

    # ONE BEAT PER FRAME — every shot shows, at full granularity. The spoken line
    # sits beside the frame it lands on (shown once, then blank as the shot holds);
    # frames with no dialogue simply show the frame + whatever is on screen.
    beats = []; shown = set()  # (time, priority, frame_id, frame_sec, left_html)
    for e in frames:
        sg = _seg_at(e["sec"]); line = ""
        if sg is not None and sg["index"] not in shown:
            line = sg["text"]; shown.add(sg["index"])
        ocr = _clean_ocr(e.get("ocr", "")); desc = ", ".join(e.get("tags", [])[:3])
        left = f'<div class="t">{fmt(e["sec"])}</div>'
        if line: left += f'<p>{esc(line)}</p>'
        ann = []
        if ocr: ann.append(f'on screen: “{esc(ocr)}”')
        if desc: ann.append(esc(desc))
        if ann: left += f'<div class="vt">{" · ".join(ann)}</div>'
        beats.append((e["sec"], 0, e["id"], e["sec"], left))
    # a spoken line whose segment held no frame (long-video gaps) — insert so none is lost
    for sg in segs:
        if sg["index"] in shown: continue
        nf = _nearest(sg["start"])
        left = f'<div class="t">{fmt(sg["start"])}</div><p>{esc(sg["text"])}</p>'
        beats.append((sg["start"], -1, (nf["id"] if nf else None), (nf["sec"] if nf else 0), left))
    beats.sort(key=lambda b: (b[0], b[1]))
    # Render one row per beat, but NEVER re-render a frame that is already on screen: consecutive
    # beats that map to the same frame show it once, then the shot "holds" (this fixes the
    # end-of-video glitch where many trailing spoken lines all resolve to the last kept frame).
    rows = []; _last_fid = None
    for _t, _pr, fid, fsec, left in beats:
        if fid and fid != _last_fid:
            imgh = (f'<div class="r"><img src="/img?id={esc(fid)}&w=560" draggable="true" '
                    f"ondragstart=\"dragHD(event,'{esc(fid)}')\" onclick=\"zoomHD('{esc(fid)}')\" "
                    f'style="cursor:zoom-in" title="click to enlarge · drag into a doc">'
                    f'<div class="cap">{fmt(fsec)}</div></div>')
            _last_fid = fid
        else:
            imgh = '<div class="r" style="opacity:.4;font-size:12px;color:#8a8a8a;padding:8px 0">↑ same shot holds</div>'
        rows.append(f'<div class="beat"><div class="l">{left}</div>{imgh}</div>')
    orig = link_for(vid)
    origlink = f' &nbsp;·&nbsp; <a href="{orig}" target="_blank">original post ↗</a>' if orig else ""
    head = f"walkthrough · {len(rows)} beats · {len(segs)} spoken" if rows else "no coverage"
    html = f"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(v['brand'])} — script</title>
<link rel="stylesheet" href="/style.css"></head><body><div class="wrap">
<a class="back" href="/">← back</a>
<div class="kicker" style="text-align:left;margin-top:20px">reference script · {esc(v['broad']).lower()}</div>
<h1>{esc(v['brand'])}</h1><p class="sub">{esc(logline)}</p>
<div class="kicker" style="text-align:left">{head}{origlink}</div>
<hr class="rule">{''.join(rows) if rows else '<p class="sub">No transcript available.</p>'}
</div><script>
function zoomHD(id){{window.open('/img?id='+encodeURIComponent(id)+'&w=1100','_blank');}}
function dragHD(e,id){{var hd=location.origin+'/img?id='+encodeURIComponent(id)+'&w=1100';
  try{{e.dataTransfer.setData('text/uri-list',hd);e.dataTransfer.setData('text/html','<img src="'+hd+'">');e.dataTransfer.setData('text/plain',hd);}}catch(_){{}}}}
</script></body></html>"""
    return Response(html, mimetype="text/html")

@app.route("/unify")
def unify():
    """Hidden gallery: the Unify office scout stills, in order, to browse + choose."""
    files = sorted(glob.glob(os.path.join(IMGS, "unifyoffice__*.jpg")),
                   key=lambda p: int(re.search(r"__(\d+)\.jpg$", p).group(1)))
    try: man = json.load(open(os.path.join(DATA, "unify_manifest.json"), encoding="utf-8"))
    except Exception: man = {}
    cells = []
    for p in files:
        n = int(re.search(r"__(\d+)\.jpg$", p).group(1)); fid = "unifyoffice__%d" % n
        cells.append(
            '<a class="icard" href="/img?id=%s&w=1600" target="_blank" rel="noopener">'
            '<img loading="lazy" draggable="true" ondragstart="dragImg(event,\'%s\')" src="/img?id=%s&w=360">'
            '<div class="m"><div class="mb">#%03d</div><div class="ml">%s</div></div></a>'
            % (fid, fid, fid, n, esc(man.get(str(n), ""))))
    drag = ("<script>function dragImg(e,id){var hd=location.origin+'/img?id='+"
            "encodeURIComponent(id)+'&w=1600';try{e.dataTransfer.setData('text/uri-list',hd);"
            "e.dataTransfer.setData('text/plain',hd);e.dataTransfer.effectAllowed='copy';}catch(_){}}</script>")
    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>unify office · stills</title><link rel="stylesheet" href="/style.css">' + drag +
            '</head><body><div class="wrap"><a class="back" href="/">← back</a>'
            '<div class="kicker" style="margin-top:18px">nen · unify office scout</div>'
            '<div class="title">unify office</div>'
            '<div class="ver">%d stills from the scout, in order — click any to open full size, or drag straight into a doc</div>'
            '<div class="igrid">%s</div></div></body></html>' % (len(files), "".join(cells)))
    return Response(html, mimetype="text/html")

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=False, threaded=True)
