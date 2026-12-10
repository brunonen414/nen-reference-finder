"""Build the Nen house-style location sheet (.xlsx) from crawl results + optional hand vetting.

Layout follows the existing NEN project location sheets (NEW PICKS / OLD PICKS tabs):
  # | STYLES | FEATURES | AREA | LISTING PHOTO #1 | LISTING PHOTO #2 | PRICE (N HRS) | LINK TO PAGE |
  CLIENT SELECTIONS | STATUS | NEN RATING | VISUAL AND AUDIO | ACCESSIBILITY | OTHER NOTES
with the CLIENT_PROJECT_Casting/Locations template's header colours, body tints, dropdowns,
row heights and frozen header.

Vetting JSON (all optional), keyed by listing url:
  {"<url>": {"pick": 1 | "more" | "drop", "rating": "9/10", "styles": "...", "features": "...",
             "area": "...", "visual_audio": "...", "access": "...", "notes": "...",
             "photos": [i, j]},              # indexes into the listing's photos for PHOTO #1/#2
   "_peerspace": [{"title", "url", "area", "price", "why", "status"}],
   "_why_not_current": ["...", ...], "_summary": ["...", ...]}
"""
from __future__ import annotations

import glob
import io
import os
import re
from datetime import datetime

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.drawing.image import Image as XLImage
from openpyxl.drawing.spreadsheet_drawing import AnchorMarker, OneCellAnchor
from openpyxl.drawing.xdr import XDRPositiveSize2D
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.utils.units import pixels_to_EMU
from openpyxl.worksheet.datavalidation import DataValidation

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---- house palette (from CLIENT_PROJECT_Casting/Locations) --------------------------------
H_LOCATION, H_VIBE, H_PRICE, H_LINK = "660000", "E69138", "6AA84F", "76A5AF"
H_NOTES, H_EXPERIENCE, H_CLIENT, H_STATUS = "A64D79", "980000", "3C78D8", "000000"
TINT = {H_LOCATION: "E6B8AF", H_VIBE: "FCE5CD", H_PRICE: "D9EAD3", H_LINK: "D0E0E3",
        H_NOTES: "EAD1DC", H_EXPERIENCE: "F4CCCC", H_CLIENT: "C9DAF8", H_STATUS: "B7B7B7"}
STATUS_LIST = "LOCKED,AVAILABLE,AWAITING AVAIL,NO LONGER AVAIL"
CLIENT_LIST = "TOP CHOICE,BACKUP 1,BACKUP 2,NO GO,SELECT"
STATUS_MAP = {"OPEN": "AVAILABLE", "PARTIAL": "AWAITING AVAIL", "INQUIRE": "AWAITING AVAIL",
              "UNKNOWN": "AWAITING AVAIL", "BLOCKED": "NO LONGER AVAIL"}
SOURCE_NAME = {"giggster": "Giggster", "tagvenue": "Tagvenue", "peerspace": "Peerspace"}

HEAD_FONT = Font(name="Arial", size=11, color="FFFFFF")
BODY_FONT = Font(name="Arial", size=11, color="000000")
RANK_FONT = Font(name="Roboto", size=11, bold=True, color="434343")
LINK_FONT = Font(name="Arial", size=11, color="1155CC", underline="single")
WRAP_TOP = Alignment(vertical="center", wrap_text=True)
HEAD_AL = Alignment(horizontal="left", vertical="center", wrap_text=True)
THIN = Side(style="thin", color="FFFFFF")
GRID = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

PHOTO_COL_W = 39            # chars ~ 278 px
ROW_H_PT = 130.5            # ~174 px
PHOTO_BOX = (266, 166)      # px, leaves a small margin inside the cell


def fill(hex_):
    return PatternFill("solid", fgColor=hex_)


def sheet_status(L):
    a = L.get("availability") or {}
    st = STATUS_MAP.get(a.get("status", "UNKNOWN"), "AWAITING AVAIL")
    if st == "AVAILABLE" and "completely empty" in a.get("detail", ""):
        return "AWAITING AVAIL"                      # an untouched calendar proves little
    return st


# ---- text builders (used when the vetting file doesn't say otherwise) ----------------------
def _title_case(s):
    return " ".join(w if w.isupper() else w[:1].upper() + w[1:] for w in s.split())


def auto_styles(L):
    hits = [h for h in (L.get("look_hits") or [])][:5]
    return " · ".join(_title_case(h) for h in hits) or "-"


