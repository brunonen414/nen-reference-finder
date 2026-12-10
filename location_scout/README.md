# location_scout

Deep-scrapes location marketplaces for a shoot brief, scores every listing against the look the
client is after, checks the shoot date on live calendars, and writes a NEN house-style `.xlsx`
(same columns, colors and dropdowns as the existing location sheets).

```
cp location_scout/briefs/example.json location_scout/briefs/<project>.json   # then fill it in
python3 -m location_scout.scout crawl --brief location_scout/briefs/<project>.json
python3 -m location_scout.scout review --brief location_scout/briefs/<project>.json
python3 -m location_scout.scout sheet --brief location_scout/briefs/<project>.json --vetting location_scout/briefs/<project>.vetting.json
```

**This repo is public.** Client briefs, vetting files, `out/` and `results/` are gitignored
(only `briefs/example.json` is tracked). Keep client names, scripts and finished sheets in Drive,
not in commits.

The workflow is crawl, then review the photos by eye and write the vetting file, then build the sheet.
Keyword scores get you a shortlist. The picks still come from looking at the photos next to the
reference frames.

`crawl` writes `location_scout/out/<project>/`:

| file | what |
|---|---|
| `results.json` | every in-area listing with photos, captions, features, access, price, capacity, size, ceiling, availability for the shoot date, and scores |
| `ranked.csv` | the same, flat, best first |
| `contact_sheets/` | one JPEG per top listing (8 photos), for checking against the reference frames by eye |
| `crawl.log` | if you redirect it there |

`review` builds dense photo boards for checking candidates by eye: 4 listings × 5 photos per JPEG at
`review_boards/board_XX.jpg`, plus `index.json` mapping each board slot to its listing URL.

* `--top N` / `--min-look X` / `--min-sqft S`: which listings go on the boards (top N by total score,
  plus anything at or above look X; anything known to be under S sq ft is skipped).
* `--exclude round1/index.json ...`: skip listings already on earlier boards, so each round shows new
  spaces. Listings already pitched to the client are always skipped.
* `--palette-top N`: also scans the first photos of the whole remaining pool for a cool grey,
  concrete-like palette (`palette.py`: share of low-saturation mid-tone pixels minus warm-wood, vivid
  and blown-white pixels). The N best go on the boards, and the scores go to `palette_scores.json`.
  This catches spaces whose text undersells them. It can't tell a white photo studio from grey
  concrete, so it only raises recall; it does not rank.

Put what you decide in the vetting file. Listings you looked at and rejected go in
`_reviewed_off_look`, so ALL SCRAPED marks them as checked.

`sheet` writes `location_scout/out/<project>/<sheet_title>.xlsx` with tabs:

* **BRIEF**: what the client wants, the reference frames, shoot-day schedule, the billed-hours
  assumption (blue cell; the cost column on ALL SCRAPED keys off it), the host checklist, and how the
  sheet was made.
* **SCOUTED PICKS / MORE OPTIONS**: house format (`# | STYLES | FEATURES | AREA | LISTING PHOTO #1 |
  LISTING PHOTO #2 | PRICE | LINK TO PAGE | CLIENT SELECTIONS | STATUS | NEN RATING | VISUAL AND AUDIO |
  ACCESSIBILITY | OTHER NOTES`), with photos embedded and the same dropdowns.
* **PEERSPACE LEADS**: hand-entered leads (Peerspace isn't scraped, see below).
* **ALL SCRAPED**: every listing with scores, filterable.

## Sources

| source | how | availability |
|---|---|---|
| Giggster | the public search API the site itself calls (`api.giggster.com/locations/ft-search`, bbox sweep), then each listing's photo API and public listing page | the listing page's embedded calendar, checked against call-to-wrap on the shoot date (`OPEN` / `PARTIAL` / `BLOCKED`) |
| Tagvenue | the `sitemap-rooms` sitemap (search pages are disallowed in robots.txt), then each room page | not public, so `INQUIRE` |
| Peerspace | **not scraped**: behind a Cloudflare bot check. Don't work around it. Add leads by hand in the vetting file's `_peerspace` list | n/a |

Politeness: robots.txt is honored for HTML pages, there's a per-host minimum interval (default
0.5 s), retries back off, and everything is cached on disk under `location_scout/.cache/` (gitignored),
so re-runs and `sheet` builds don't hit the sites again.

## Briefs

A brief (`briefs/<project>.json`, start from `briefs/example.json`) is the whole job description:

* `shoot`: date, call/wrap, billed hours, crew size. The date is what gets checked on calendars.
* `area`: bounding box plus an anchor point used for "miles to Midtown".
* `look.positive` / `look.negative`: regex → weight. Matched against the title, host features,
  photo captions and the description (in that order of trust). Negatives in the description count half,
  since hosts list every possible use there.
* `needs_patterns`: things the shoot needs (natural light, load-in, a table, two setups, blackout).
* `already_pitched`: names from the existing sheet, so they're flagged rather than re-pitched.
* `reference_frames`: globs into `imgs/` that are shown on the BRIEF tab.
* `confirm_checklist`, `limits`: text for the BRIEF tab.

Scores: `look` is 0 to 100. `fit` is availability, distance, capacity, needs, ceiling, track
record and price. `total` = `look_weight` × look + fit.

## Vetting file

The scraper ranks; a person picks. `briefs/<project>.vetting.json` is keyed by listing URL:

```json
{
  "https://giggster.com/listing/...": {
    "pick": 1,
    "rating": "9/10",
    "photos": [4, 11],
    "styles": "...", "features": "...", "visual_audio": "...", "access": "...", "notes": "..."
  },
  "https://www.tagvenue.com/us/rooms/...": {"pick": "more"},
  "https://giggster.com/listing/...": {"pick": "drop"},
  "_summary": ["..."],
  "_why_not_current": ["..."],
  "_peerspace": [{"title": "...", "url": "...", "area": "...", "price": "...", "why": "...", "status": "AWAITING AVAIL"}]
}
```

* `pick` is an integer for SCOUTED PICKS order, `"more"` for MORE OPTIONS, `"drop"` to exclude.
* `photos` holds indexes into the listing's photos, for the two embedded thumbnails.
* Any text field you leave out is filled in from the scraped data.

## Adding a source

Write `sources/<name>.py` with `discover(fetcher, brief, log)` and either `enrich(fetcher, listing, brief)`
or `parse(url, html, brief)`, returning dicts built from `sources.blank()`. Then wire it into
`scout.crawl`.
