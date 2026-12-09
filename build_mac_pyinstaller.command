#!/bin/bash
# Build STANDALONE Mac apps that do NOT need Python installed to run.
# Run this once ON A MAC that has Python (double-click it).
# Output in dist-standalone/ : "Find Family Photos.app" (simple)
# and "GEDCOM Photo Finder.app" (helper), each with Python built in.
cd "$(dirname "$0")"
set -e
python3 -m pip install --upgrade pyinstaller pillow customtkinter
python3 -m PyInstaller --noconfirm --windowed --collect-all customtkinter --name "Find Family Photos" \
  --distpath dist-standalone --workpath build/mac-simple --specpath build \
  app_simple.py
python3 -m PyInstaller --noconfirm --windowed --collect-all customtkinter --name "GEDCOM Photo Finder" \
  --distpath dist-standalone --workpath build/mac-helper --specpath build \
  gedcom_photo_finder.py
echo
echo "Done. The apps in dist-standalone run on any Mac, no Python needed."
echo "To give an app its API keys, put a config.json inside the app:"
echo "right-click the app, Show Package Contents, Contents, MacOS."
read -p "Press Enter to close."
