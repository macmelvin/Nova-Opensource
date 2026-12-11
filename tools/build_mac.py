#!/usr/bin/env python3
"""Build NOVA.app and its DMG on a Mac, using only tools that come with Apple's free
Command Line Tools. Nothing is downloaded or uploaded.

  python3 tools/build_mac.py                          without update support
  python3 tools/build_mac.py --update-key KEY.json    updates signed with that key are accepted
"""
import argparse
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nova import __version__, updates  # noqa: E402


def run(*command):
    subprocess.run([str(c) for c in command], check=True)


def build(output, update_key=None, dmg=True):
    output = Path(output)
    app = output / "NOVA.app"
    shutil.rmtree(str(app), ignore_errors=True)
    resources, programs = app / "Contents" / "Resources", app / "Contents" / "MacOS"
    resources.mkdir(parents=True)
    programs.mkdir()

    run("swiftc", "-O", "-target", "arm64-apple-macos14.0", "-o", programs / "NOVA",
        ROOT / "packaging" / "mac" / "NOVA.swift")
    # Only the program. Never data, logs, models or tests.
    shutil.copytree(str(ROOT / "nova"), str(resources / "app" / "nova"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    shutil.copy(str(ROOT / "docs" / "INSTALL.md"), str(resources / "INSTALL.md"))
    if update_key:
        if updates.load_key(update_key) is None:
            raise SystemExit("That is not a NOVA public update key.")
        shutil.copy(str(update_key), str(resources / "update_key.json"))
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({
        "CFBundleName": "NOVA", "CFBundleDisplayName": "NOVA",
        "CFBundleIdentifier": "local.nova.app", "CFBundleExecutable": "NOVA",
        "CFBundlePackageType": "APPL", "CFBundleShortVersionString": __version__,
        "CFBundleVersion": __version__, "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
        "NSCalendarsUsageDescription": "NOVA reads your calendar only if you connect it.",
        "NSCalendarsFullAccessUsageDescription": "NOVA reads your calendar only if you connect it.",
        "NSAppleEventsUsageDescription": "NOVA uses this to show notifications and folder choosers.",
    }))
    # An "ad-hoc" signature: free, detects damage, but does not identify a developer.
    run("codesign", "--force", "--sign", "-", app)
    run("codesign", "--verify", "--strict", app)
    if not dmg:
        return app, None

    image = output / ("NOVA-%s-arm64.dmg" % __version__)
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(str(app), str(Path(folder) / "NOVA.app"), symlinks=True)
        (Path(folder) / "Applications").symlink_to("/Applications")
        run("hdiutil", "create", "-quiet", "-volname", "NOVA", "-srcfolder", folder, "-ov",
            "-format", "UDZO", image)
    run("hdiutil", "verify", "-quiet", image)
    return app, image


def main():
    parser = argparse.ArgumentParser(description="Build NOVA.app and its DMG.")
    parser.add_argument("--update-key", help="public key file from tools/make_update.py new-key")
    parser.add_argument("--output", default=str(ROOT / "build"))
    options = parser.parse_args()
    Path(options.output).mkdir(parents=True, exist_ok=True)
    app, image = build(options.output, options.update_key)
    print("Built %s" % app)
    print("Built %s (%.1f MB)" % (image, image.stat().st_size / 1e6))
    if not options.update_key:
        print("No update key included: this build will refuse all updates.")


if __name__ == "__main__":
    main()
