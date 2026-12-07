# EliseAI: event gallery

A local photo gallery for the EliseAI shoot (Friday, December 4, 2026). It's a static site:
no server or accounts, and it opens straight from the folder.

## Build it (on your Mac)

```bash
cd elise-ai-gallery
./build.sh
```

That's it. The script:

1. Asks Apple Photos for every **favorited** photo taken Fri Dec 4 – Sat Dec 5, 2026
   (Saturday catches anything after midnight), and exports the edited versions to `originals/`.
2. Makes web-size copies in `photos/` (2400px for the viewer, 1200px for the grid), in shooting order.
3. Writes `photos.js`, zips the full-size files into `downloads/` for **Download All**, and opens the site.

The first run, macOS asks to let Terminal control Photos. Click **OK**. If you clicked
Don't Allow, turn it on in System Settings → Privacy & Security → Automation.

Favorited or un-favorited something? Run `./build.sh` again. It replaces the previous export.

### Options

| | |
|---|---|
| `--from 2026-12-04 --to 2026-12-04` | Change the date window (both days inclusive). |
| `--album "EliseAI"` | Use every favorite in a top-level album instead of a date window. |
| `--skip-export` | Rebuild from what's already in `originals/` (or from photos you dropped in there yourself). |
| `--no-zip` | Skip the Download All zip. |
| `--no-open` | Don't open the site at the end. |

## Edit the details

`config.js` holds the title, date, photographer credit, an optional note, the cover photo
(by number, as shown in the viewer) and the download file-name prefix. Save and refresh.

## View it

Double-click `index.html`. To view it on your phone on the same Wi-Fi, run
`python3 -m http.server 8000` in this folder and open `http://<your-mac's-ip>:8000`.

## What's in here

| | |
|---|---|
| `index.html`, `assets/` | The site: layout, styles, fonts (Cormorant Garamond + Jost, bundled). |
| `config.js` | Event details. |
| `build.sh`, `scripts/` | Export + build. |
| `originals/`, `photos/`, `downloads/`, `photos.js` | Generated. Kept out of git so client photos stay on your machine. |
