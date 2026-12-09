#!/usr/bin/env python3
"""Build the two Mac .app bundles into dist/.

A .app is just a folder with a set layout, so this runs anywhere.
The bundles use the Mac's own Python 3 (a dialog explains if it's missing).
For a bundle with Python built in, see PACKAGING.md (PyInstaller, on the Mac).

  Simple  -> "Find Family Photos.app"        (one box, one button)
  Helper  -> "GEDCOM Photo Finder.app"       (full window, API keys, reports)
"""
import json
import plistlib
import shutil
import stat
from pathlib import Path

HERE = Path(__file__).parent
DIST = HERE / "dist"

LAUNCHER = """#!/bin/bash
RES="$(cd "$(dirname "$0")/../Resources" && pwd)"
if ! command -v python3 >/dev/null 2>&1; then
  osascript -e 'display dialog "This app needs Python 3, which is free. Please ask whoever set this up for you to install it from python.org." buttons {"OK"} default button "OK" with title "Find Family Photos"'
  exit 1
fi
exec python3 "$RES/gedcom_photo_finder.py" __ARGS__
"""

APPS = [
    ("Find Family Photos", "org.timothyjordan.findfamilyphotos", "--simple"),
    ("GEDCOM Photo Finder", "org.timothyjordan.gedcomphotofinder", ""),
]


def build(name, bundle_id, args):
    app = DIST / f"{name}.app"
    if app.exists():
        shutil.rmtree(app)
    macos = app / "Contents" / "MacOS"
    res = app / "Contents" / "Resources"
    macos.mkdir(parents=True)
    res.mkdir(parents=True)

    launcher = macos / "launch"
    launcher.write_text(LAUNCHER.replace("__ARGS__", args), encoding="utf-8")
    launcher.chmod(launcher.stat().st_mode | stat.S_IEXEC | stat.S_IXGRP | stat.S_IXOTH)

    shutil.copy2(HERE / "gedcom_photo_finder.py", res / "gedcom_photo_finder.py")
    cfg = HERE / "config.json"
    (res / "config.json").write_text(
        cfg.read_text(encoding="utf-8") if cfg.exists() else "{}", encoding="utf-8")

    plist = {
        "CFBundleName": name,
        "CFBundleDisplayName": name,
        "CFBundleIdentifier": bundle_id,
        "CFBundleVersion": "1.0",
        "CFBundleShortVersionString": "1.0",
        "CFBundlePackageType": "APPL",
        "CFBundleExecutable": "launch",
        "LSMinimumSystemVersion": "11.0",
        "NSHighResolutionCapable": True,
    }
    with open(app / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump(plist, f)
    print(f"Built {app}")
    return app


if __name__ == "__main__":
    DIST.mkdir(exist_ok=True)
    for name, bundle_id, args in APPS:
        build(name, bundle_id, args)
    print("Done. See PACKAGING.md for how to move these to the Mac.")
