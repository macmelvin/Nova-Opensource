#!/usr/bin/env python3
"""The owner's release steps. Everything stays on this computer; nothing is uploaded.

  python3 tools/release.py key                 once: make your signing key (asks for a passphrase)
  python3 tools/release.py build               make the customer installer and signed update
  python3 tools/release.py check FILE.dmg      look inside an installer for anything private

Options for key and build: --keys FOLDER (default ~/nova-signing-key)
"""
import argparse
import hashlib
import re
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))
import build_mac  # noqa: E402
import make_update  # noqa: E402
from nova import __version__, updates  # noqa: E402

SECRETS = {
    "a private key": rb"-----BEGIN (?:RSA |EC |ENCRYPTED )?PRIVATE KEY-----\r?\n[A-Za-z0-9+/]",
    "an API key or token": rb"\b(?:sk-[A-Za-z0-9_-]{32,}|ghp_[A-Za-z0-9]{36}|github_pat_\w{40,}|AKIA[0-9A-Z]{16}|"
                           rb"tvly-[A-Za-z0-9]{24,}|xox[bp]-\d{8,}-[A-Za-z0-9-]{10,})",
    "a home folder path": rb"/Users/(?!Shared\b)[A-Za-z0-9._-]+/",
}
UNWANTED = (".pem", ".key", ".db", ".vault", ".novabak", ".log", ".env", ".sqlite")


def owner_details():
    """Your own name and email as Git knows them, so they can be looked for."""
    found = []
    for field in ("user.email", "user.name"):
        run = subprocess.run(["git", "-C", str(ROOT), "config", field], stdout=subprocess.PIPE)
        value = run.stdout.decode().strip()
        if len(value) >= 4:
            found.append(value.encode())
    return found


def scan(folder, personal=()):
    """Problems found in the files under `folder`."""
    problems = []
    for path in sorted(Path(folder).rglob("*")):
        if path.is_symlink() or not path.is_file():
            continue
        name = path.relative_to(folder).as_posix()
        if path.suffix.lower() in UNWANTED or "/data/" in "/" + name:
            problems.append("%s: a file that should not be shipped" % name)
        content = path.read_bytes()
        problems += ["%s: looks like %s" % (name, what) for what, pattern in SECRETS.items()
                     if re.search(pattern, content)]
        problems += ["%s: contains your name or email" % name for p in personal
                     if p.lower() in content.lower()]
    return problems


def check(image):
    with tempfile.TemporaryDirectory() as folder:
        mount = Path(folder) / "mount"
        mount.mkdir()
        subprocess.run(["hdiutil", "attach", "-quiet", "-nobrowse", "-readonly", "-mountpoint",
                        str(mount), str(image)], check=True)
        try:
            app = mount / "NOVA.app"
            count = sum(1 for p in app.rglob("*") if p.is_file())
            problems = scan(app, owner_details())
            signed = subprocess.run(["codesign", "--verify", "--strict", str(app)]).returncode == 0
        finally:
            subprocess.run(["hdiutil", "detach", "-quiet", str(mount)], check=True)
    if not signed:
        problems.append("the app's own signature does not verify")
    print("%d files checked in %s: %s" % (count, Path(image).name,
                                          "nothing private found" if not problems else "PROBLEMS"))
    for problem in problems:
        print("  " + problem)
    return not problems


def build(keys, output):
    private, public = keys / "nova-update-private.pem", keys / "nova-update-public.json"
    if not (private.is_file() and public.is_file()):
        raise SystemExit("No signing key in %s. Run: python3 tools/release.py key" % keys)
    if stat.S_IMODE(private.stat().st_mode) & 0o077:
        raise SystemExit("Other users can read your private key. Run: chmod 600 %s" % private)
    key = updates.load_key(public)
    output.mkdir(parents=True, exist_ok=True)
    _, image = build_mac.build(output, str(public), customer=True)
    package = output / ("NOVA-%s%s" % (__version__, updates.SUFFIX))
    updates.build(ROOT, package, __version__, make_update.signer(private))
    updates.read(package, key)  # raises unless the installer's key accepts it
    print("The update is signed and the installer's key accepts it.")
    if not check(image):
        raise SystemExit("Do not give this installer to anyone.")
    sums = "".join("%s  %s\n" % (hashlib.sha256(p.read_bytes()).hexdigest(), p.name)
                   for p in (image, package))
    (output / "SHA256SUMS").write_text(sums, encoding="utf-8")
    print("\nIn %s:\n%sInstaller for new customers, update file for existing ones." % (output, sums))


def main():
    parser = argparse.ArgumentParser(description="Owner release steps.")
    parser.add_argument("step", choices=["key", "build", "check"])
    parser.add_argument("file", nargs="?")
    parser.add_argument("--keys", default=str(Path.home() / "nova-signing-key"))
    parser.add_argument("--output", default=str(ROOT / "build" / ("release-" + __version__)))
    options = parser.parse_args()
    keys = Path(options.keys).expanduser().resolve()
    if options.step == "key":
        make_update.new_key(keys)
        print("\nMade your key in %s.\nCopy that folder to a USB stick kept somewhere safe, and save "
              "the passphrase in your password manager.\nNever send it, upload it or put it in Git." % keys)
    elif options.step == "build":
        build(keys, Path(options.output).resolve())
    elif not (options.file and check(options.file)):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
