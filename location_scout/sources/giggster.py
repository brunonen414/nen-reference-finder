"""Giggster adapter.

Discovery: the site's own paginated search endpoint (api.giggster.com/locations/ft-search),
the same path the public /find pages publish in their HTML. Sweeps every listing inside the
brief's bounding box that allows production, then keeps Manhattan by ZIP.

Enrichment (per shortlisted listing):
  * api.giggster.com/locations/{id}/images  -> every photo + the host's caption for it
  * giggster.com/listing/{slug}             -> public page: features, amenities, access options,
                                               size/height, and the embedded availability calendar
The private calendar API is permission-gated; we only read what the public page shows.
"""
from __future__ import annotations

import html as htmllib
import json
import re
from urllib.parse import urlencode

from .. import geo
from ..net import Blocked
from . import blank

API = "https://api.giggster.com"
SITE = "https://giggster.com"
JSON_HDR = {"Accept": "application/json", "Origin": SITE, "Referer": SITE + "/find/manhattan--ny"}

# Giggster bills production by crew size. lvl0 = 1-5 people, lvl1 = 6-15, lvl2 = 16-30.
TIER_LABEL = {"lvl0": "1-5 crew", "lvl1": "6-15 crew", "lvl2": "16-30 crew", "lvl3": "31-45 crew"}


def _search_url(bbox: dict, offset: int, activity: str) -> str:
    ne, sw = bbox["ne"], bbox["sw"]
    q = {
        "country": "US",
        "geo": f"{ne['lat']},{ne['lng']},{sw['lat']},{sw['lng']}",
        "includes": "owner", "limit": 20, "offset": offset, "place": "Manhattan",
        "q_activity": activity, "s[price-lvl0-hourly]": "any",
        "sort_by": "geo", "sort_order": "desc",
    }
    return f"{API}/locations/ft-search?{urlencode(q)}"


def _price(props: dict, tier: str):
    """Hourly production rate for the crew tier, falling back to the nearest published tier."""
    order = [tier, "lvl1", "lvl2", "lvl0", "base"]
    for t in order:
        key = "price-base-hourly" if t == "base" else f"price-{t}-hourly"
        v = (props.get(key) or {}).get("value")
        if v:
            used = t if t != "base" else "base"
            return float(v), used
    return None, ""


def _from_search_item(it: dict, tier: str) -> dict:
    url = f"{SITE}/listing/{it['slug']}"
    L = blank("giggster", it["id"], url)
    a = it.get("address") or {}
    g = it.get("geolocation") or {}
    props = it.get("properties") or {}
    L["title"] = htmllib.unescape(it.get("title") or "")
    L["description"] = htmllib.unescape(it.get("description") or "")
    L["zip"] = (a.get("zipcode") or "")[:5]
    L["lat"], L["lng"] = g.get("lat"), g.get("lng")
    L["manhattan"] = geo.is_manhattan(L["zip"], L["lat"], L["lng"], a.get("city"))
    L["neighborhood"] = geo.neighborhood(L["zip"], a.get("neighborhood") or "")
    L["price_hr"], used = _price(props, tier)
    L["price_note"] = (f"${L['price_hr']:,.0f}/hr ({TIER_LABEL.get(used, used)} rate)"
                       if L["price_hr"] else "price on request")
    L["min_hours"] = (props.get("min-hours") or {}).get("value")
    L["max_attendees"] = ((props.get("max-attendees-production") or {}).get("value")
                          or (props.get("max-attendees") or {}).get("value"))
    size_cm2 = (props.get("property-size") or {}).get("value")
    L["size_sqft"] = round(size_cm2 / 929.0304) if size_cm2 else None
    ib = (props.get("instant-booking") or {}).get("values") or []
    L["instant_book"] = ", ".join(v.replace("::", " up to ") + " crew" for v in ib if v.startswith("production"))
    r = it.get("rating") or {}
    L["rating"] = r.get("summary")
    L["bookings"] = it.get("bookings_count")
    L["kind"] = it.get("primary_type") or it.get("category") or ""
    owner = it.get("owner") or {}
    L["host"] = owner.get("name") or ""
    if owner.get("host_response_speed_category"):
        L["host_response"] = (f"responds {owner['host_response_speed_category'].replace('_', ' ')}, "
                              f"{owner.get('host_response_rate', '?')}% rate")
    L["superhost"] = bool(it.get("superhost"))
    L["photos"] = [{"url": _img(im), "caption": (im.get("description") or "").strip()}
                   for im in (it.get("images") or []) if _img(im)]
    L["captions"] = [p["caption"] for p in L["photos"] if p["caption"]]
    return L


def _img(im: dict) -> str:
    s = im.get("sizes") or {}
    for k in ("gallery_1", "mid_x3", "portrait_mid_x2", "full_hd"):
        if s.get(k, {}).get("url"):
            return s[k]["url"]
    return im.get("url") or ""


def discover(fetcher, brief: dict, log=print) -> list[dict]:
    bbox = brief["area"]["bbox"]
    tier = brief.get("crew_tier", "lvl1")
    out, seen = [], set()
    for activity in brief.get("giggster_activities", ["production"]):
        offset, total = 0, None
        while True:
            url = _search_url(bbox, offset, activity)
            try:
                d = fetcher.get(url, headers=JSON_HDR, as_json=True, check_robots=False,
                                max_age_s=12 * 3600)
            except Blocked as e:
                log(f"  giggster search blocked: {e}")
                break
            total = d.get("total", 0) if total is None else total
            items = d.get("items") or []
            for it in items:
                if it["id"] in seen:
                    continue
                seen.add(it["id"])
                out.append(_from_search_item(it, tier))
            offset += 20
            if not items or offset >= min(total, 10000):
                break
        log(f"  giggster[{activity}]: swept {total} listings in bbox")
    return out


