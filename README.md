# GEDCOM Photo Finder

Standalone (Python standard library only, nothing to install besides
Python 3). Built for a Mac, for an older family historian: big print,
two buttons, plain language.

## Start it on a Mac

Double-click `launch_mac.command`, then:

1. **Choose family tree file (.ged)**
2. **Find people without photos**

A report opens in the browser: everyone missing a photo, with one-click
search links (Find a Grave, BillionGraves, FamilySearch, image search,
obituaries, Internet Archive), plus a `missing_photos.csv` checklist in
a `photo-finder-output` folder next to the tree file.

People who may still be living are skipped unless you tick the box
(only do that with their permission).

## Optional API keys

Entered in the window, saved in `config.json` next to the program:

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
- **Cost shape:** roughly 2 search calls per missing person. A
  31-person backlog is about 62 calls; Serper's 2,500 free queries
  cover about 40 trees that size, and its $50 pack (50,000 queries)
  covers hundreds.

## Command line report

```
python3 gedcom_photo_finder.py --cli your_tree.ged --out output/
```
