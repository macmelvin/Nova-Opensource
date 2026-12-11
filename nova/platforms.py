"""Everything that differs between operating systems, in one place.

macOS is the tested system. The Windows branches are written but have not been run on a
Windows computer; where NOVA can't do something safely there, it says so and does nothing.

  python3 -m nova.platforms      what works on this computer
"""
import ntpath
import os
import posixpath
import re
import shutil
import subprocess
import sys
from pathlib import Path

APP = "NOVA"


def system():
    """"mac", "windows" or "other"."""
    if sys.platform == "darwin":
        return "mac"
    return "windows" if sys.platform == "win32" else "other"


def is_mac():
    return system() == "mac"


def is_windows():
    return system() == "windows"


def start_command():
    return "run.cmd" if is_windows() else "./run.sh"


# --- paths ---------------------------------------------------------------------
def home_for(root):
    """Where data, logs and models go. On Windows, the user's own AppData folder, which
    other accounts can't read; elsewhere, beside the program (as before)."""
    local = os.environ.get("LOCALAPPDATA")
    if is_windows() and local:
        return Path(local) / APP
    return Path(root)


def _flavour():
    return ntpath if is_windows() else posixpath


def inside(child, parent, flavour=None):
    """Is `child` the folder `parent`, or within it? Both already resolved."""
    flavour = flavour or _flavour()
    child, parent = flavour.normcase(str(child)), flavour.normcase(str(parent))
    return child == parent or child.startswith(parent.rstrip(flavour.sep) + flavour.sep)


def overlaps(one, other, flavour=None):
    return inside(one, other, flavour) or inside(other, one, flavour)


def blocked_folder(real, home, flavour=None):
    """Why NOVA may not read this folder, or None."""
    flavour = flavour or _flavour()
    if inside(home, real, flavour):
        return "That is too broad. Choose a specific folder, not your whole home folder or disk."
    parts = [p for p in real.split(flavour.sep) if p]
    if any(p.startswith(".") for p in parts):
        return "Hidden folders are not allowed."
    system_folders = "System and application folders are not allowed."
    if flavour is ntpath:
        if real.startswith("\\\\"):
            return "Network folders are not allowed."
        if len(parts) < 2:
            return "That is too broad. Choose a specific folder, not your whole home folder or disk."
        names = ("SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramData", "APPDATA", "LOCALAPPDATA")
        forbidden = [os.environ[n] for n in names if os.environ.get(n)]
        forbidden += [flavour.join(home, "AppData")]
        # Fixed names too, in case the variables are missing.
        drive = flavour.splitdrive(real)[0] or "C:"
        forbidden += [drive + "\\Windows", drive + "\\Program Files", drive + "\\Program Files (x86)",
                      drive + "\\ProgramData"]
        return system_folders if any(inside(real, p, flavour) for p in forbidden) else None
    if any(inside(real, p, flavour) for p in (flavour.join(home, "Library"), "/System", "/Library",
                                              "/Applications", "/private/etc", "/usr", "/bin", "/sbin")):
        return system_folders
    if inside(real, "/Volumes", flavour):
        return "Network and external drives are not allowed."
    return None