# ---- enrichment ---------------------------------------------------------------------------
def _blob(html: str, sel: str):
    m = re.search(r'<script type="application/json" data-gig-selector="%s">(.*?)</script>' % re.escape(sel),
                  html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def availability(cal: dict | None, date: str, start: str, end: str) -> dict:
    """Read the public calendar for one date and a call window like 08:30-17:45."""
    if not cal or "dates" not in cal:
        return {"status": "UNKNOWN", "detail": "no public calendar"}
    abf = cal.get("allow_booking_from")
    if abf and abf > date:
        return {"status": "BLOCKED", "detail": f"host only takes bookings from {abf}"}
    day = (cal.get("dates") or {}).get(date)
    if day is None:
        # the blob only lists dates that carry blocks/bookings/requests; inside from..to = nothing on it
        if cal.get("from", "") <= date <= cal.get("to", "9999"):
            if not cal.get("dates"):
                return {"status": "OPEN", "detail": f"no blocks on the host calendar for {date} "
                        "(calendar is completely empty, so less reliable: confirm)"}
            return {"status": "OPEN", "detail": f"no blocks on the host calendar for {date}"}
        return {"status": "UNKNOWN", "detail": "date outside published calendar"}
    if day.get("unavailable"):
        why = "booked" if day.get("has-bookings") else "blocked by host"
        return {"status": "BLOCKED", "detail": f"{why} all day {date}"}
    s, e = _hm(start), _hm(end)
    hits, open_hours = [], []
    for iv in day.get("intervals") or []:
        a, b = _hm(iv["from"]), _hm(iv["to"] if iv["to"] != "24:00" else "23:59") + (1 if iv["to"] == "24:00" else 0)
        if a < e and b > s:
            (open_hours if iv.get("type") == "disabled-by-open-hours" else hits).append(f"{iv['from']}-{iv['to']}")
    notes = []
    if day.get("has-requests"):
        notes.append("other renters have pending requests this day")
    if hits:
        return {"status": "PARTIAL", "detail": f"blocked {', '.join(sorted(set(hits)))} on {date}"
                + (f"; {'; '.join(notes)}" if notes else "")}
    if open_hours:
        return {"status": "PARTIAL", "detail": f"host's open-hours setting blocks {', '.join(sorted(set(open_hours)))} "
                f"on {date}; ask whether {start}-{end} works" + (f"; {'; '.join(notes)}" if notes else "")}
    return {"status": "OPEN", "detail": f"calendar open {start}-{end} on {date}"
            + (f"; {'; '.join(notes)}" if notes else "")}


def enrich(fetcher, L: dict, brief: dict) -> dict:
    sh = brief["shoot"]
    try:
        imgs = fetcher.get(f"{API}/locations/{L['id']}/images?limit=100&offset=0",
                           headers=JSON_HDR, as_json=True, check_robots=False, max_age_s=72 * 3600)
        photos = [{"url": _img(im), "caption": (im.get("description") or "").strip()}
                  for im in (imgs.get("items") or []) if _img(im)]
        if photos:
            L["photos"] = photos
            L["captions"] = [p["caption"] for p in photos if p["caption"]]
    except Exception as e:                                   # noqa: BLE001 - keep crawling
        L["errors"].append(f"images: {e}")

    try:
        page = fetcher.get(L["url"], max_age_s=3 * 3600)    # calendar freshness matters
    except Exception as e:                                   # noqa: BLE001
        L["errors"].append(f"page: {e}")
        return L
    L["features"] = [x.get("label", "") for x in (_blob(page, "location-features") or []) if x.get("label")]
    L["features"] = [f for f in L["features"] if not f.lower().startswith("show all")]
    L["amenities"] = [x.get("label", "") for x in (_blob(page, "location-amenities") or []) if x.get("label")]
    for d in _blob(page, "location-details") or []:
        if d.get("label") == "Height" and d.get("value"):
            m = re.search(r"([\d.]+)\s*ft", d["value"])
            L["ceiling_ft"] = float(m.group(1)) if m else L["ceiling_ft"]
        if d.get("label") == "Property size" and d.get("value"):
            m = re.search(r"([\d,.]+)", d["value"])
            L["size_sqft"] = round(float(m.group(1).replace(",", ""))) if m else None
    m = re.search(r'ld-prop--label">\s*Access options\s*</span>\s*<span class="ld-prop--value">([^<]+)<', page)
    L["access"] = htmllib.unescape(m.group(1).strip()) if m else ""
    m = re.search(r'ld-prop--label">\s*Truck/Motorhome parking\s*</span>\s*<span class="ld-prop--value">([^<]+)<', page)
    if m:
        L["truck_parking"] = m.group(1).strip()
    rv = _blob(page, "reviews") or {}
    L["reviews"] = rv.get("total")
    L["review_snippets"] = [(x.get("text") or x.get("comment") or "")[:220]
                            for x in (rv.get("items") or [])[:3] if (x.get("text") or x.get("comment"))]
    L["availability"] = availability(_blob(page, "calendar"), sh["date"], sh["call"], sh["wrap"])
    L["enriched"] = True
    return L
