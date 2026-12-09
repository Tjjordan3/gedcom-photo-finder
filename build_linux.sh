#!/bin/bash
# Build STANDALONE Linux apps that do NOT need Python installed to run.
# Run once on a Linux machine that has Python 3.10+:
#   bash build_linux.sh
# Output in dist-linux/ : "Find Family Photos" (simple) and
# "GEDCOM Photo Finder" (helper), each a folder with an executable
# of the same name inside. Copy a whole folder to any similar Linux
# machine and run the executable — no Python needed there.
# (Uses its own .venv-build virtual environment, so it also works on
# systems where pip refuses system-wide installs, PEP 668.)
cd "$(dirname "$0")"
set -e
if [ ! -x .venv-build/bin/pyinstaller ]; then
  python3 -m venv .venv-build
  .venv-build/bin/pip install --upgrade pyinstaller pillow customtkinter
fi
.venv-build/bin/pyinstaller --noconfirm --windowed --collect-all customtkinter --name "Find Family Photos" \
  --distpath dist-linux --workpath build/linux-simple --specpath build \
  app_simple.py
.venv-build/bin/pyinstaller --noconfirm --windowed --collect-all customtkinter --name "GEDCOM Photo Finder" \
  --distpath dist-linux --workpath build/linux-helper --specpath build \
  gedcom_photo_finder.py
echo
echo "Done. The apps in dist-linux run without Python installed."
echo "To give an app its API keys, put a config.json in the same folder"
echo "as the executable."
