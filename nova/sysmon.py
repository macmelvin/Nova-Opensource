"""What the computer is doing. One class per operating system, behind one interface.

Read-only: it asks the system questions and changes nothing. A reading that can't be
taken is None, never a guess. To support another system, subclass Monitor and add it to
`current()`.
"""
import os
import platform
import re
import shutil
import subprocess
import sys


class Monitor:
    """What every system can answer with the standard library alone."""
    name = "generic"

    def device(self):
        return {"system": platform.system(), "release": platform.release(),
                "machine": platform.machine(), "model": None,
                "cores": os.cpu_count(), "memory_bytes": None,
                "python": platform.python_version()}

    def cpu_percent(self):
        """Share of all processors in use, 0–100."""
        return None

    def load_average(self):
        try:
            return round(os.getloadavg()[0], 2)
        except (AttributeError, OSError):
            return None

    def memory(self):
        """{"used_bytes", "pressure": "normal" | "warning" | "critical" | None}"""
        return {"used_bytes": None, "pressure": None}

    def swap(self):
        return {"used_bytes": None, "total_bytes": None}

    def disk(self, path):
        try:
            usage = shutil.disk_usage(str(path))
        except OSError:
            return {"total_bytes": None, "free_bytes": None}
        return {"total_bytes": usage.total, "free_bytes": usage.free}

    def processes(self):
        """{"nova_bytes", "model_bytes"}: memory held by this program and by the model server."""
        return {"nova_bytes": None, "model_bytes": None}


def _run(*command):
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout if done.returncode == 0 else ""


class MacMonitor(Monitor):
    name = "macos"
    PRESSURE = {"1": "normal", "2": "warning", "4": "critical"}

    def __init__(self, run=_run):
        self.run = run
        self._device = None

    def _sysctl(self, name):
        return self.run("/usr/sbin/sysctl", "-n", name).strip()

    def device(self):
        if self._device is None:  # these never change while NOVA runs
            found = super().device()
            size = self._sysctl("hw.memsize")
            found.update(system="macOS", release=platform.mac_ver()[0] or found["release"],
                         model=self._sysctl("hw.model") or None,
                         memory_bytes=int(size) if size.isdigit() else None)
            self._device = found
        return self._device

    def cpu_percent(self):
        shares = re.findall(r"[\d.]+", self.run("/bin/ps", "-A", "-o", "%cpu="))
        if not shares:
            return None
        return min(100, round(sum(map(float, shares)) / (os.cpu_count() or 1)))

    def memory(self):
        report = self.run("/usr/bin/vm_stat")
        size = re.search(r"page size of (\d+) bytes", report)
        pages = dict(re.findall(r"^(.+?):\s+(\d+)\.", report, re.M))
        wanted = ("Pages active", "Pages wired down", "Pages occupied by compressor")
        used = (sum(int(pages[w]) for w in wanted) * int(size.group(1))
                if size and all(w in pages for w in wanted) else None)
        return {"used_bytes": used,
                "pressure": self.PRESSURE.get(self._sysctl("kern.memorystatus_vm_pressure_level"))}

    def swap(self):
        found = dict(re.findall(r"(total|used) = ([\d.]+)M", self._sysctl("vm.swapusage")))
        return {k + "_bytes": int(float(found[k]) * 1024 * 1024) if k in found else None
                for k in ("used", "total")}

    def processes(self):
        nova, model = None, 0
        for line in self.run("/bin/ps", "-A", "-o", "pid=,rss=,comm=").splitlines():
            parts = line.split(None, 2)
            if len(parts) < 3 or not parts[1].isdigit():
                continue
            pid, kilobytes, command = parts
            if pid == str(os.getpid()):
                nova = int(kilobytes) * 1024
            # Ollama and the runner it starts for each loaded model.
            elif re.search(r"(?:^|/)(?:ollama|ollama_llama_server|llama-server)[^/]*$", command, re.I):
                model += int(kilobytes) * 1024
        return {"nova_bytes": nova, "model_bytes": model or None}


def _windows_memory():
    """(total, available) bytes from Windows itself."""
    import ctypes

    class Status(ctypes.Structure):
        _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
            (n, ctypes.c_uint64) for n in ("total", "available", "total_page", "free_page",
                                           "total_virtual", "free_virtual", "extended")]

    status = Status(length=ctypes.sizeof(Status))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("no memory reading")
    return status.total, status.available


class WindowsMonitor(Monitor):
    """Memory and disk. Processor load, swap and process sizes show as unknown."""
    name = "windows"

    def __init__(self, memory=_windows_memory):
        self.read_memory = memory

    def _reading(self):
        try:
            return self.read_memory()
        except (OSError, AttributeError):
            return None, None

    def device(self):
        return dict(super().device(), system="Windows", memory_bytes=self._reading()[0])

    def memory(self):
        total, available = self._reading()
        return {"used_bytes": total - available if total else None, "pressure": None}


def filevault_status():
    """"On", "Off" or "Unknown". Only macOS can be checked, so elsewhere it is Unknown."""
    if sys.platform != "darwin":
        return "Unknown"
    text = _run("/usr/bin/fdesetup", "status").lower()
    return "On" if "is on" in text else "Off" if "is off" in text else "Unknown"


def current():
    if sys.platform == "darwin":
        return MacMonitor()
    return WindowsMonitor() if sys.platform == "win32" else Monitor()