def _cap(L):
    """Capacity for display; Giggster uses 99999 for 'no limit set'."""
    c = L.get("max_attendees")
    return c if c and c < 9999 else None


def auto_features(L):
    out = []
    if L.get("size_sqft"):
        out.append(f"~{int(L['size_sqft']):,} sq ft")
    if L.get("ceiling_ft"):
        out.append(f"{L['ceiling_ft']:g} ft ceilings")
    if _cap(L):
        out.append(f"Up to {_cap(L)} people")
    needs = [n for n in (L.get("fit_notes") or [])
             if n in ("natural light", "load in", "table", "multi setup", "blackout")]
    label = {"natural light": "Natural light", "load in": "Freight / easy load-in", "table": "Has a worktable",
             "multi setup": "Room for 2+ setups", "blackout": "Blackout possible"}
    out += [label[n] for n in needs]
    keep = ("window", "light", "concrete", "column", "table", "desk", "freight", "elevator", "ceiling",
            "loft", "industrial", "brick", "furniture", "wifi", "kitchen", "blackout", "parking")
    seen = {o.lower() for o in out}
    for ft in (L.get("features") or []) + (L.get("amenities") or []):
        if any(k in ft.lower() for k in keep) and ft.lower() not in seen and len(out) < 9:
            out.append(ft)
            seen.add(ft.lower())
    return "\n".join(f"• {o}" for o in out) or "-"


def auto_area(L, brief):
    bits = [L.get("neighborhood") or "Manhattan"]
    addr = L.get("address") or ""
    if addr:
        bits.append(addr)
    elif L.get("zip"):
        bits.append(L["zip"])
    if L.get("miles_to_anchor") is not None:
        anchor = brief.get("area", {}).get("anchor", {}).get("name", "anchor")
        bits.append(f"{L['miles_to_anchor']:.1f} mi to {anchor}")
    return "\n".join(bits)


def price_text(L, brief):
    hrs = brief["shoot"]["billed_hours"]
    hr = L.get("price_hr")
    if not hr:
        return "Price on request" + (f"\n{L['price_note']}" if L.get("price_note") else "")
    note = (L.get("price_note") or "").strip()
    if "/day" in note or "minimum spend" in note.lower():
        return f"{note}\n(≈ ${hr:,.0f}/hr over {hrs} hrs)"
    s = f"${hr:,.0f}/hr\n≈ ${hr * hrs:,.0f} for {hrs} hrs"
    if L.get("min_hours"):
        s += f"\n{L['min_hours']:g} hr minimum"
    if note and "/hr" not in note:
        s += f"\n{note}"
    if L["source"] == "giggster":
        s += "\n(6-15 crew rate, before fees)"
    return s


def auto_visual(L):
    parts = []
    if L.get("look_hits"):
        parts.append("Reads as: " + ", ".join(L["look_hits"][:6]) + ".")
    if L.get("look_flags"):
        parts.append("Watch: " + ", ".join(L["look_flags"][:4]) + ".")
    return "\n".join(parts) or "-"


def auto_access(L):
    parts = []
    if L.get("access"):
        parts.append(L["access"])
    if L.get("min_hours"):
        parts.append(f"{L['min_hours']:g} hr min booking")
    parts.append("Confirm 8:30am load-in + freight/elevator for cases")
    return "\n".join(parts)


def short_avail(L, brief):
    """One compact line on Friday availability for the notes column (ALL SCRAPED keeps the full detail)."""
    a = L.get("availability") or {}
    date = brief["shoot"]["date"]
    s, d = a.get("status", "?"), (a.get("detail") or "")
    d = d.replace(f" on {date}", "").replace(f" for {date}", "")
    day = f"FRI {date[5:7].lstrip('0')}/{date[8:]}"
    if s == "OPEN" and "completely empty" in d:
        return f"{day}: open on paper (host calendar is empty, so confirm)"
    if s == "OPEN" and d.startswith("no blocks"):
        return f"{day}: OPEN (no blocks on the host calendar)"
    if s == "INQUIRE":
        hours = d.split("; no public calendar")[0] if "hours" in d else ""
        return f"{day}: ENQUIRE (no public calendar)" + (f". {hours[0].upper()}{hours[1:]}" if hours else "")
    return f"{day}: {s}" + (f" ({d})" if d else "")


