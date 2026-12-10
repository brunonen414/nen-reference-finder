"""Score listings against a brief.

look  (0-100): how close the space reads to the reference look, from weighted terms found in
               the title, host feature tags, per-photo captions and description. Each term
               counts once per field; the sum is squashed so piling on adjectives can't win.
fit   (pts)  : practical needs for the shoot day: date availability, distance to the anchor,
               crew capacity, natural light, load-in access, tables for b-roll, multiple setups.
total        : look * look_weight + fit
"""
from __future__ import annotations

import math
import re

from . import geo

FIELD_W = {"title": 1.6, "features": 1.5, "captions": 1.2, "description": 1.0}
# Whole-word match that still allows a plural "s": "bar" hits "bars" but not "bare",
# "tech" doesn't fire on "technology". Works after non-word endings like 12' too.
_TAIL = r"(?![a-rt-z0-9])"


def _rx(pat: str) -> re.Pattern:
    return re.compile(r"\b(?:%s)%s" % (pat, _TAIL), re.I)


def _label(pat: str) -> str:
    """Human label for a pattern: collapse (?:a|b) groups to 'a', take the first top-level option."""
    s = pat
    while True:
        t = re.sub(r"\(\?:([^()]*)\)(\??)", lambda m: "" if m.group(2) else m.group(1).split("|")[0], s)
        if t == s:
            break
        s = t
    s = s.split("|")[0]
    s = re.sub(r"\[([^\]]*)\]\??", lambda m: " " if "-" in m.group(1) or " " in m.group(1) else m.group(1)[0], s)
    s = re.sub(r"\\[bdws]|[\\?()+*{}]|\d+(?:,\d+)?(?=\})", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _compile(terms: dict) -> list[tuple[re.Pattern, float, str]]:
    return [(_rx(pat), float(w), _label(pat)) for pat, w in terms.items()]


class Scorer:
    def __init__(self, brief: dict):
        self.brief = brief
        self.pos = _compile(brief["look"]["positive"])
        self.neg = _compile(brief["look"]["negative"])
        self.needs = {k: _rx(v) for k, v in brief["needs_patterns"].items()}
        a = brief["area"]["anchor"]
        self.anchor = (a["lat"], a["lng"])
        self.pitched = [p.lower() for p in brief.get("already_pitched", [])]

    def _fields(self, L: dict) -> dict:
        return {
            "title": L.get("title", ""),
            "features": " | ".join(L.get("features", []) + L.get("amenities", [])),
            "captions": " | ".join(L.get("captions", [])),
            "description": L.get("description", ""),
        }

    def look(self, L: dict) -> tuple[float, list[str], list[str]]:
        f = self._fields(L)
        raw, hits, flags = 0.0, {}, {}
        for rx, w, label in self.pos:
            got = [FIELD_W[k] for k, txt in f.items() if txt and rx.search(txt)]
            if got:
                # strongest field counts fully, each extra field adds a little corroboration
                v = w * (max(got) + 0.25 * (len(got) - 1))
                raw += v
                hits[label] = hits.get(label, 0) + v
        for rx, w, label in self.neg:
            # descriptions list every use case ("great for podcasts, parties..."), so a negative
            # there counts half; captions/features/title describe the actual room and count fully
            got = [FIELD_W[k] * (0.5 if k == "description" else 1.0)
                   for k, txt in f.items() if txt and rx.search(txt)]
            if got:
                v = w * max(got)                              # w is negative
                raw += v
                flags[label] = flags.get(label, 0) + v
        score = 100 * (1 - math.exp(-max(raw, 0) / 38.0))
        top_hits = [k for k, _ in sorted(hits.items(), key=lambda kv: -kv[1])][:8]
        top_flags = [k for k, _ in sorted(flags.items(), key=lambda kv: kv[1])][:5]
        return round(score, 1), top_hits, top_flags

    def fit(self, L: dict) -> tuple[float, list[str]]:
        b, pts, why = self.brief, 0.0, []
        txt = " ".join(self._fields(L).values()) + " " + L.get("access", "")
        st = L["availability"]["status"]
        av = {"OPEN": 14, "PARTIAL": 4, "INQUIRE": 0, "UNKNOWN": 0, "BLOCKED": -45}[st]
        pts += av
        why.append(f"{b['shoot']['weekday']}: {st.lower()}")

        if L.get("lat") is not None:
            d = geo.miles(L["lat"], L["lng"], *self.anchor)
            L["miles_to_anchor"] = round(d, 1)
            pts += 9 if d <= 1.0 else 6 if d <= 2.0 else 3 if d <= 3.5 else -2
        cap = L.get("max_attendees")
        if cap and cap < b["shoot"]["crew_estimate"]:
            pts -= 12
            why.append(f"capacity only {cap}")
        sq = L.get("size_sqft")
        if sq and sq < 700:
            pts -= 14
            why.append(f"only {int(sq):,} sq ft")
        elif sq and sq < 1000:
            pts -= 6
            why.append(f"small ({int(sq):,} sq ft)")
        for key, val in (("natural_light", 4), ("load_in", 4), ("table", 4), ("multi_setup", 3), ("blackout", 2)):
            if self.needs[key].search(txt):
                pts += val
                why.append(key.replace("_", " "))
        if L.get("ceiling_ft") and L["ceiling_ft"] >= 12:
            pts += 2
        if L.get("bookings"):
            pts += min(4, math.log1p(L["bookings"]))
        if L.get("rating") and L["rating"] >= 0.95 and (L.get("reviews") or L.get("bookings") or 0) >= 3:
            pts += 2
        if L.get("price_hr") and L["price_hr"] > b.get("soft_max_hourly", 600):
            pts -= 4
            why.append("pricey")
        return round(pts, 1), why

    def already_pitched(self, L: dict) -> str:
        t = (L.get("title") or "").lower()
        for p in self.pitched:
            name = p.split("::")[-1].strip()
            if name and (name in t or t in name):
                return p.split("::")[0].strip()
        return ""

    def score(self, L: dict) -> dict:
        L["look"], L["look_hits"], L["look_flags"] = self.look(L)
        L["fit"], L["fit_notes"] = self.fit(L)
        L["total"] = round(L["look"] * self.brief.get("look_weight", 0.75) + L["fit"], 1)
        L["pitched"] = self.already_pitched(L)
        return L
