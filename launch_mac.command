#!/bin/bash
# Double-click this file on a Mac to start GEDCOM Photo Finder.
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1; then
  osascript -e 'display dialog "This program needs Python 3. Please install it free from python.org, then try again." buttons {"OK"} default button "OK" with title "GEDCOM Photo Finder"'
  exit 1
fi
python3 gedcom_photo_finder.py
