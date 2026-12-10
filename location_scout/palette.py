"""Cheap palette check: how much a photo reads like raw/polished concrete rather than wood, brick,
neon or white-box studio. No ML, only HSV pixel stats, so it runs anywhere. It finds candidates whose
listing text undersells them; it doesn't replace looking at the photos.
"""
from __future__ import annotations

import io


def stats(raw: bytes) -> dict | None:
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:                                   # noqa: BLE001
        return None
    im.thumbnail((128, 128))
    hsv = list(im.convert("HSV").getdata())
    n = len(hsv) or 1
    grey = warm = vivid = white = dark = 0
    for h, s, v in hsv:
        if v < 40:
            dark += 1
        elif s < 38 and v <= 205:
            grey += 1                                   # concrete, steel, stone, overcast window light
        elif s < 30 and v > 205:
            white += 1                                  # blown-out white box / white walls
        if 6 <= h <= 34 and s > 80 and v > 50:
            warm += 1                                   # wood floors, brick, orange furniture
        if s > 150 and v > 80:
            vivid += 1                                  # neon, murals, saturated decor
    return {"grey": grey / n, "warm": warm / n, "vivid": vivid / n, "white": white / n, "dark": dark / n}


def concrete_score(st: dict) -> float:
    """~0.5+ is concrete-heavy; below 0 is warm/colourful."""
    return round(st["grey"] - 0.9 * st["warm"] - 0.7 * st["vivid"] - 0.25 * st["white"], 3)


def listing_score(fetcher, L: dict, n: int = 2) -> float | None:
    vals = []
    for p in (L.get("photos") or [])[:n]:
        raw = fetcher.get_bytes(p["url"])
        st = stats(raw) if raw else None
        if st:
            vals.append(concrete_score(st))
    return round(sum(vals) / len(vals), 3) if vals else None
