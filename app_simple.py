#!/usr/bin/env python3
"""Entry point for the SIMPLE app (one box, one button).
Exists so PyInstaller can build a standalone 'Find Family Photos'
app/exe that opens the simple window directly, with no Python install
needed to run it. See PACKAGING.md."""
from gedcom_photo_finder import run_gui_simple

if __name__ == "__main__":
    run_gui_simple()