RESERVED = re.compile(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?")


def safe_filename(name):
    """A file name from another computer, made legal here. Only Windows needs changes."""
    if not is_windows():
        return name
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(". ") or "_"
    return "_" + name if RESERVED.fullmatch(name) else name


def onedrive_roots():
    """OneDrive folders the system tells us about."""
    names = ("OneDrive", "OneDriveCommercial", "OneDriveConsumer")
    return sorted({os.environ[n] for n in names if os.environ.get(n)})


def private_folder(path, run=subprocess.run):
    """Make a folder readable by this user only. macOS permissions are set elsewhere
    (store.lock_down); Windows ignores those, so set its access list."""
    if not is_windows():
        return
    user = os.environ.get("USERNAME")
    if not user:
        raise OSError("could not tell which Windows user this is")
    domain = os.environ.get("USERDOMAIN")
    Path(path).mkdir(parents=True, exist_ok=True)
    done = run([_system32("icacls.exe"), str(path), "/inheritance:r", "/grant:r",
                "%s:(OI)(CI)F" % ("%s\\%s" % (domain, user) if domain else user),
                "*S-1-5-18:(OI)(CI)F"],  # and Windows itself
               capture_output=True, timeout=60)
    if done.returncode != 0:
        raise OSError("Windows did not restrict access to the folder")


# --- programs ------------------------------------------------------------------
def find_ollama():
    """The Ollama program, or None."""
    chosen = os.environ.get("NOVA_OLLAMA_BIN") or shutil.which("ollama")
    if chosen:
        return chosen
    if is_windows():
        places = [os.path.join(os.environ.get(n, ""), *rest) for n, rest in
                  (("LOCALAPPDATA", ("Programs", "Ollama", "ollama.exe")),
                   ("ProgramFiles", ("Ollama", "ollama.exe"))) if os.environ.get(n)]
    else:
        places = ["/Applications/Ollama.app/Contents/Resources/ollama", "/opt/homebrew/bin/ollama",
                  "/usr/local/bin/ollama"]
    return next((p for p in places if os.path.isfile(p)), None)


def child_environment(scratch):
    """A small environment for programs NOVA starts: they don't inherit NOVA's."""
    env = {"HOME": str(Path.home()), "TMPDIR": scratch, "LANG": "en_US.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1"}
    if is_windows():
        root = os.environ.get("SystemRoot", r"C:\Windows")
        env.update(SystemRoot=root, PATH=r"%s\System32;%s" % (root, root), TEMP=scratch, TMP=scratch,
                   USERPROFILE=str(Path.home()), PYTHONUTF8="1")
    else:
        env["PATH"] = "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"
    return env


def _system32(*parts):
    return ntpath.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", *parts)


def powershell():
    return _system32("WindowsPowerShell", "v1.0", "powershell.exe")


def run_powershell(script, values=None, timeout=60, run=subprocess.run):
    """Run one of NOVA's own fixed scripts. Text from elsewhere is only ever passed in
    environment variables, never written into the script."""
    env = dict(os.environ, **{k: str(v).replace("\0", "") for k, v in (values or {}).items()})
    return run([powershell(), "-NoProfile", "-NonInteractive", "-STA", "-Command", script],
               env=env, capture_output=True, timeout=timeout)


def open_in_background(app):
    """The command a Mac login item uses to start the app without opening a window."""
    return ["/usr/bin/open", "-g", app, "--args", "--background"]


# --- notifications and dialogs ----------------------------------------------------
MAC_NOTIFY = ('display notification (item 1 of argv) with title (item 2 of argv) '
              'subtitle (item 3 of argv) sound name "Glass"')
WINDOWS_NOTIFY = """
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$n = New-Object System.Windows.Forms.NotifyIcon
$n.Icon = [System.Drawing.SystemIcons]::Information
$n.Visible = $true
$n.ShowBalloonTip(10000, $env:NOVA_TITLE, $env:NOVA_BODY, [System.Windows.Forms.ToolTipIcon]::None)
Start-Sleep -Seconds 6
$n.Dispose()
"""
WINDOWS_PICKER = """
Add-Type -AssemblyName System.Windows.Forms
$d = New-Object System.Windows.Forms.FolderBrowserDialog
$d.Description = 'Choose a folder for NOVA'
if ($d.ShowDialog() -eq 'OK') {
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  [Console]::Write($d.SelectedPath)
}
"""


def notify(heading, message, subtitle, run=subprocess.run):
    """Show a system notification. Returns whether it was shown."""
    if os.environ.get("NOVA_NO_ALERTS") == "1":  # test copies and scripted runs stay silent
        return False
    try:
        if is_mac():
            run(["/usr/bin/osascript", "-e", "on run argv", "-e", MAC_NOTIFY, "-e", "end run",
                 message, heading, subtitle], check=True, capture_output=True, timeout=10)
            return True
        if is_windows():
            body = "\n".join(p for p in (subtitle, message) if p) or " "
            done = run_powershell(WINDOWS_NOTIFY, {"NOVA_TITLE": heading[:60] or APP,
                                                   "NOVA_BODY": body[:250]}, timeout=20, run=run)
            return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def choose_folder(run=subprocess.run):
    """The system's folder picker. "" if cancelled; OSError if there isn't one."""
    try:
        if is_mac():
            done = run(["/usr/bin/osascript", "-e",
                        'POSIX path of (choose folder with prompt "Choose a folder for NOVA")'],
                       capture_output=True, timeout=120)
        elif is_windows():
            done = run_powershell(WINDOWS_PICKER, timeout=120, run=run)
        else:
            raise OSError("no folder picker here")
    except subprocess.SubprocessError:
        raise OSError("the folder picker did not answer")
    return done.stdout.decode("utf-8", "replace").strip() if done.returncode == 0 else ""


# --- what works here ----------------------------------------------------------------
def limits():
    """[(feature, why it is unavailable)] on this computer. Empty on a Mac."""
    if is_mac():
        return []
    found = [
        ("Apple Calendar", "Only on a Mac. Outlook and Google calendars are not supported yet."),
        ("Real email and calendar accounts", "NOVA can't yet confirm disk encryption here, so it "
                                             "won't store real messages."),
        ("Remote access from other devices", "Needs checks that only exist for macOS so far."),
        ("Reading PDF files", "Uses macOS. Word, Excel, PowerPoint and text files work."),
        ("Added MCP servers", "This system has no sandbox NOVA can use, so only the built-in "
                              "demo server runs."),
    ]
    if not is_windows():
        found.append(("Saved passwords and keys", "No supported secure store on this system."))
        found.append(("Spoken replies and notifications", "Not available on this system."))
    return found


def main():
    print("NOVA on %s (%s)" % (system(), sys.platform))
    if system() == "windows":
        print("Windows support has not been tested on a real Windows computer.")
    for feature, why in limits():
        print("  not available: %s. %s" % (feature, why))
    if not limits():
        print("  All features are available.")
    print("Ollama: %s" % (find_ollama() or "not found"))


if __name__ == "__main__":
    main()
