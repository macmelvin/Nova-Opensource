#!/usr/bin/env python3
"""Can this Mac host NOVA alongside what it already runs? READ-ONLY.

It asks macOS about the hardware and system, and checks whether a few ports answer. It
writes no files, changes no settings, starts and stops nothing, needs no administrator
rights, opens no one's data, and sends nothing anywhere. Process names and addresses are
not collected. One file, standard library only, so it can be copied and run on its own:

  python3 assess_host.py [--json]
"""
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys

GB = 1024 ** 3
PORTS = {8830: "NOVA", 11435: "NOVA's model server", 8843: "NOVA remote access",
         11434: "a default Ollama"}


def ask(*command):
    """Output of a command that only reports. Empty if it isn't there or fails."""
    try:
        return subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=20).stdout.decode(errors="replace").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def number(text):
    return int(text) if text.isdigit() else None


def listening(port):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def gather():
    swap = re.search(r"used = ([\d.]+)M", ask("/usr/sbin/sysctl", "-n", "vm.swapusage"))
    power = ask("/usr/bin/pmset", "-g")
    setting = lambda name: (re.search(r"^\s*%s\s+(\d+)" % name, power, re.M) or [None, None])[1]
    ollama = shutil.which("ollama") or next(
        (p for p in ("/opt/homebrew/bin/ollama", "/usr/local/bin/ollama",
                     "/Applications/Ollama.app/Contents/Resources/ollama") if os.path.exists(p)), None)
    return {
        "chip": ask("/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string") or platform.processor(),
        "architecture": platform.machine(),
        "macos": platform.mac_ver()[0],
        "cores": os.cpu_count(),
        "memory_bytes": number(ask("/usr/sbin/sysctl", "-n", "hw.memsize")),
        # 1 normal, 2 warning, 4 critical
        "memory_pressure": number(ask("/usr/sbin/sysctl", "-n", "kern.memorystatus_vm_pressure_level")),
        "memory_free_percent": number("".join(re.findall(
            r"free percentage: (\d+)%", ask("/usr/bin/memory_pressure", "-Q")))),
        "swap_used_bytes": int(float(swap.group(1)) * 1024 ** 2) if swap else None,
        "load_average": round(os.getloadavg()[0], 2),
        "disk_free_bytes": shutil.disk_usage(os.path.expanduser("~")).free,
        "filevault": "on" if "FileVault is On" in ask("/usr/bin/fdesetup", "status") else "off or unknown",
        "sleep_minutes": setting("sleep"),
        "restart_after_power_cut": setting("autorestart"),
        "python": platform.python_version(),
        "ollama_installed": bool(ollama),
        "ports_in_use": [p for p in PORTS if listening(p)],
    }


def verdict(found):
    """(blockers, cautions) in plain words."""
    blockers, cautions = [], []
    if found["architecture"] != "arm64":
        blockers.append("Not Apple Silicon: NOVA is only tested on Apple Silicon.")
    if int((found["macos"] or "0").split(".")[0]) < 14:
        blockers.append("macOS 14 or newer is needed.")
    memory = (found["memory_bytes"] or 0) / GB
    if memory < 15:
        blockers.append("%.0f GB memory: too little to run a model beside other services." % memory)
    elif memory < 23:
        cautions.append("%.0f GB memory: use Qwen 4B only. Measure the other services under their "
                        "heaviest load with the model loaded before relying on it." % memory)
    if found["memory_pressure"] in (2, 4):
        cautions.append("Memory is already under pressure before NOVA is added.")
    if (found["swap_used_bytes"] or 0) > 4 * GB:
        cautions.append("%.1f GB of swap in use." % (found["swap_used_bytes"] / GB))
    if found["disk_free_bytes"] < 10 * GB:
        blockers.append("Less than 10 GB free disk space.")
    elif found["disk_free_bytes"] < 30 * GB:
        cautions.append("Less than 30 GB free: watch disk space.")
    if found["filevault"] != "on":
        cautions.append("FileVault is not on (needed for remote access).")
    else:
        cautions.append("With FileVault on, after a power cut someone must log in at the Mac "
                        "before NOVA or any login service starts.")
    if found["sleep_minutes"] not in (None, "0"):
        cautions.append("The Mac sleeps after %s minutes; scheduled work waits while asleep."
                        % found["sleep_minutes"])
    if not found["ollama_installed"]:
        cautions.append("Ollama is not installed.")
    if tuple(map(int, found["python"].split(".")[:2])) < (3, 9):
        blockers.append("Python 3.9 or newer is needed.")
    for port in found["ports_in_use"]:
        if port in (8830, 11435, 8843):
            cautions.append("Port %d (%s) is already in use: pick another." % (port, PORTS[port]))
        else:
            cautions.append("An Ollama already answers on 11434. NOVA uses its own on 11435; "
                            "two loaded models need twice the memory.")
    return blockers, cautions


def main():
    if platform.system() != "Darwin":
        raise SystemExit("This check is for a Mac.")
    found = gather()
    blockers, cautions = verdict(found)
    if "--json" in sys.argv:
        print(json.dumps(dict(found, blockers=blockers, cautions=cautions), indent=1))
        return
    print("%s, %s cores, %.0f GB memory, macOS %s" % (
        found["chip"], found["cores"], (found["memory_bytes"] or 0) / GB, found["macos"]))
    print("Disk free %.0f GB; memory free %s%%; swap used %.1f GB; load %.1f" % (
        found["disk_free_bytes"] / GB, found["memory_free_percent"],
        (found["swap_used_bytes"] or 0) / GB, found["load_average"]))
    for title, items in (("BLOCKERS", blockers), ("CAUTIONS", cautions)):
        print("\n%s" % title)
        print("\n".join("- " + i for i in items) or "- none")
    print("\nResult: %s" % ("not suitable yet" if blockers else
                            "suitable to try, after reading the cautions" if cautions else "suitable"))
    print("This is a snapshot. It does not show how the other services behave when busy.")


if __name__ == "__main__":
    main()
