"""Operating-system differences, tested in isolation.

These run on a Mac and pretend to be Windows. They check NOVA's own decisions (paths, what
is refused, what is passed to Windows). They do NOT show that anything works on Windows.
"""
import ctypes
import io
import json
import ntpath
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from nova import aes, auth as a
from nova import (backup, calendars, connect, connections, device, knowledge, mcphub, platforms,
                  remote, start, sysmon, voice, wincred)

HERE = Path(__file__).parent
FIXTURE = HERE / "fixtures" / "portable-v1.novabak"
FIXTURE_KEY = bytes(range(32))
HOME = r"C:\Users\me"
WINDOWS_ENV = {"SystemRoot": r"C:\Windows", "ProgramFiles": r"C:\Program Files",
               "APPDATA": HOME + r"\AppData\Roaming", "LOCALAPPDATA": HOME + r"\AppData\Local",
               "USERNAME": "me", "USERDOMAIN": "PC"}


def pretend(case, name):
    patch = mock.patch.object(platforms, "system", lambda: name)
    patch.start()
    case.addCleanup(patch.stop)


def temp(case):
    folder = tempfile.TemporaryDirectory()
    case.addCleanup(folder.cleanup)
    return Path(folder.name).resolve()


class Ran:
    """Stands in for subprocess.run and remembers what it was asked."""

    def __init__(self, code=0, out=b""):
        self.code, self.out, self.calls = code, out, []

    def __call__(self, command, **options):
        self.calls.append((command, options))
        return subprocess.CompletedProcess(command, self.code, self.out, b"")


class Windows(unittest.TestCase):
    def setUp(self):
        pretend(self, "windows")
        env = mock.patch.dict(os.environ, WINDOWS_ENV)
        env.start()
        self.addCleanup(env.stop)


class PathTest(Windows):
    def blocked(self, path):
        return platforms.blocked_folder(path, HOME, ntpath)

    def test_an_ordinary_folder_is_allowed(self):
        self.assertIsNone(self.blocked(HOME + r"\Documents\Recipes"))
        self.assertIsNone(self.blocked(r"D:\Work\Reports"))

    def test_broad_system_hidden_and_network_folders_are_refused(self):
        for path in (HOME, "C:\\", r"C:\Users", r"C:\Windows\System32", r"c:\windows",
                     r"C:\Program Files\Thing", HOME + r"\AppData\Roaming\Mail",
                     HOME + r"\.ssh", r"\\server\share\folder", r"D:" + "\\"):
            self.assertTrue(self.blocked(path), path)

    def test_containment_ignores_case_and_does_not_match_lookalikes(self):
        self.assertTrue(platforms.inside(r"c:\users\ME\Documents", HOME, ntpath))
        self.assertFalse(platforms.inside(r"C:\Users\mel", HOME, ntpath))
        self.assertTrue(platforms.overlaps(HOME, HOME + r"\a", ntpath))

    def test_mac_rules_are_unchanged(self):
        for path in ("/Users/me", "/Users/me/Library/Mail", "/Volumes/disk/x", "/Users/me/.ssh", "/etc/.x"):
            self.assertTrue(platforms.blocked_folder(path, "/Users/me", posixpath), path)
        self.assertIsNone(platforms.blocked_folder("/Users/me/Documents/x", "/Users/me", posixpath))

    def test_data_goes_in_the_users_own_appdata(self):
        self.assertEqual(platforms.home_for("/program"), Path(WINDOWS_ENV["LOCALAPPDATA"]) / "NOVA")
        pretend(self, "mac")
        self.assertEqual(platforms.home_for("/program"), Path("/program"))

    def test_file_names_from_a_mac_are_made_legal_and_cannot_name_a_drive(self):
        for name, expected in (("Q3: plan?.txt", "Q3_ plan_.txt"), ("CON.txt", "_CON.txt"),
                               ("C:", "C_"), ("trailing. ", "trailing"), ("普通.md", "普通.md")):
            self.assertEqual(platforms.safe_filename(name), expected)

    def test_onedrive_is_found_from_windows_settings(self):
        folder = temp(self)
        with mock.patch.dict(os.environ, {"OneDriveCommercial": str(folder)}):
            self.assertIn(str(folder), platforms.onedrive_roots())
            self.assertTrue(backup.in_onedrive(folder / "NOVA"))


