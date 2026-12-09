# Running it on Windows (for testing)

The program itself is the same one file, `gedcom_photo_finder.py` —
it runs on Windows exactly as on a Mac. Only the launchers differ.

## Quick test (2 minutes)

1. Install Python **3.10 or newer** (developed and tested on 3.12),
   free from https://www.python.org/downloads/
   On the first install screen, tick **"Add python.exe to PATH"**.
2. Download this repo (green **Code** button → **Download ZIP**), unzip it.
3. Double-click one of:
   - `launch_windows_simple.bat` — the simple version: one box, one button.
   - `launch_windows_helper.bat` — the full helper window (API keys etc.).
4. In the simple window, type a name (just a name is fine) and press
   **Find Photos**. A results page opens in your browser.
   In the helper window, you can also load the sample `.ged` flow:
   choose a family tree file and press the big button.

If a black window flashes and closes, Python is usually missing or the
PATH box wasn't ticked — reinstall with the box ticked. The .bat files
pause with that message instead of vanishing when something fails.

## Optional: a real .exe (no Python needed to run it)

On a Windows PC with Python installed, run `build_exe_windows.bat` once.
It uses PyInstaller to build windowed .exe versions into `dist\`.
Both exes open the helper window; for the simple window, make a
shortcut to an exe and add `--simple` at the end of the shortcut's
Target field. (PyInstaller builds must be made on Windows itself —
a Mac or Linux machine can't produce a Windows .exe.)

## Differences from the Mac version

None in behaviour. Same parser, same reports, same optional search and
AI APIs, same rule: it never asks the user for more information, it
searches with whatever it was given. `config.json` works the same way
on both: the helper fills it in once, the simple version just reads it.
