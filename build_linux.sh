#!/bin/bash
# Build STANDALONE Linux apps that do NOT need Python installed to run.
# Run once on a Linux machine that has Python 3.10+:
#   bash build_linux.sh
# Output in dist-linux/ : "Find Family Photos" (simple) and
# "GEDCOM Photo Finder" (helper), each a folder with an executable
# of the same name inside. Copy a whole folder to any similar Linux
# machine and run the executable — no Python needed there.
cd "$(dirname "$0")"
set -e
python3 -m pip install --upgrade pyinstaller pillow
python3 -m PyInstaller --noconfirm --windowed --name "Find Family Photos" \
  --distpath dist-linux --workpath build/linux-simple --specpath build \
  app_simple.py
python3 -m PyInstaller --noconfirm --windowed --name "GEDCOM Photo Finder" \
  --distpath dist-linux --workpath build/linux-helper --specpath build \
  gedcom_photo_finder.py
echo
echo "Done. The apps in dist-linux run without Python installed."
echo "To give an app its API keys, put a config.json in the same folder"
echo "as the executable."
