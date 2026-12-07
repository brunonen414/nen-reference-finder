#!/usr/bin/env bash
#
# Pull your favorited photos out of Apple Photos and build the gallery.
#
#   ./build.sh                          favorites taken Fri Dec 4 – Sat Dec 5, 2026
#   ./build.sh --from 2026-12-04 --to 2026-12-04
#   ./build.sh --album "EliseAI"        every favorite in that album, any date
#   ./build.sh --skip-export            rebuild from the files already in originals/
#   ./build.sh --no-zip                 skip the "Download All" zip
#   ./build.sh --no-open                don't open the site when done
#
# Works with macOS's built-in tools (osascript, sips, zip). Nothing to install.
#
set -euo pipefail

cd "$(dirname "$0")"
ROOT="$(pwd)"

FROM="2026-12-04"   # first day, inclusive (Friday)
TO="2026-12-05"     # last day, inclusive (Saturday, for anything after midnight)
ALBUM=""
SKIP_EXPORT=0
MAKE_ZIP=1
OPEN=1

WEB_SIZE=2400       # long edge of the lightbox image
THUMB_SIZE=1200     # long edge of the grid image
WEB_QUALITY=84
THUMB_QUALITY=78

die() { printf '\n  %s\n\n' "$*" >&2; exit 1; }
usage() { sed -n '3,12p' "$0" | sed 's/^# \{0,1\}//'; }
have() { command -v "$1" >/dev/null 2>&1; }
need_value() { [ $# -ge 2 ] && [ -n "$2" ] || die "$1 needs a value"; }

while [ $# -gt 0 ]; do
  case "$1" in
    --from) need_value "$@"; FROM="$2"; shift 2 ;;
    --to) need_value "$@"; TO="$2"; shift 2 ;;
    --album) need_value "$@"; ALBUM="$2"; shift 2 ;;
    --skip-export) SKIP_EXPORT=1; shift ;;
    --no-zip) MAKE_ZIP=0; shift ;;
    --no-open) OPEN=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage; die "Unknown option: $1" ;;
  esac
done

for d in "$FROM" "$TO"; do
  [[ "$d" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || die "Dates look like 2026-12-04 (got \"$d\")."
done

NAME="$(sed -n 's/.*downloadName: *"\([^"]*\)".*/\1/p' config.js | head -n 1)"
NAME="${NAME:-Photos}"

# ---------------------------------------------------------------- export
export_from_photos() {
  [ "$(uname)" = "Darwin" ] || die "Exporting from Apple Photos needs a Mac. Put photos in originals/ and run with --skip-export."

  local tmp="$ROOT/.export-tmp"
  rm -rf "$tmp"
  mkdir -p "$tmp"

  if [ -n "$ALBUM" ]; then
    echo "→ Exporting favorites from the album \"$ALBUM\" in Apple Photos…"
  else
    echo "→ Exporting favorites taken $FROM through $TO from Apple Photos…"
  fi
  echo "  (The first time, macOS asks to let Terminal control Photos. Click OK.)"
  echo "  (Photos in iCloud may take a while to download.)"

  local count
  # shellcheck disable=SC2086
  if ! count="$(osascript scripts/export-favorites.applescript "$tmp" "$ALBUM" ${FROM//-/ } ${TO//-/ } 2>"$tmp.err")"; then
    local err; err="$(cat "$tmp.err")"; rm -rf "$tmp" "$tmp.err"
    case "$err" in
      *-1743*|*"Not authorized"*|*"not allowed"*)
        die "macOS blocked Terminal from controlling Photos. Turn it on in System Settings → Privacy & Security → Automation → (your terminal app) → Photos, then run again." ;;
      *-1728*|*"Can’t get album"*|*"Can't get album"*)
        die "Couldn't find an album named \"$ALBUM\". It has to be a top-level album (not inside a folder)." ;;
      *)
        die "Apple Photos export failed: $err" ;;
    esac
  fi
  rm -f "$tmp.err"

  count="$(printf '%s' "$count" | tr -dc '0-9')"
  if [ -z "$count" ] || [ "$count" = "0" ]; then
    rm -rf "$tmp"
    die "No favorites found for that range. Check the dates (--from / --to), or favorite the photos in Photos first. Nothing was changed."
  fi

  # Replace the previous export, so un-favorited photos drop out.
  rm -rf "$ROOT/originals"
  mv "$tmp" "$ROOT/originals"
  echo "  Exported $count favorites."
}

if [ "$SKIP_EXPORT" = "1" ]; then
  [ -d originals ] || die "There's no originals/ folder yet. Run without --skip-export, or put photos in originals/."
else
  export_from_photos
fi

# ---------------------------------------------------------------- image tools
if have sips; then
  TOOL="sips"
elif have magick; then
  TOOL="magick"
elif have convert && have identify; then
  TOOL="convert"
else
  die "Need macOS's sips (or ImageMagick) to resize photos."
fi

dims() {  # prints "width height"
  if [ "$TOOL" = "sips" ]; then
    sips -g pixelWidth -g pixelHeight "$1" 2>/dev/null | awk '/pixelWidth/{w=$2} /pixelHeight/{h=$2} END{print w, h}'
  elif [ "$TOOL" = "magick" ]; then
    magick identify -format "%w %h" "$1[0]"
  else
    identify -format "%w %h" "$1[0]"
  fi
}

taken() {  # capture time as "YYYY:MM:DD HH:MM:SS", or nothing
  if [ "$TOOL" = "sips" ]; then
    sips -g creation "$1" 2>/dev/null | awk -F': ' '/creation:/{print $2; exit}'
  elif [ "$TOOL" = "magick" ]; then
    magick identify -format "%[EXIF:DateTimeOriginal]" "$1[0]" 2>/dev/null || true
  else
    identify -format "%[EXIF:DateTimeOriginal]" "$1[0]" 2>/dev/null || true
  fi
}

resize() {  # src dst long-edge quality original-long-edge
  if [ "$TOOL" = "sips" ]; then
    if [ "$5" -gt "$3" ]; then
      sips -s format jpeg -s formatOptions "$4" -Z "$3" "$1" --out "$2" >/dev/null 2>&1
    else
      sips -s format jpeg -s formatOptions "$4" "$1" --out "$2" >/dev/null 2>&1
    fi
  elif [ "$TOOL" = "magick" ]; then
    magick "$1[0]" -auto-orient -resize "${3}x${3}>" -quality "$4" "$2"
  else
    convert "$1[0]" -auto-orient -resize "${3}x${3}>" -quality "$4" "$2"
  fi
}

json() { printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g'; }

# ---------------------------------------------------------------- build
echo "→ Preparing photos for the web…"

LIST="$ROOT/.build-list"
: > "$LIST"
SKIPPED=0
while IFS= read -r f; do
  lc="$(printf '%s' "$f" | tr '[:upper:]' '[:lower:]')"
  case "$lc" in
    *.jpg|*.jpeg|*.heic|*.heif|*.png|*.tif|*.tiff) ;;
    *) SKIPPED=$((SKIPPED + 1)); continue ;;
  esac
  t="$(taken "$f")"
  printf '%s\t%s\n' "${t:-9999}" "$f" >> "$LIST"
