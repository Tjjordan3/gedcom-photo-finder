# GEDCOM Photo Finder

Standalone (Python standard library only, no packages to install).
Built for an older family historian: big print, two buttons, plain
language. Runs on Mac and Windows.

## What you need

- **To run it from this source code: Python 3.10 or newer**
  (developed and tested on Python 3.12; free from
  https://www.python.org/downloads/). The core program only uses
  Python's built-in libraries. Two optional extras for the windows:
  Pillow (`pip install pillow`) lets the simple window display JPEG
  photos in-app, and CustomTkinter (`pip install customtkinter`)
  gives the modern rounded look. The standalone builds bundle both.
  Without them everything still works — the windows just use the
  classic look and can't preview every photo format.
- **To run a packaged app: nothing at all.** The standalone apps built
  with the PyInstaller scripts in this repo have Python built in
  (see PACKAGING.md). That's the version to hand to someone who
  shouldn't have to install anything.

## Start it on a Mac

Double-click `launch_mac.command`, then:

1. **Choose family tree file (.ged)**
2. **Find people without photos**

## Start it on Windows

1. Install Python 3.10 or newer from https://www.python.org/downloads/
   On the first install screen, tick **"Add python.exe to PATH"**.
2. Download this repo (green **Code** button → **Download ZIP**) and unzip it.
3. Double-click a launcher:
   - `launch_windows_simple.bat` — the simple version: type a name,
     press **Find Photos**. That's the whole thing.
   - `launch_windows_helper.bat` — the full helper window (API keys,
     whole-tree reports).
4. If a black window flashes and closes, Python is missing or the PATH
   box wasn't ticked — reinstall with the box ticked. The launchers
   pause with an explanation instead of vanishing when something fails.

   More Windows detail, including building a no-Python .exe:
   see WINDOWS.md.

**Licensing rule:** the app only pulls photos automatically from
openly licensed / public-domain sources — Wikimedia Commons, the
Internet Archive, Openverse, and the Library of Congress (plus
addresses on your own local network). Photos found anywhere else are
never downloaded; they appear as links to view at the source, and a
person should only save one of those if they have the right to use
it. (General image search results don't carry reliable license
metadata, so the pull is restricted to repositories whose content is
open by policy, and the Serper image search also asks Google for
Creative Commons filtered results.)

In the simple version, the photos come to you: with a search key set
up, the app **pulls candidate photos down itself** and shows them in
the window one at a time, with **That's them / Not them** buttons.
"That's them" saves that photo into the `chosen` folder; "Not them"
is remembered and never shown again. No browser saving step, no
checklist to fill in by hand. (The helper version also produces a
browser report with one-click search links — Find a Grave,
BillionGraves, FamilySearch, image search, obituaries, Internet
Archive — plus a `missing_photos.csv` checklist, and its `--pull`
option downloads candidates into `found/<person>/` folders.)

People who may still be living are skipped unless you tick the box
(only do that with their permission).

## Optional API keys

In the helper version, press **Settings (API keys)** in the main
window: a separate, simple settings window opens with one field per
service (each labelled with where to get the key and what it costs),
a dropdown for which search service to use first, and a Save button.
Saved to `config.json` next to the program. The simple version has
no settings window at all — it just reads that file.

- **Search:** `serper` (2,500 free queries on signup, no card — best
  for testing; it has Google Images), `tavily` (1,000 free credits a
  month, no card), or `brave` (no free plan since Feb 2026, card
  required — don't buy it just for this), plus that service's API key.
  With a key, the report includes actual candidate photos/results
  per person.
- **AI:** any OpenAI-compatible address + key + model name. The AI only
  scores candidates from their *text* (name, dates, places) and explains
  why. It does not do facial recognition and never attaches a photo —
  the person using the program always confirms.

## Attaching verified photos (command line)

Fill in `found_photo_file` in `missing_photos.csv` for photos a human
has checked and saved, then:

```
python3 gedcom_photo_finder.py your_tree.ged --attach missing_photos.csv --output-ged tree_with_photos.ged
```

This writes a **new** .ged; the original is never touched.

## Scaling

- **Cache:** results are stored in `search_cache.json` in the output
  folder. The same person is never searched twice (misses included), so
  re-running a tree costs zero new queries, and duplicate entries of
  the same person in a tree share one search.
- **Provider fallback:** `search_provider` accepts a list, e.g.
  `"serper,tavily,brave"`, with per-provider keys in `search_api_keys`.
  Providers are tried in order; when a free tier runs dry, the next one
  takes over automatically.
- **Cost shape:** roughly 2 search calls per missing person, so a
  backlog of about 30 people costs about 60 calls. Serper's 2,500
  free queries cover dozens of trees that size, and its $50 pack
  (50,000 queries) covers hundreds.

## Command line report

```
python3 gedcom_photo_finder.py --cli your_tree.ged --out output/
```
