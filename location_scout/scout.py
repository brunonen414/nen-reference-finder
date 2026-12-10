"""location_scout CLI.

  python -m location_scout.scout crawl  --brief location_scout/briefs/<project>.json
  python -m location_scout.scout sheet  --brief location_scout/briefs/<project>.json [--vetting briefs/<project>.vetting.json]

crawl : sweep every source, gate to the brief's area, enrich the most promising listings
        (all photos + captions, features, access, date availability), score, and write
        out/<project>/results.json, ranked.csv and contact sheets for visual vetting.
review: dense review boards (several listings per JPEG, 5 photos each) for eyeballing a wide
        candidate set against the reference frames before writing the vetting file.
sheet : build the Nen house-style .xlsx from results.json (+ optional vetting overrides).
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from .net import Blocked, Fetcher
from .score import Scorer
from .sources import giggster, tagvenue

HERE = os.path.dirname(os.path.abspath(__file__))


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60]


def out_dir(brief: dict, override: str | None) -> str:
    d = override or os.path.join(HERE, "out", slugify(brief["project"]))
    os.makedirs(d, exist_ok=True)
    return d


def log(*a):
    print(*a, flush=True)


# ------------------------------------------------------------------------------------------
def crawl(args):
    brief = json.load(open(args.brief, encoding="utf-8"))
    od = out_dir(brief, args.out)
    f = Fetcher(os.path.join(HERE, ".cache"), min_interval=args.interval, verbose=args.verbose)
    sc = Scorer(brief)
    t0 = time.time()
    listings: list[dict] = []
    report = {"sources": {}}

    if "giggster" in args.sources:
        log("[giggster] sweeping search ...")
        try:
            gl = giggster.discover(f, brief, log=log)
        except Blocked as e:
            gl = []
            log(f"  giggster blocked: {e}")
        man = [L for L in gl if L["manhattan"]]
        for L in man:                                    # pre-score on search data to pick who to enrich
            sc.score(L)
        man.sort(key=lambda L: -L["look"])
        to_enrich = [L for i, L in enumerate(man) if i < args.enrich_top or L["look"] >= args.enrich_min_look]
        log(f"  giggster: {len(gl)} in bbox -> {len(man)} in Manhattan -> enriching {len(to_enrich)}")
        done = 0
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = [ex.submit(giggster.enrich, f, L, brief) for L in to_enrich]
            for fu in as_completed(futs):
                done += 1
                if done % 25 == 0:
                    log(f"    enriched {done}/{len(to_enrich)}  ({f.stats})")
        listings += man
        report["sources"]["giggster"] = {"in_bbox": len(gl), "manhattan": len(man), "enriched": len(to_enrich)}

    if "tagvenue" in args.sources:
        log("[tagvenue] reading sitemap ...")
        urls = tagvenue.discover(f, brief, log=log, crawl_all=args.tagvenue_all)
        tv, errs = [], 0

        def one(u):
            return tagvenue.parse(u, f.get(u, max_age_s=24 * 3600), brief)
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(one, u): u for u in urls}
            for i, fu in enumerate(as_completed(futs), 1):
                try:
                    L = fu.result()
                    if L and L["manhattan"]:
                        tv.append(L)
                except Exception as e:                   # noqa: BLE001 - keep crawling
                    errs += 1
                    if args.verbose:
                        log(f"    tagvenue err {futs[fu]}: {e}")
                if i % 200 == 0:
                    log(f"    tagvenue {i}/{len(urls)} fetched, {len(tv)} in Manhattan ({f.stats})")
        log(f"  tagvenue: {len(urls)} fetched -> {len(tv)} rooms in Manhattan ({errs} errors)")
        listings += tv
        report["sources"]["tagvenue"] = {"fetched": len(urls), "manhattan": len(tv), "errors": errs}

    for L in listings:
        sc.score(L)
    listings.sort(key=lambda L: -L["total"])
    for i, L in enumerate(listings, 1):
        L["rank"] = i
    report.update({"brief": args.brief, "seconds": round(time.time() - t0), "fetch_stats": f.stats,
                   "total_manhattan": len(listings),
                   "open_on_date": sum(1 for L in listings if L["availability"]["status"] == "OPEN")})
    json.dump({"report": report, "listings": listings}, open(os.path.join(od, "results.json"), "w"), indent=1)
    write_csv(listings, os.path.join(od, "ranked.csv"))
    log(f"\nDONE in {report['seconds']}s: {len(listings)} Manhattan listings scored -> {od}")
    log(json.dumps(report["sources"]))
    if args.contact_sheets:
        contact_sheets(f, [L for L in listings if L["availability"]["status"] != "BLOCKED"][:args.contact_sheets],
                       os.path.join(od, "contact_sheets"))


def write_csv(listings, path):
    cols = ["rank", "total", "look", "fit", "source", "title", "neighborhood", "address", "zip", "miles_to_anchor",
            "price_note", "min_hours", "max_attendees", "size_sqft", "ceiling_ft", "availability", "access",
            "look_hits", "look_flags", "fit_notes", "pitched", "url"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for L in listings:
            row = []
            for c in cols:
                v = L.get(c, "")
                if c == "availability":
                    v = f"{v['status']}: {v['detail']}"
                elif isinstance(v, list):
                    v = "; ".join(map(str, v))
                row.append(v)
            w.writerow(row)


def contact_sheets(f: Fetcher, listings, d, per=8, w=360):
    """One JPEG per listing: up to `per` photos in a grid + header, for eyeballing vs refs."""
    from PIL import Image, ImageDraw
    os.makedirs(d, exist_ok=True)

    def build(L):
        ims = []
        for p in L["photos"][:per]:
            b = f.get_bytes(p["url"])
            if not b:
                continue
            try:
                ims.append(Image.open(io.BytesIO(b)).convert("RGB"))
            except Exception:                            # noqa: BLE001
                continue
        if not ims:
            return None
        cols, h = 4, int(w * 2 / 3)
        rows = (len(ims) + cols - 1) // cols
        S = Image.new("RGB", (cols * w, rows * h + 34), "black")
        dr = ImageDraw.Draw(S)
        dr.text((6, 4), f"#{L['rank']} [{L['source']}] {L['title'][:70]}", fill="white")
        dr.text((6, 18), f"look {L['look']} fit {L['fit']} | {L['neighborhood']} | {L['price_note']} | "
                         f"{L['availability']['status']}", fill="yellow")
        for i, im in enumerate(ims):
            im = im.resize((w, int(w * im.height / im.width)))
            S.paste(im.crop((0, 0, w, min(h, im.height))), ((i % cols) * w, 34 + (i // cols) * h))
        fn = os.path.join(d, f"{L['rank']:03d}_{L['source']}_{slugify(L['title'])[:40]}.jpg")
        S.save(fn, quality=78)
        return fn

    with ThreadPoolExecutor(max_workers=4) as ex:
        n = sum(1 for r in ex.map(build, listings) if r)
    log(f"contact sheets: {n} -> {d}")


# ------------------------------------------------------------------------------------------
def review(args):
    """Boards of `--per-board` listings x 5 photos, for candidates worth a human look."""
    from PIL import Image, ImageDraw
    brief = json.load(open(args.brief, encoding="utf-8"))
    od = out_dir(brief, args.out)
    data = json.load(open(os.path.join(od, "results.json"), encoding="utf-8"))
    f = Fetcher(os.path.join(HERE, ".cache"), min_interval=args.interval)
    skip = set()
    for fn in args.exclude or []:
        skip |= {x["url"] for x in json.load(open(fn, encoding="utf-8"))}
    cands = []
    for L in data["listings"]:
        if L["url"] in skip or L.get("pitched"):
            continue
        if L["availability"]["status"] == "BLOCKED" or not L["photos"]:
            continue
        if L.get("size_sqft") and L["size_sqft"] < args.min_sqft:
            continue
        if (L.get("max_attendees") or 99) < brief["shoot"]["crew_estimate"]:
            continue
        if L["rank"] <= args.top or L["look"] >= args.min_look:
            cands.append(L)
    if args.palette_top:
        # recall booster: listings the text scorer missed whose photos read as grey/concrete
        from .palette import listing_score
        picked = {L["url"] for L in cands}
        pool = [L for L in data["listings"] if L["url"] not in picked and L["url"] not in skip
                and not L.get("pitched") and L["photos"] and L["availability"]["status"] != "BLOCKED"
                and not (L.get("size_sqft") and L["size_sqft"] < args.min_sqft)
                and (L.get("max_attendees") or 99) >= brief["shoot"]["crew_estimate"]]
        log(f"palette scan over {len(pool)} listings ...")
        with ThreadPoolExecutor(max_workers=6) as ex:
            scores = list(ex.map(lambda L: listing_score(f, L, 2), pool))
        for L, sc in zip(pool, scores):
            L["palette"] = sc
        ranked = sorted([L for L in pool if L.get("palette") is not None], key=lambda L: -L["palette"])
        cands += ranked[:args.palette_top]
        json.dump({L["url"]: L["palette"] for L in ranked}, open(os.path.join(od, "palette_scores.json"), "w"))
    d = os.path.join(od, "review_boards")
    os.makedirs(d, exist_ok=True)
    for old in os.listdir(d):
        os.remove(os.path.join(d, old))
    tw, th, n_ph, head = 300, 200, 5, 30

    def tile(url):
        b = f.get_bytes(url)
        if not b:
            return None
        try:
            im = Image.open(io.BytesIO(b)).convert("RGB")
        except Exception:                                 # noqa: BLE001
            return None
        r = max(tw / im.width, th / im.height)
        im = im.resize((max(tw, int(im.width * r)), max(th, int(im.height * r))))
        x, y = (im.width - tw) // 2, (im.height - th) // 2
        return im.crop((x, y, x + tw, y + th))

    index = []
    per = args.per_board
    for bi in range(0, len(cands), per):
        chunk = cands[bi:bi + per]
        S = Image.new("RGB", (tw * n_ph, (th + head) * len(chunk)), "black")
        dr = ImageDraw.Draw(S)
        for ri, L in enumerate(chunk):
            y0 = ri * (th + head)
            slot = f"{bi // per + 1:02d}.{ri + 1}"
            dr.text((6, y0 + 3), f"[{slot}] #{L['rank']} {L['source']} | {L['title'][:80]}", fill="white")
            pal = f" pal {L['palette']:.2f}" if L.get("palette") is not None else ""
            dr.text((6, y0 + 16), f"look {L['look']:.0f} fit {L['fit']:.0f}{pal} | {L['neighborhood']} | "
                                  f"{L['price_note'][:30]} | {int(L['size_sqft'] or 0):,} sqft | "
                                  f"{L['availability']['status']}", fill="yellow")
            urls = [p["url"] for p in L["photos"][:n_ph]]
            with ThreadPoolExecutor(max_workers=4) as ex:
                tiles = list(ex.map(tile, urls))
            for k, t in enumerate(tiles):
                if t:
                    S.paste(t, (k * tw, y0 + head))
            index.append({"slot": slot, "rank": L["rank"], "url": L["url"], "title": L["title"]})
        S.save(os.path.join(d, f"board_{bi // per + 1:02d}.jpg"), quality=80)
    json.dump(index, open(os.path.join(d, "index.json"), "w"), indent=1)
    log(f"review boards: {len(cands)} listings on {(len(cands) + per - 1) // per} boards -> {d}")


def sheet(args):
    from .export import build_workbook
    brief = json.load(open(args.brief, encoding="utf-8"))
    od = out_dir(brief, args.out)
    data = json.load(open(os.path.join(od, "results.json"), encoding="utf-8"))
    vet = json.load(open(args.vetting, encoding="utf-8")) if args.vetting else {}
    f = Fetcher(os.path.join(HERE, ".cache"), min_interval=args.interval)
    path = args.xlsx or os.path.join(od, f"{slugify(brief['sheet_title'])}.xlsx")
    build_workbook(brief, data, vet, f, path, top=args.top, more=args.more)
    log(f"wrote {path}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="location_scout")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("crawl")
    c.add_argument("--brief", required=True)
    c.add_argument("--out")
    c.add_argument("--sources", default="giggster,tagvenue")
    c.add_argument("--enrich-top", type=int, default=220, help="enrich this many best Giggster pre-scores")
    c.add_argument("--enrich-min-look", type=float, default=30, help="...plus anything at/above this look score")
    c.add_argument("--tagvenue-all", action="store_true", help="don't skip obvious bars/restaurants by slug")
    c.add_argument("--workers", type=int, default=4)
    c.add_argument("--interval", type=float, default=0.5, help="min seconds between hits to one host")
    c.add_argument("--contact-sheets", type=int, default=60)
    c.add_argument("--verbose", action="store_true")
    c.set_defaults(func=crawl)
    r = sub.add_parser("review")
    r.add_argument("--brief", required=True)
    r.add_argument("--out")
    r.add_argument("--top", type=int, default=80, help="always include the top N by total")
    r.add_argument("--min-look", type=float, default=50, help="...plus anything at/above this look score")
    r.add_argument("--min-sqft", type=float, default=900)
    r.add_argument("--per-board", type=int, default=4)
    r.add_argument("--exclude", nargs="*", help="index.json files from earlier review rounds to skip")
    r.add_argument("--palette-top", type=int, default=0,
                   help="also add the N greyest/most concrete-looking listings the text score missed")
    r.add_argument("--interval", type=float, default=0.3)
    r.set_defaults(func=review)
    s = sub.add_parser("sheet")
    s.add_argument("--brief", required=True)
    s.add_argument("--out")
    s.add_argument("--vetting", help="JSON of hand-vetted picks/ratings/notes keyed by listing url")
    s.add_argument("--xlsx")
    s.add_argument("--top", type=int, default=12)
    s.add_argument("--more", type=int, default=25)
    s.add_argument("--interval", type=float, default=0.4)
    s.set_defaults(func=sheet)
    args = ap.parse_args(argv)
    if hasattr(args, "sources"):
        args.sources = [x.strip() for x in args.sources.split(",") if x.strip()]
    args.func(args)


if __name__ == "__main__":
    sys.exit(main())