class WindowsSystemTest(Windows):
    def test_data_folder_is_restricted_to_the_user(self):
        run, folder = Ran(), temp(self) / "data"
        platforms.private_folder(folder, run=run)
        command = run.calls[0][0]
        self.assertIn("/inheritance:r", command)
        self.assertIn("PC\\me:(OI)(CI)F", command)
        with self.assertRaises(OSError):
            platforms.private_folder(folder, run=Ran(code=5))

    def test_notification_text_is_never_part_of_the_script(self):
        run = Ran()
        nasty = "'; Remove-Item C:\\ -Recurse; '"
        self.assertTrue(platforms.notify("NOVA", nasty, "$(calc)", run=run))
        command, options = run.calls[0]
        self.assertNotIn(nasty, " ".join(command))
        self.assertNotIn("$(calc)", " ".join(command))
        self.assertIn(nasty, options["env"]["NOVA_BODY"])

    def test_folder_picker(self):
        self.assertEqual(platforms.choose_folder(run=Ran(out="D:\\资料".encode())), "D:\\资料")
        self.assertEqual(platforms.choose_folder(run=Ran(code=1)), "")

    def test_spoken_replies_pass_text_in_a_file(self):
        seen = {}

        def fake(script, values=None, **kw):
            seen["script"], seen["text"] = script, Path(values["NOVA_IN"]).read_text(encoding="utf-8")
            Path(values["NOVA_OUT"]).write_bytes(b"RIFFfake")
            return subprocess.CompletedProcess([], 0)

        with mock.patch.object(platforms, "run_powershell", fake):
            self.assertEqual(voice.Voice().speak("Hello $(calc)"), b"RIFFfake")
        self.assertNotIn("calc", seen["script"])
        self.assertIn("calc", seen["text"])

    def test_a_missing_chinese_voice_is_explained(self):
        with mock.patch.object(platforms, "run_powershell",
                               lambda *x, **k: subprocess.CompletedProcess([], 3)):
            with self.assertRaisesRegex(voice.VoiceError, "no Chinese voice"):
                voice.Voice().speak("你好，今天天气很好")

    def test_startup_instructions_store_no_secret(self):
        text = device.autostart_text(r"C:\NOVA", r"C:\data")
        self.assertIn("schtasks", text)
        self.assertIn(r"C:\NOVA\run.cmd", text)
        self.assertNotIn("launchctl", text)

    def test_health_reads_memory_or_says_unknown(self):
        monitor = sysmon.WindowsMonitor(memory=lambda: (16 * 2 ** 30, 6 * 2 ** 30))
        self.assertEqual(monitor.memory()["used_bytes"], 10 * 2 ** 30)
        self.assertEqual(monitor.device()["memory_bytes"], 16 * 2 ** 30)
        self.assertIsNone(monitor.cpu_percent())

        def broken():
            raise OSError

        self.assertIsNone(sysmon.WindowsMonitor(memory=broken).memory()["used_bytes"])

    def test_ollama_is_found_where_windows_installs_it(self):
        folder = temp(self)
        program = folder / "Programs" / "Ollama" / "ollama.exe"
        program.parent.mkdir(parents=True)
        program.write_bytes(b"")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(folder)}), \
                mock.patch.object(platforms.shutil, "which", lambda n: None):
            os.environ.pop("NOVA_OLLAMA_BIN", None)
            self.assertEqual(platforms.find_ollama(), str(program))


class RefusalTest(Windows):
    def test_apple_calendar_explains_itself(self):
        with self.assertRaisesRegex(calendars.CalendarError, "only available on a Mac"):
            calendars.AppleCalendar().check_access()

    def test_real_accounts_cannot_be_connected(self):
        with self.assertRaisesRegex(SystemExit, "only be connected on a Mac"):
            connect.require_protection()

    def test_pdf_is_refused_not_guessed(self):
        with self.assertRaisesRegex(ValueError, "Mac"):
            knowledge.pdf_pages("x.pdf")

    def test_remote_access_cannot_be_turned_on(self):
        data = temp(self)
        authority = a.Auth(data, iterations=1000)
        authority.set_passcode("correct horse battery")
        box = device.Device(data)
        self.addCleanup(box.close)
        box.set_mode("host")
        service = remote.Remote(data, authority, box, filevault=lambda: "On")  # even so
        checks = service.checks("192.168.1.20")
        self.assertFalse(checks[0][0])
        with self.assertRaises(remote.RemoteError):
            service.enable("correct horse battery", "192.168.1.20", 8843)

    def test_added_mcp_servers_do_not_run_unsandboxed(self):
        hub = mcphub.Hub(temp(self), sandbox="/no/such/sandbox")
        server = {"command": sys.executable, "args": [], "secrets": []}
        with mock.patch.object(mcphub.mcpclient, "Session") as session:
            with self.assertRaisesRegex(mcphub.MCPError, "can't run on this system"):
                hub._session("someone-elses", server, str(temp(self)))
            session.assert_not_called()
            hub._session(mcphub.DEMO, server, str(temp(self)))
            session.assert_called_once()

    def test_what_is_unavailable_is_listed(self):
        features = [f for f, _ in platforms.limits()]
        self.assertIn("Apple Calendar", features)
        self.assertIn("Added MCP servers", features)
        pretend(self, "mac")
        self.assertEqual(platforms.limits(), [])