done < <(find originals -maxdepth 1 -type f ! -name '.*' | LC_ALL=C sort)

TOTAL="$(wc -l < "$LIST" | tr -d ' ')"
[ "$TOTAL" -gt 0 ] || { rm -f "$LIST"; die "No photos in originals/."; }
[ "$SKIPPED" -gt 0 ] && echo "  Skipping $SKIPPED non-photo file(s) (videos etc.)."

rm -rf photos
mkdir -p photos/web photos/thumb

ZIPDIR="$ROOT/.zip-tmp"
rm -rf "$ZIPDIR"
[ "$MAKE_ZIP" = "1" ] && mkdir -p "$ZIPDIR"

OUT="$ROOT/photos.js.tmp"
{
  echo "// Written by build.sh on $(date '+%Y-%m-%d %H:%M'). Don't edit; run ./build.sh again."
  echo "window.GALLERY_DATA = {"
  if [ "$MAKE_ZIP" = "1" ]; then echo "  \"zip\": \"downloads/$(json "$NAME")-Photos.zip\","; fi
  echo "  \"photos\": ["
} > "$OUT"

n=0
FIRST_DAY=""
LAST_DAY=""
while IFS="$(printf '\t')" read -r when f; do
  n=$((n + 1))
  num="$(printf '%03d' "$n")"
  printf '\r  %d / %d' "$n" "$TOTAL"

  read -r ow oh <<< "$(dims "$f")"
  long=$(( ow > oh ? ow : oh ))
  resize "$f" "photos/web/$num.jpg" "$WEB_SIZE" "$WEB_QUALITY" "$long"
  resize "$f" "photos/thumb/$num.jpg" "$THUMB_SIZE" "$THUMB_QUALITY" "$long"
  read -r w h <<< "$(dims "photos/thumb/$num.jpg")"

  if [ "$MAKE_ZIP" = "1" ]; then
    ext="${f##*.}"
    ln "$f" "$ZIPDIR/$NAME-$num.$ext" 2>/dev/null || cp "$f" "$ZIPDIR/$NAME-$num.$ext"
  fi

  [ "$when" != "9999" ] && { [ -z "$FIRST_DAY" ] && FIRST_DAY="$when"; LAST_DAY="$when"; }

  sep=","; [ "$n" = "$TOTAL" ] && sep=""
  printf '    {"src": "photos/web/%s.jpg", "thumb": "photos/thumb/%s.jpg", "original": "%s", "w": %s, "h": %s, "taken": "%s"}%s\n' \
    "$num" "$num" "$(json "$f")" "$w" "$h" "$(json "$when")" "$sep" >> "$OUT"
done < <(LC_ALL=C sort "$LIST")
printf '\n'

{ echo "  ]"; echo "};"; } >> "$OUT"
mv "$OUT" photos.js
rm -f "$LIST"

if [ "$MAKE_ZIP" = "1" ]; then
  echo "→ Zipping full-size photos for \"Download All\"…"
  mkdir -p downloads
  rm -f "downloads/$NAME-Photos.zip"
  ( cd "$ZIPDIR" && zip -q -0 -r "$ROOT/downloads/$NAME-Photos.zip" . )
  rm -rf "$ZIPDIR"
else
  rm -rf downloads
fi

echo
echo "  Done: $TOTAL photos."
[ -n "$FIRST_DAY" ] && echo "  Taken between $FIRST_DAY and $LAST_DAY."
echo "  Site: $ROOT/index.html"
echo

if [ "$OPEN" = "1" ] && have open; then open index.html; fi