def auto_notes(L, brief, vet_notes=""):
    parts = [short_avail(L, brief)]
    if vet_notes:
        parts.append(vet_notes)
    stats = []
    if L.get("bookings"):
        stats.append(f"{L['bookings']} booking{'s' if L['bookings'] != 1 else ''}")
    if L.get("reviews"):
        r = f"{L['reviews']} review{'s' if L['reviews'] != 1 else ''}"
        if L.get("rating"):
            r += f" ({L['rating']:.0%} positive)" if L["rating"] <= 1 else f" ({L['rating']:g}/5)"
        stats.append(r)
    if L.get("host_response") and not re.search(r"\b(host|replies|reply)\b", vet_notes, re.I):
        stats.append(L["host_response"])
    if stats:
        parts.append(" · ".join(stats))
    if L.get("pitched"):
        parts.append(f"Already pitched ({L['pitched']})")
    return "\n".join(parts)


def fit_height(texts_widths, base=ROW_H_PT, line_pt=14.0, pad=8):
    """Rough wrapped-line count so long notes grow the row instead of being clipped."""
    need = 0
    for text, width in texts_widths:
        per_line = max(8, int(width * 1.05))
        lines = sum(max(1, -(-len(seg) // per_line)) for seg in str(text or "").split("\n"))
        need = max(need, lines * line_pt + pad)
    return max(base, need)


# ---- images ---------------------------------------------------------------------------------
def _thumb(raw: bytes, box=PHOTO_BOX):
    from PIL import Image
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    bw, bh = box
    # cover-crop to the box so every cell looks the same
    r = max(bw / im.width, bh / im.height)
    im = im.resize((max(bw, int(im.width * r)), max(bh, int(im.height * r))), Image.LANCZOS)
    x, y = (im.width - bw) // 2, (im.height - bh) // 2
    im = im.crop((x, y, x + bw, y + bh))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=82)
    b.seek(0)
    return b, im.size


def place_image(ws, raw_or_buf, cell_col: int, cell_row: int, box=PHOTO_BOX, pad=(6, 4)):
    try:
        buf, (w, h) = _thumb(raw_or_buf, box)
    except Exception:                                    # noqa: BLE001
        return False
    img = XLImage(buf)
    img.width, img.height = w, h
    marker = AnchorMarker(col=cell_col - 1, colOff=pixels_to_EMU(pad[0]), row=cell_row - 1,
                          rowOff=pixels_to_EMU(pad[1]))
    img.anchor = OneCellAnchor(_from=marker, ext=XDRPositiveSize2D(pixels_to_EMU(w), pixels_to_EMU(h)))
    ws.add_image(img)
    return True


def pick_photos(L, v):
    ph = L.get("photos") or []
    idx = v.get("photos") or [0, 1]
    out = [ph[i]["url"] for i in idx if isinstance(i, int) and 0 <= i < len(ph)]
    for p in ph:                                     # pad if vetting gave fewer than two
        if len(out) >= 2:
            break
        if p["url"] not in out:
            out.append(p["url"])
    return out[:2]


# ---- sheets ---------------------------------------------------------------------------------
PICK_COLS = [  # header, header fill, width
    ("#", H_LOCATION, 6), ("STYLES", H_VIBE, 24), ("FEATURES", H_VIBE, 30), ("AREA", H_LOCATION, 22),
    ("LISTING PHOTO #1", H_LOCATION, PHOTO_COL_W), ("LISTING PHOTO #2", H_LOCATION, PHOTO_COL_W),
    ("PRICE ({hrs} HRS)", H_PRICE, 20), ("LINK TO PAGE", H_LINK, 26), ("CLIENT SELECTIONS", H_CLIENT, 20),
    ("STATUS", H_STATUS, 20), ("NEN RATING", H_NOTES, 13), ("VISUAL AND AUDIO", H_NOTES, 38),
    ("ACCESSIBILITY", H_EXPERIENCE, 30), ("OTHER NOTES", H_NOTES, 58),
]


def _print_setup(ws):
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_TABLOID
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:1"


def _header(ws, cols, hrs=None):
    for j, (name, hx, w) in enumerate(cols, 1):
        c = ws.cell(1, j, name.format(hrs=hrs) if hrs else name)
        c.fill, c.font, c.alignment = fill(hx), HEAD_FONT, HEAD_AL
        ws.column_dimensions[get_column_letter(j)].width = w
    ws.row_dimensions[1].height = 22.5
    ws.freeze_panes = "A2"
    _print_setup(ws)


def _status_rules(ws, col_letter, first, last):
    rng = f"{col_letter}{first}:{col_letter}{last}"
    for val, color, bold in (("LOCKED", "11734B", True), ("AVAILABLE", "11734B", False),
                             ("AWAITING AVAIL", "7F6000", False), ("NO LONGER AVAIL", "990000", False)):
        ws.conditional_formatting.add(rng, FormulaRule(formula=[f'{col_letter}{first}="{val}"'],
                                                       font=Font(color=color, bold=bold)))


def write_picks(ws, rows, brief, vet, fetcher, log=print):
    hrs = brief["shoot"]["billed_hours"]
    _header(ws, PICK_COLS, hrs)
    ws.sheet_properties.tabColor = H_LOCATION
    for i, L in enumerate(rows, 2):
        v = vet.get(L["url"], {})
        rank = i - 1
        vals = [
            rank,
            v.get("styles") or auto_styles(L),
            v.get("features") or auto_features(L),
            v.get("area") or auto_area(L, brief),
            None, None,
            price_text(L, brief),
            None,
            v.get("client", "SELECT"),
            v.get("status") or sheet_status(L),
            v.get("rating") or f"{L['total']:.0f} (auto)",
            v.get("visual_audio") or auto_visual(L),
            v.get("access") or auto_access(L),
            auto_notes(L, brief, v.get("notes", "")),
        ]
        for j, val in enumerate(vals, 1):
            c = ws.cell(i, j, val)
            hx = PICK_COLS[j - 1][1]
            c.fill = fill(TINT[hx])
            c.font = BODY_FONT
            c.alignment = WRAP_TOP
            c.border = GRID
        ws.cell(i, 1).font = RANK_FONT
        ws.cell(i, 1).alignment = Alignment(horizontal="center", vertical="center")
        ws.cell(i, 11).alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.cell(i, 11).font = Font(name="Arial", size=11, bold=True)
        ws.cell(i, 9).alignment = ws.cell(i, 10).alignment = Alignment(vertical="center")
        # hyperlinked title
        lk = ws.cell(i, 8, f"{L['title']}\n({SOURCE_NAME.get(L['source'], L['source'])})")
        lk.hyperlink = L["url"]
        lk.font = LINK_FONT
        lk.alignment = WRAP_TOP
        # photos
        for k, url in enumerate(pick_photos(L, v)):
            raw = fetcher.get_bytes(url)
            if raw:
                place_image(ws, raw, 5 + k, i)
        ws.row_dimensions[i].height = fit_height(
            [(vals[j - 1], PICK_COLS[j - 1][2]) for j in (2, 3, 4, 12, 13, 14)])
    last = max(2, len(rows) + 1)
    dv1 = DataValidation(type="list", formula1=f'"{CLIENT_LIST}"', allow_blank=True)
    dv2 = DataValidation(type="list", formula1=f'"{STATUS_LIST}"', allow_blank=True)
    ws.add_data_validation(dv1)
    ws.add_data_validation(dv2)
    dv1.add(f"I2:I{last + 10}")
    dv2.add(f"J2:J{last + 10}")
    _status_rules(ws, "J", 2, last + 10)
    for val, color in (("TOP CHOICE", "11734B"), ("NO GO", "990000")):
        ws.conditional_formatting.add(f"I2:I{last + 10}", FormulaRule(formula=[f'I2="{val}"'],
                                                                     font=Font(color=color, bold=True)))
    log(f"  {ws.title}: {len(rows)} rows")


ALL_COLS = [
    ("RANK", H_LOCATION, 7), ("TOTAL", H_NOTES, 8), ("LOOK", H_NOTES, 8), ("FIT", H_NOTES, 7),
    ("SOURCE", H_LINK, 11), ("LISTING (LINK)", H_LINK, 44), ("NEIGHBORHOOD", H_LOCATION, 20),
    ("ADDRESS / ZIP", H_LOCATION, 26), ("MI TO MIDTOWN", H_LOCATION, 10), ("$/HR", H_PRICE, 9),
    ("EST. SHOOT DAY", H_PRICE, 12), ("MIN HRS", H_PRICE, 8), ("CAPACITY", H_VIBE, 9),
    ("SQ FT", H_VIBE, 9), ("CEILING FT", H_VIBE, 9), ("FRI AVAIL", H_STATUS, 12),
    ("AVAIL DETAIL", H_STATUS, 34), ("ACCESS", H_EXPERIENCE, 28), ("LOOK MATCHES", H_VIBE, 44),
    ("WATCH-OUTS", H_EXPERIENCE, 28), ("ALREADY PITCHED", H_CLIENT, 18), ("PHOTOS", H_LINK, 8),
    ("NEN REVIEW", H_NOTES, 22),
]


def review_label(L, vet):
    v = vet.get(L["url"], {})
    if isinstance(v.get("pick"), int):
        return f"PICK #{v['pick']}"
    if v.get("pick") == "more":
        return "MORE OPTIONS"
    if v.get("pick") == "drop":
        return "DROPPED"
    if L["url"] in vet.get("_reviewed_off_look", ()):
        return "Photos checked: off-look"
    for u, vv in vet.items():                        # same space listed on another platform
        if not u.startswith("_") and isinstance(vv, dict) and L["url"] in (vv.get("notes") or ""):
            return f"Same space as PICK #{vv['pick']}" if isinstance(vv.get("pick"), int) else "Same space as a pick"
    return ""


def write_all(ws, listings, hours_ref, vet=None):
    vet = vet or {}
    off = set(vet.get("_reviewed_off_look", []))
    vet = {**vet, "_reviewed_off_look": off}
    _header(ws, ALL_COLS)
    ws.sheet_properties.tabColor = "434343"
    for i, L in enumerate(listings, 2):
        a = L.get("availability") or {}
        vals = [L.get("rank"), round(L["total"], 1), round(L["look"], 1), round(L["fit"], 1),
                SOURCE_NAME.get(L["source"], L["source"]), L["title"], L.get("neighborhood"),
                L.get("address") or L.get("zip"),
                round(L["miles_to_anchor"], 2) if L.get("miles_to_anchor") is not None else None,
                L.get("price_hr"), None, L.get("min_hours"), _cap(L),
                int(L["size_sqft"]) if L.get("size_sqft") else None, L.get("ceiling_ft"),
                a.get("status"), a.get("detail"), L.get("access"),
                ", ".join(L.get("look_hits") or []), ", ".join(L.get("look_flags") or []),
                L.get("pitched") or "", len(L.get("photos") or []), review_label(L, vet)]
        for j, val in enumerate(vals, 1):
            c = ws.cell(i, j, val if val != "" else None)
            c.font = Font(name="Arial", size=10)
            c.alignment = Alignment(vertical="top", wrap_text=j in (6, 17, 18, 19, 20))
        ws.cell(i, 6).hyperlink = L["url"]
        ws.cell(i, 6).font = Font(name="Arial", size=10, color="1155CC", underline="single")
        ws.cell(i, 11, f'=IF(J{i}="","",J{i}*{hours_ref})')
        ws.cell(i, 11).font = Font(name="Arial", size=10)
        ws.cell(i, 10).number_format = ws.cell(i, 11).number_format = '"$"#,##0'
        ws.cell(i, 9).number_format = "0.0"
        ws.cell(i, 14).number_format = "#,##0"
    last = len(listings) + 1
    ws.auto_filter.ref = f"A1:{get_column_letter(len(ALL_COLS))}{last}"
    _status_rules(ws, "P", 2, last)
    for val, color in (("OPEN", "11734B"), ("BLOCKED", "990000"), ("PARTIAL", "7F6000"), ("INQUIRE", "1155CC")):
        ws.conditional_formatting.add(f"P2:P{last}", FormulaRule(formula=[f'P2="{val}"'], font=Font(color=color,
                                                                                                   bold=True)))
    c = ws.cell(1, 11)
    c.comment = Comment(f"$/hr × billed hours (BRIEF tab, {hours_ref}). Excludes platform fees, "
                        "insurance, overtime and cleaning.", "location_scout")


def write_peerspace(ws, leads):
    cols = [("#", H_LOCATION, 6), ("LISTING (LINK)", H_LINK, 46), ("AREA", H_LOCATION, 24),
            ("PRICE", H_PRICE, 16), ("WHY IT'S HERE", H_NOTES, 60), ("STATUS", H_STATUS, 20)]
    _header(ws, cols)
    ws.sheet_properties.tabColor = H_LINK
    for i, p in enumerate(leads, 2):
        vals = [i - 1, p.get("title"), p.get("area"), p.get("price"), p.get("why"),
                p.get("status", "AWAITING AVAIL")]
        for j, val in enumerate(vals, 1):
            c = ws.cell(i, j, val)
            c.fill, c.font, c.alignment, c.border = fill(TINT[cols[j - 1][1]]), BODY_FONT, WRAP_TOP, GRID
        if p.get("url"):
            ws.cell(i, 2).hyperlink = p["url"]
            ws.cell(i, 2).font = LINK_FONT
        ws.row_dimensions[i].height = 75
    dv = DataValidation(type="list", formula1=f'"{STATUS_LIST}"', allow_blank=True)
    ws.add_data_validation(dv)
    dv.add(f"F2:F{len(leads) + 11}")
    _status_rules(ws, "F", 2, len(leads) + 11)


def _ref_frames(brief, per=3):
    out = []
    for name, pat in (brief.get("reference_frames") or {}).items():
        files = sorted(glob.glob(os.path.join(REPO, pat)))
        if not files:
            continue
        step = max(1, len(files) // per)
        out.append((name, files[::step][:per]))
    return out


def write_brief(ws, brief, vet, report, n_listings):
    ws.sheet_properties.tabColor = H_VIBE
    _print_setup(ws)
    ws.print_title_rows = None
    ws.column_dimensions["A"].width = 26
    for col in "BCD":
        ws.column_dimensions[col].width = 40
    r = 1

    def head(text, hx):
        nonlocal r
        r += 1 if r > 1 else 0
        c = ws.cell(r, 1, text)
        c.fill, c.font, c.alignment = fill(hx), Font(name="Arial", size=11, bold=True, color="FFFFFF"), HEAD_AL
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        ws.row_dimensions[r].height = 22.5
        r += 1

    def line(label, text, hx, height=None):
        nonlocal r
        a = ws.cell(r, 1, label)
        a.font, a.alignment, a.fill = Font(name="Arial", size=11, bold=True), WRAP_TOP, fill(TINT[hx])
        b = ws.cell(r, 2, text)
        b.font, b.alignment, b.fill = BODY_FONT, WRAP_TOP, fill(TINT[hx])
        ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=4)
        if height:
            ws.row_dimensions[r].height = height
        else:
            n = sum(max(1, len(s) // 120 + 1) for s in str(text).split("\n"))
            ws.row_dimensions[r].height = max(18, 15 * n + 4)
        r += 1

    t = ws.cell(r, 1, brief["sheet_title"])
    t.font = Font(name="Arial", size=16, bold=True)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
    ws.row_dimensions[r].height = 28
    r += 1
    ws.cell(r, 1, f"{brief['client']}  ·  scouted {datetime.now():%b %d, %Y %H:%M}").font = \
        Font(name="Arial", size=10, italic=True, color="666666")
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
    r += 1

    if vet.get("_summary"):
        head("THE SHORT VERSION", H_LOCATION)
        for k, s in enumerate(vet["_summary"], 1):
            line(str(k), s, H_LOCATION)

    head("WHAT THEY'RE GOING FOR", H_VIBE)
    for k, s in enumerate(brief["what_they_want"], 1):
        line(str(k), s, H_VIBE)

    head("REFERENCES (from the concept doc)", H_VIBE)
    for name, desc in brief.get("references", {}).items():
        line(name, desc, H_VIBE)
    frames = _ref_frames(brief)
    for name, files in frames:
        ws.cell(r, 1, name).font = Font(name="Arial", size=11, bold=True)
        ws.cell(r, 1).alignment = WRAP_TOP
        for k, fp in enumerate(files):
            with open(fp, "rb") as fh:
                place_image(ws, fh.read(), 2 + k, r, box=(276, 156))
        ws.row_dimensions[r].height = 124
        r += 1

    if vet.get("_why_not_current"):
        head("WHY THE CURRENT NEW PICKS MISS", H_EXPERIENCE)
        for k, s in enumerate(vet["_why_not_current"], 1):
            line(str(k), s, H_EXPERIENCE)

    head("SHOOT DAY", H_PRICE)
    sh = brief["shoot"]
    line("Date", f"{sh['weekday']} {sh['date']}", H_PRICE)
    line("Schedule", sh["schedule"], H_PRICE)
    line("Crew on site", f"~{sh['crew_estimate']} (Giggster prices quoted at the 6-15 person tier)", H_PRICE)
    hours_row = r
    line("Billed hours", sh["billed_hours"], H_PRICE)
    ws.cell(hours_row, 2).number_format = "0"
    ws.cell(hours_row, 2).alignment = Alignment(horizontal="left", vertical="center")
    ws.cell(hours_row, 2).font = Font(name="Arial", size=11, color="0000FF", bold=True)
    ws.cell(hours_row, 2).comment = Comment(
        f"Call {sh['call']} to wrap {sh['wrap']}, rounded up. Change this and the EST. SHOOT DAY "
        "column on ALL SCRAPED recalculates.", "location_scout")

    head("CONFIRM WITH EVERY HOST BEFORE BOOKING", H_CLIENT)
    for k, s in enumerate(brief.get("confirm_checklist", []), 1):
        line(str(k), s, H_CLIENT)

    head("HOW THIS SHEET WAS BUILT", H_STATUS)
    src = report.get("sources", {})
    for name, st in src.items():
        line(SOURCE_NAME.get(name, name), "; ".join(f"{k}: {v}" for k, v in st.items()), H_STATUS)
    refs = "/".join(brief.get("references", {})) or "look"
    area = brief.get("area", {})
    anchor = (area.get("anchor", {}).get("name") or "the anchor").split(" (")[-1].rstrip(")")
    day = brief.get("shoot", {}).get("weekday", "shoot-day")
    line("Scored", f"{n_listings} {area.get('name', 'in-area')} listings. LOOK = keyword match to the {refs} brief "
                   "across title, host features, photo captions and description (bar/apartment/boho/cyc/etc. "
                   f"count against). FIT = {day} availability, distance to {anchor}, capacity, natural light, "
                   "load-in, table, two-setup potential, ceiling height, track record. "
                   f"TOTAL = {brief.get('look_weight', 0.75):g} × LOOK + FIT. The top of the list was then checked "
                   "photo-by-photo against the reference frames.", H_STATUS)
    for k, s in enumerate(brief.get("limits", []), 1):
        line("Limit" if k == 1 else "", s, H_STATUS)
    return f"BRIEF!$B${hours_row}"


# ---- entry ----------------------------------------------------------------------------------
def build_workbook(brief, data, vet, fetcher, path, top=12, more=25, log=print):
    listings = data["listings"]
    by_url = {L["url"]: L for L in listings}
    vet = vet or {}

    def eligible(L):
        v = vet.get(L["url"], {})
        return (v.get("pick") != "drop" and not L.get("pitched")
                and (L.get("availability") or {}).get("status") != "BLOCKED")

    vetted = sorted([(v["pick"], u) for u, v in vet.items()
                     if not u.startswith("_") and isinstance(v.get("pick"), int) and u in by_url])
    picks = [by_url[u] for _, u in vetted]
    if not picks:
        picks = [L for L in listings if eligible(L)][:top]
    chosen = {L["url"] for L in picks}
    more_rows = [by_url[u] for u, v in vet.items() if not u.startswith("_") and v.get("pick") == "more"
                 and u in by_url and u not in chosen]
    chosen |= {L["url"] for L in more_rows}
    if not more_rows:                                   # unvetted run: fill from the ranking
        for L in listings:
            if len(more_rows) >= more:
                break
            if L["url"] not in chosen and eligible(L) and L.get("look", 0) >= 20:
                more_rows.append(L)
                chosen.add(L["url"])
    more_rows.sort(key=lambda L: vet.get(L["url"], {}).get("order", 999))

    wb = Workbook()
    ws_b = wb.active
    ws_b.title = "BRIEF"
    hours_ref = write_brief(ws_b, brief, vet, data.get("report", {}), len(listings))
    write_picks(wb.create_sheet("SCOUTED PICKS"), picks, brief, vet, fetcher, log)
    write_picks(wb.create_sheet("MORE OPTIONS"), more_rows, brief, vet, fetcher, log)
    if vet.get("_peerspace"):
        write_peerspace(wb.create_sheet("PEERSPACE LEADS"), vet["_peerspace"])
    write_all(wb.create_sheet("ALL SCRAPED"), listings, hours_ref, vet)
    wb.active = 1                                        # open on SCOUTED PICKS
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    wb.save(path)
    return path