class FakeCredentials:
    """Behaves like the four advapi32 calls, using the real structures."""

    def __init__(self):
        self.saved, self.keep = {}, []

    def CredWriteW(self, reference, flags):
        item = reference._obj
        self.saved[item.TargetName] = (ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize),
                                       item.Persist)
        return 1

    def CredReadW(self, target, kind, flags, reference):
        if target not in self.saved:
            return 0
        data = self.saved[target][0]
        blob = ctypes.create_string_buffer(data, len(data))
        item = wincred.CREDENTIAL(CredentialBlobSize=len(data),
                                  CredentialBlob=ctypes.cast(blob, ctypes.POINTER(ctypes.c_char)))
        self.keep += [blob, item]
        reference._obj.contents = item
        return 1

    def CredDeleteW(self, target, kind, flags):
        self.saved.pop(target, None)
        return 1

    def CredFree(self, pointer):
        pass


class SecretTest(Windows):
    def setUp(self):
        super().setUp()
        self.library = FakeCredentials()
        patch = mock.patch.object(wincred, "_library", lambda: self.library)
        patch.start()
        self.addCleanup(patch.stop)

    def test_secrets_go_to_credential_manager_and_stay_on_this_computer(self):
        connections.store_secret("nova", "me@example.com", 'pa"ss 密码')
        self.assertEqual(connections.read_secret("nova", "me@example.com"), 'pa"ss 密码')
        self.assertEqual(self.library.saved["nova:me@example.com"][1], wincred.LOCAL_MACHINE)
        connections.delete_secret("nova", "me@example.com")
        with self.assertRaisesRegex(connections.ConnectionsError, "Nothing saved"):
            connections.read_secret("nova", "me@example.com")

    def test_too_long_is_refused(self):
        with self.assertRaises(connections.ConnectionsError):
            connections.store_secret("nova", "x", "y" * 3000)

    def test_other_systems_save_nothing(self):
        pretend(self, "other")
        with self.assertRaisesRegex(connections.ConnectionsError, "none are saved"):
            connections.store_secret("nova", "x", "y")
        self.assertEqual(self.library.saved, {})


class PortableBackupTest(unittest.TestCase):
    """A committed backup file that every system must be able to open."""

    def read(self):
        out = io.BytesIO()
        backup.decrypt(FIXTURE, FIXTURE_KEY, out)
        return zipfile.ZipFile(out)

    def test_the_sample_backup_opens(self):
        archive = self.read()
        self.assertEqual(len(backup.check_archive(archive)["files"]), 6)
        self.assertEqual(archive.read("documents/personal/0/plain.txt"), b"first line\nsecond line\r\n\x1a end")

    def test_with_openssl_too(self):
        library = "/opt/homebrew/lib/libcrypto.dylib" if sys.platform == "darwin" else aes.find_libcrypto()
        if not library or not os.path.exists(library):
            self.skipTest("no OpenSSL library here")
        with mock.patch.object(aes, "cbc", lambda *x: aes.openssl_crypto(*x, path=library)):
            self.assertTrue(backup.check_archive(self.read()))

    def test_restoring_it_the_windows_way(self):
        pretend(self, "windows")
        data = temp(self)
        authority = a.Auth(data, iterations=1000)
        authority.set_passcode("correct horse battery")
        box = device.Device(data)
        self.addCleanup(box.close)
        backups = backup.Backups(data, authority, box)
        master = authority.key(authority.login("correct horse battery"))
        summary = backups.stage(master, str(FIXTURE), backup.key_text(FIXTURE_KEY))
        self.assertEqual(summary["counts"]["documents"], 3)
        names = sorted(p.name for p in (data / "restore" / "staging" / "documents" / "personal" / "0").iterdir())
        self.assertEqual(names, ["Q3_ plan_.txt", "_CON.txt", "plain.txt"])


class SourceTest(unittest.TestCase):
    def sources(self):
        return {p.name: p.read_text(encoding="utf-8") for p in (HERE.parent / "nova").glob("*.py")}

    def test_text_files_are_always_read_as_utf8(self):
        for name, text in self.sources().items():
            self.assertNotIn(".read_text()", text, name)

    def test_encrypted_files_are_opened_in_binary(self):
        for line in re.findall(r"fd = os\.open\(.*", self.sources()["backup.py"]):
            self.assertIn("BINARY", line)

    def test_only_the_platform_files_run_system_programs_by_path(self):
        allowed = {"platforms.py", "sysmon.py", "connections.py", "calendars.py", "knowledge.py",
                   "mcphub.py", "remote.py"}
        for name, text in self.sources().items():
            if name not in allowed:
                self.assertNotIn('"/usr/bin/', text, name)


class StartTest(unittest.TestCase):
    def test_a_running_ollama_is_left_alone(self):
        with mock.patch.object(start, "running", lambda: True), \
                mock.patch.object(start.subprocess, "Popen") as launched:
            self.assertIsNone(start.start_ollama())
            launched.assert_not_called()

    def test_missing_ollama_is_explained(self):
        with mock.patch.object(start, "running", lambda: False), \
                mock.patch.object(platforms, "find_ollama", lambda: None):
            with self.assertRaisesRegex(SystemExit, "not installed"):
                start.start_ollama()


if __name__ == "__main__":
    unittest.main()
