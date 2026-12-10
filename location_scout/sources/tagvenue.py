"""Tagvenue adapter.

Discovery: the US rooms sitemap (robots.txt disallows /search/, so we never touch it), every
room under /us/rooms/new-york/. Each room page carries a structured data block with street
address, ZIP, geo and price, plus a breadcrumb naming the borough and district, so the
Manhattan gate is exact. Tagvenue publishes no public availability; rows come back as
"inquire".
"""
from __future__ import annotations

import html as htmllib
import json
import re

from .. import geo
from . import blank

SITEMAP = "https://www.tagvenue.com/us/sitemap-rooms"

# Room/venue slugs that can never be a raw industrial shoot space. Only used to skip fetches;
# pass --tagvenue-all to crawl every NYC room regardless.
NEVER = re.compile(
    r"(restaurant|-bar(-|$|/)|/bar-|lounge|rooftop|roof-top|terrace|dining|karaoke|-pub(-|$)|tavern|"
    r"nightclub|night-club|speakeasy|cafe|caf-|bistro|grill|steakhouse|sushi|pizza|taco|ramen|bbq|"
    r"brasserie|trattoria|osteria|cantina|wine|beer|brewery|cocktail|yacht|cruise|boat|garden|patio|"
    r"church|chapel|bowling|golf|escape-room|spa-|salon|theater|theatre|cinema|screening|ballroom|"
    r"banquet|private-room|chef|kitchen-table|hotel-suite|courtyard)")


def discover(fetcher, brief: dict, log=print, crawl_all: bool = False) -> list[str]:
    xml = fetcher.get(SITEMAP, max_age_s=24 * 3600)
    urls = re.findall(r"<loc>([^<]+/us/rooms/new-york/[^<]+)</loc>", xml)
    keep = urls if crawl_all else [u for u in urls if not NEVER.search(u.split("/new-york/", 1)[1])]
    log(f"  tagvenue: {len(urls)} NYC rooms in sitemap, {len(keep)} worth fetching"
        + ("" if crawl_all else f" ({len(urls) - len(keep)} obvious bars/restaurants/rooftops skipped)"))
    return keep


def _lines(html: str) -> list[str]:
    body = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    body = re.sub(r"<br\s*/?>", "\n", body)
    txt = htmllib.unescape(re.sub(r"<[^>]+>", "\n", body))
    return [ln.strip() for ln in txt.split("\n") if ln.strip()]


def _between(lines: list[str], start: str, stops: tuple[str, ...]) -> list[str]:
    try:
        i = lines.index(start)
    except ValueError:
        return []
    out = []
    for ln in lines[i + 1:]:
        if ln in stops:
            break
        out.append(ln)
    return out


