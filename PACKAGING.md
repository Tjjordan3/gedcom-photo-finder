# Packaging for the Mac

Two versions, built by one command:

```
python3 build_apps.py
```

That creates, in `dist/`:

- **Find Family Photos.app** — the SIMPLE version: one text box, one
  "Find Photos" button, results open in the browser. No keys, no
  settings, no questions. This is the one the older person uses.
- **GEDCOM Photo Finder.app** — the HELPER version: the full window
  with the API-key fields, the living-people checkbox, and the whole
  tree report. This is for whoever sets it up and helps.

## Before you package (helper, once)

Put the API keys in `config.json` next to `gedcom_photo_finder.py`
(the helper app's window writes this file when you type the keys in and
run it once). `build_apps.py` copies that config into both bundles, so
the simple app searches live with no setup on the user's side.
Never share a bundle containing keys outside the family — the keys are
inside it in plain text.

## Moving them to the Mac

1. Run `python3 build_apps.py` (already done for the copies in `dist/`).
2. Zip each `.app` before copying it off this machine — zipping keeps
   the bundle and its executable permission intact. On a Mac, use
   right-click → Compress; from a terminal: `ditto -c -k --keepParent
   "Find Family Photos.app" "Find Family Photos.zip"`.
3. On the Mac, unzip and drag the app to the Desktop or Applications.
4. First open: macOS may say it is from an unidentified developer.
   Right-click the app → Open → Open. Only needed once.

## Requirement, and the fully self-contained option

The `build_apps.py` bundles above use the Mac's Python 3. If it is
missing, the app shows a plain dialog saying so instead of failing
silently.

For apps with Python built in (nothing to install at all, the right
choice for the older person's machine), build on the target system
itself — PyInstaller cannot cross-build:

- **Mac:** double-click `build_mac_pyinstaller.command` on a Mac.
  Produces both apps in `dist-standalone/`.
- **Windows:** run `build_exe_windows.bat` on a Windows PC.
  Produces both apps in `dist\`.
- **Linux:** run `bash build_linux.sh` on a Linux machine.
  Produces both apps in `dist-linux/`. (Verified 2026-12-09 on the
  development VM: both executables open their windows, and the helper
  executable's command-line mode parsed a sample tree correctly.
  Each app folder is about 50 MB with Python and Pillow bundled.)

The simple app is built from `app_simple.py`, a two-line entry point
that opens the simple window directly. With a frozen build, the
program reads `config.json` from next to the executable (inside the
Mac app's Contents/MacOS folder, or beside the .exe on Windows), so
the helper can still set the keys once and copy that file in.

## What is NOT in these bundles

No photos, no family data, and no sample tree. A `.ged` is chosen on
the machine, by the user, each time (the simple app also just takes a
typed name).
