"""Manhattan geography: ZIP -> neighborhood, borough gate, distance to an anchor point."""
from __future__ import annotations

import math

# Manhattan ZIPs (USPS) -> the neighborhood name a producer would use.
MANHATTAN_ZIPS = {
    "10001": "Chelsea / Penn Station", "10002": "Lower East Side", "10003": "Union Sq / East Village",
    "10004": "Financial District", "10005": "Financial District", "10006": "Financial District",
    "10007": "Tribeca / City Hall", "10009": "East Village", "10010": "Flatiron / Gramercy",
    "10011": "Chelsea", "10012": "SoHo / NoHo", "10013": "Tribeca / SoHo", "10014": "West Village / Meatpacking",
    "10016": "Murray Hill / NoMad", "10017": "Midtown East", "10018": "Garment District",
    "10019": "Midtown West / Hell's Kitchen", "10020": "Rockefeller Center", "10021": "Upper East Side",
    "10022": "Midtown East", "10023": "Upper West Side", "10024": "Upper West Side",
    "10025": "Upper West Side", "10026": "Harlem", "10027": "Harlem", "10028": "Upper East Side",
    "10029": "East Harlem", "10030": "Harlem", "10031": "Hamilton Heights", "10032": "Washington Heights",
    "10033": "Washington Heights", "10034": "Inwood", "10035": "East Harlem", "10036": "Midtown / Times Sq",
    "10037": "Harlem", "10038": "Seaport / FiDi", "10039": "Harlem", "10040": "Washington Heights",
    "10044": "Roosevelt Island", "10065": "Upper East Side", "10069": "Upper West Side",
    "10075": "Upper East Side", "10103": "Midtown", "10110": "Midtown", "10111": "Midtown",
    "10112": "Midtown", "10115": "Morningside Heights", "10118": "Midtown / Herald Sq",
    "10119": "Penn Station", "10120": "Garment District", "10121": "Penn Station", "10122": "Garment District",
    "10123": "Garment District", "10128": "Upper East Side", "10151": "Midtown", "10152": "Midtown East",
    "10153": "Midtown", "10154": "Midtown East", "10165": "Midtown East", "10166": "Midtown East",
    "10167": "Midtown East", "10168": "Midtown East", "10169": "Midtown East", "10170": "Midtown East",
    "10171": "Midtown East", "10172": "Midtown East", "10173": "Midtown East", "10174": "Midtown East",
    "10177": "Midtown East", "10199": "Penn Station", "10271": "Financial District",
    "10278": "Tribeca / City Hall", "10279": "Financial District", "10280": "Battery Park City",
    "10281": "Battery Park City", "10282": "Battery Park City",
}

# Rough Manhattan outline (lng, lat) for listings with no ZIP. Clockwise from the Battery.
MANHATTAN_POLY = [
    (-74.0192, 40.7003), (-74.0186, 40.7130), (-74.0130, 40.7270), (-74.0110, 40.7420),
    (-74.0080, 40.7570), (-73.9990, 40.7720), (-73.9880, 40.7870), (-73.9720, 40.8090),
    (-73.9610, 40.8250), (-73.9480, 40.8460), (-73.9370, 40.8640), (-73.9300, 40.8770),
    (-73.9100, 40.8760), (-73.9270, 40.8560), (-73.9330, 40.8350), (-73.9340, 40.8100),
    (-73.9290, 40.7980), (-73.9410, 40.7790), (-73.9580, 40.7590), (-73.9680, 40.7430),
    (-73.9720, 40.7270), (-73.9750, 40.7120), (-73.9970, 40.7080), (-74.0080, 40.7020),
]


def _in_poly(lng: float, lat: float, poly=MANHATTAN_POLY) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def is_manhattan(zipcode: str | None, lat: float | None, lng: float | None, city: str | None = None) -> bool:
    z = (zipcode or "").strip()[:5]
    if z:
        return z in MANHATTAN_ZIPS or (z.startswith(("100", "101", "102")) and z not in ("10301",))
    if lat is not None and lng is not None:
        return _in_poly(lng, lat)
    return (city or "").strip().lower() in ("manhattan",)


def neighborhood(zipcode: str | None, fallback: str = "") -> str:
    return MANHATTAN_ZIPS.get((zipcode or "")[:5], fallback or "Manhattan")


def miles(lat1, lng1, lat2, lng2) -> float:
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