def parse(url: str, html: str, brief: dict) -> dict | None:
    m = re.search(r"/rooms/new-york/(\d+)/", url)
    room_id = m.group(1) if m else url
    L = blank("tagvenue", room_id, url)

    crumbs = []
    for mm in re.finditer(r'<script type="application/ld\+json">(.*?)</script>', html, re.S):
        try:
            d = json.loads(mm.group(1))
        except json.JSONDecodeError:
            continue
        if d.get("@type") == "BreadcrumbList":
            crumbs = [x.get("name", "") for x in d.get("itemListElement", [])]
    dl = {}
    mm = re.search(r'(\[\{[^\[\]]*"room_pricing".*?\}\]);', html, re.S)
    if mm:
        try:
            dl = json.loads(mm.group(1))[0]
        except (json.JSONDecodeError, IndexError):
            dl = {}

    L["title"] = htmllib.unescape(dl.get("room_name") or (crumbs[-1] if crumbs else ""))
    venue = crumbs[-2] if len(crumbs) >= 2 else ""
    if venue and venue.lower() not in L["title"].lower():
        L["title"] = f"{L['title']} at {venue}"
    L["description"] = htmllib.unescape(dl.get("room_description") or "")
    L["address"] = dl.get("streetAddress") or ""
    L["zip"] = (dl.get("postalCode") or "")[:5]
    gc = dl.get("GeoCoordinates") or {}
    try:
        L["lat"], L["lng"] = float(gc.get("latitude")), float(gc.get("longitude"))
    except (TypeError, ValueError):
        pass
    in_manhattan_crumb = "Manhattan" in crumbs
    L["manhattan"] = in_manhattan_crumb or geo.is_manhattan(L["zip"], L["lat"], L["lng"])
    district = crumbs[3] if len(crumbs) > 4 and crumbs[2] == "Manhattan" else ""
    L["neighborhood"] = district or geo.neighborhood(L["zip"])
    if not L["manhattan"]:
        return L                                           # caller drops it; skip the rest

    lines = _lines(html)
    # Friday pricing: "Friday", <hours>, "from", "$200", "hire fee per hour" | "minimum spend"
    day = brief["shoot"]["weekday"]
    price, unit = None, ""
    if day in lines:
        seg = lines[lines.index(day): lines.index(day) + 14]
        if any(s.lower() == "closed" for s in seg[1:3]):
            L["availability"] = {"status": "BLOCKED", "detail": f"venue closed on {day}s"}
        else:
            hrs = " ".join(seg[1:3]).replace("\xa0", " ")
            mo = re.match(r"(\d{1,2}):(\d{2}) ?([ap]m)\s*[–-]\s*(\d{1,2}):(\d{2}) ?([ap]m)", hrs)
            if mo:
                L["venue_hours"] = f"{mo.group(1)}:{mo.group(2)}{mo.group(3)}-{mo.group(4)}:{mo.group(5)}{mo.group(6)}"
                to24 = lambda h, m, ap: (int(h) % 12 + (12 if ap == "pm" else 0)) * 60 + int(m)  # noqa: E731
                opens, closes = to24(*mo.group(1, 2, 3)), to24(*mo.group(4, 5, 6)) or 24 * 60
                ch, cm = map(int, brief["shoot"]["call"].split(":"))
                wh, wm = map(int, brief["shoot"]["wrap"].split(":"))
                late = []
                if opens > ch * 60 + cm:
                    late.append(f"opens {L['venue_hours'].split('-')[0]}, ask for {brief['shoot']['call']} load-in")
                if closes < wh * 60 + wm and closes > opens:
                    late.append(f"closes {L['venue_hours'].split('-')[1]}, before wrap")
                L["availability"]["detail"] = (f"listed {day} hours {L['venue_hours']}"
                                               + (f" ({'; '.join(late)})" if late else "")
                                               + "; no public calendar, enquire for date")
        for j, s in enumerate(seg):
            mp = re.match(r"^\$([\d,]+)", s)
            if mp:
                price = float(mp.group(1).replace(",", ""))
                unit = " ".join(seg[j + 1: j + 3]).lower()
                break
    if price is None:
        mp = re.search(r"\$([\d,]+)\s*([a-z /]+)", dl.get("room_pricing") or "", re.I)
        if mp:
            price, unit = float(mp.group(1).replace(",", "")), mp.group(2).lower()
    if price is not None:
        if "per hour" in unit or "/per hour" in unit or "hourly" in unit:
            L["price_hr"] = price
            L["price_note"] = f"from ${price:,.0f}/hr ({day})"
        elif "per day" in unit or "per session" in unit:
            L["price_hr"] = price / brief["shoot"]["billed_hours"]
            L["price_note"] = f"from ${price:,.0f}/day ({day})"
        elif "min" in unit:
            L["price_note"] = f"${price:,.0f} minimum spend ({day})"
        else:
            L["price_note"] = f"from ${price:,.0f} {unit}".strip()

    mm = re.search(r'"minimumHoursForBooking":\s*(\d+)', html)
    L["min_hours"] = int(mm.group(1)) if mm else None
    mm = re.search(r'"maxCapacity":\s*(\d+)', html)
    L["max_attendees"] = int(mm.group(1)) if mm else None

    fac = _between(lines, "Facilities", ("Rules of the space", "Location", "Accessibility", "Capacity"))
    feats, skip = [], False
    for s in fac:
        if s.startswith("Unavailable:"):
            skip = True
            continue
        if skip:
            skip = False
            continue
        if len(s) < 60 and not s.lower().startswith(("show", "room has", "place where", "space where",
                                                         "paid parking", "dedicated", "soundproofed", "venue ",
                                                         "clients ", "guests ", "you can", "bring your own",
                                                         "play your own", "kitchen facilities available")):
            feats.append(s)
    L["features"] = list(dict.fromkeys(feats))
    rules = " ".join(_between(lines, "Rules of the space", ("Location", "Meet your host")))
    acc = []
    for kw, label in (("freight elevator", "Freight elevator"), ("street level", "Street level"),
                      ("ground floor", "Ground floor"), ("loading dock", "Loading dock"),
                      ("wheelchair", "Wheelchair accessible"), ("elevator", "Elevator")):
        if kw in (rules + " " + L["description"]).lower() and label not in acc:
            if label == "Elevator" and "Freight elevator" in acc:
                continue
            acc.append(label)
    L["access"] = ", ".join(acc)
    L["rules"] = rules[:600]

    # photo URLs look like /resize/[YYYYMM/]xx/yy/<transform>;<roomId>-<name>.<ext>; the hash dirs
    # identify the photo (several photos can share one file name), the transform is just the size
    seen, photos = set(), []
    pat = (r"(https://www\.tagvenue\.com/resize/(?:\d+/)?[0-9a-f]{2}/[0-9a-f]{2}/)[^;\"'\s]+;"
           r"(%s-[^\"'\s;]+?\.(?:jpe?g|png|webp))" % room_id)
    for base, fname in re.findall(pat, html.replace("\\/", "/")):
        key = base + fname
        if key not in seen:
            seen.add(key)
            photos.append({"url": f"{base}fit-900-600;{fname}", "caption": ""})
    main = (dl.get("room_image_url") or "").replace("\\/", "/")
    if main:
        mk = main.split("fit-")[0] + main.split(";")[-1]
        photos.sort(key=lambda p: 0 if p["url"].split("fit-")[0] + p["url"].split(";")[-1] == mk else 1)
    L["photos"] = photos
    mm = re.search(r'"responseRate":\s*([\d.]+)', html)
    rt = re.search(r'"responseTime":\s*(\d+)', html)
    if mm:
        L["host_response"] = f"{float(mm.group(1)) * 100:.0f}% response rate" + (
            f", ~{int(rt.group(1)) // 60}h typical reply" if rt else "")
    rv = re.search(r'"room_rating_count":\s*(\d+)', html)
    L["reviews"] = int(rv.group(1)) if rv else 0
    ra = re.search(r'"room_aggregate_rating_value":\s*"?([\d.]+)', html)
    L["rating"] = float(ra.group(1)) / 5 if ra else None
    L["kind"] = "venue room"
    if L["availability"]["status"] == "UNKNOWN":
        L["availability"] = {"status": "INQUIRE", "detail": L["availability"]["detail"]
                             if "hours" in L["availability"]["detail"]
                             else "Tagvenue has no public calendar; enquire for date"}
    L["enriched"] = True
    return L
