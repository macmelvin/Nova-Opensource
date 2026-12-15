#!/usr/bin/env python3
"""Build NOVA.app and its DMG on a Mac, using only tools that come with Apple's free
Command Line Tools. Nothing is downloaded or uploaded.

  python3 tools/build_mac.py                          without update support
  python3 tools/build_mac.py --update-key KEY.json    updates signed with that key are accepted
  python3 tools/build_mac.py --update-key KEY.json --support-whatsapp 6591234567
                                                       adds a floating "contact us on WhatsApp" button
                                                       (use your own number; never commit it)
  python3 tools/build_mac.py --customer --update-key KEY.json     the customer edition
  python3 tools/build_mac.py --customer --no-updates              customer edition, no updates
"""
import argparse
import hashlib
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from nova import __version__, support, updates  # noqa: E402


def build_bridge(folder):
    """Compile NOVA's copy of the WhatsApp bridge (bridge/, MIT). Needs Go on the build Mac only."""
    go = shutil.which("go") or "/opt/homebrew/bin/go"
    if not os.path.exists(go):
        raise SystemExit("Building the Personal edition needs Go (brew install go).")
    folder.mkdir()
    subprocess.run([go, "build", "-trimpath", "-ldflags", "-s -w", "-o", str(folder / "nova-whatsapp-bridge"), "."],
                   cwd=str(ROOT / "bridge"), check=True,
                   env=dict(os.environ, CGO_ENABLED="1", GOOS="darwin", GOARCH="arm64", GOFLAGS="-mod=readonly",
                            # the same oldest macOS as the app itself
                            MACOSX_DEPLOYMENT_TARGET="14.0", CGO_CFLAGS="-O2 -mmacosx-version-min=14.0",
                            CGO_LDFLAGS="-mmacosx-version-min=14.0"))
    shutil.copy(str(ROOT / "bridge" / "LICENSE"), str(folder / "LICENSE"))
    run("codesign", "--force", "--sign", "-", folder / "nova-whatsapp-bridge")


def run(*command):
    subprocess.run([str(c) for c in command], check=True)


READ_ME = """INSTALLING NOVA %s

1. Double-click "Install NOVA.command". It closes the old NOVA, installs this one and opens it.
   Your data, settings and backups are kept.
   (Or quit NOVA, then drag NOVA onto Applications.)

2. If macOS says it "cannot verify" the installer or NOVA: this happens when the file came from
   another computer or the internet, because NOVA has no paid Apple certificate. If you trust where
   you got it, open System Settings > Privacy & Security, press Open Anyway, and try again.
   Never turn Gatekeeper off.

3. If something goes wrong, the installer says what and what to do, and saves it in
   Library/Logs/NOVA-install.log. NOVA's own log is Library/Application Support/NOVA/logs/app.log.
"""


def build(output, update_key=None, dmg=True, customer=False, support_whatsapp=None):
    output = Path(output)
    app = output / "NOVA.app"
    shutil.rmtree(str(app), ignore_errors=True)
    resources, programs = app / "Contents" / "Resources", app / "Contents" / "MacOS"
    resources.mkdir(parents=True)
    programs.mkdir()

    run("swiftc", "-O", "-target", "arm64-apple-macos14.0", "-o", programs / "NOVA",
        ROOT / "packaging" / "mac" / "NOVA.swift")
    if not customer:  # the WhatsApp connector: Personal edition only
        build_bridge(resources / "bridge")
    # Only the program. Never data, logs, models or tests.
    shutil.copytree(str(ROOT / "nova"), str(resources / "app" / "nova"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
    for name in ("INSTALL.md", "RECOVERY.md", "PRIVACY.md", "SUPPORT.md", "THIRD-PARTY-NOTICES.md"):
        shutil.copy(str(ROOT / "docs" / name), str(resources / name))
    if customer:
        (resources / "customer").write_text("customer\n", encoding="utf-8")
    if update_key:
        if updates.load_key(update_key) is None:
            raise SystemExit("That is not a NOVA public update key.")
        shutil.copy(str(update_key), str(resources / "update_key.json"))
    if support_whatsapp:
        if not support.valid(support_whatsapp):
            raise SystemExit("The WhatsApp number must be digits only, country code first, with no + or spaces "
                             "(for example 6591234567).")
        (resources / "support_contact.json").write_text(
            json.dumps({"whatsapp": support_whatsapp}) + "\n", encoding="utf-8")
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

    image = output / ("NOVA-%s%s-arm64.dmg" % ("customer-" if customer else "", __version__))
    with tempfile.TemporaryDirectory() as folder:
        shutil.copytree(str(app), str(Path(folder) / "NOVA.app"), symlinks=True)
        (Path(folder) / "Applications").symlink_to("/Applications")
        if not customer:  # one double-click for the Personal edition; customer installs stay drag-and-drop
            command = Path(folder) / "Install NOVA.command"
            shutil.copy(str(ROOT / "packaging" / "mac" / "install.command"), str(command))
            command.chmod(0o755)
            (Path(folder) / "READ ME FIRST.txt").write_text(READ_ME % __version__, encoding="utf-8")
        run("hdiutil", "create", "-quiet", "-volname", "NOVA %s" % __version__, "-srcfolder", folder, "-ov",
            "-format", "UDZO", image)
    run("hdiutil", "verify", "-quiet", image)
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    Path(str(image) + ".sha256").write_text("%s  %s\n" % (digest, image.name), encoding="utf-8")
    return app, image


def main():
    parser = argparse.ArgumentParser(description="Build NOVA.app and its DMG.")
    parser.add_argument("--update-key", help="public key file from tools/make_update.py new-key")
    parser.add_argument("--output", default=str(ROOT / "build"))
    parser.add_argument("--customer", action="store_true", help="build the customer edition")
    parser.add_argument("--no-updates", action="store_true", help="customer build without an update key")
    parser.add_argument("--support-whatsapp", help="your support WhatsApp number, digits only with country code "
                        "(e.g. 6591234567); adds a floating contact button. Never commit this number.")
    options = parser.parse_args()
    if options.customer and not (options.update_key or options.no_updates):
        raise SystemExit("A customer build needs --update-key, or --no-updates to say it will never update.")
    Path(options.output).mkdir(parents=True, exist_ok=True)
    app, image = build(options.output, options.update_key, customer=options.customer,
                       support_whatsapp=options.support_whatsapp)
    print("Built %s" % app)
    print("Built %s (%.1f MB)" % (image, image.stat().st_size / 1e6))
    if not options.update_key:
        print("No update key included: this build will refuse all updates.")


if __name__ == "__main__":
    main()
