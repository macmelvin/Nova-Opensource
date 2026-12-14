"""The DMG's installer script, run for real against a temporary folder."""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "packaging" / "mac" / "install.command"


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("codesign"), "Mac only")
class InstallCommandTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.image, self.apps = self.root / "image", self.root / "Applications"
        self.image.mkdir()
        self.apps.mkdir()
        shutil.copy(str(SCRIPT), str(self.image / "Install NOVA.command"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]

    def app(self, folder, version):
        contents = folder / "NOVA.app" / "Contents"
        (contents / "MacOS").mkdir(parents=True)
        shutil.copy("/bin/sleep", str(contents / "MacOS" / "NOVA"))
        (contents / "Info.plist").write_text(
            '<?xml version="1.0"?><plist version="1.0"><dict><key>CFBundleExecutable</key><string>NOVA</string>'
            "<key>CFBundleIdentifier</key><string>test.nova</string>"
            "<key>CFBundleShortVersionString</key><string>%s</string></dict></plist>" % version, encoding="utf-8")
        subprocess.run(["codesign", "--force", "--sign", "-", str(folder / "NOVA.app")], check=True,
                       capture_output=True)

    def install(self):
        env = dict(os.environ, HOME=str(self.root), NOVA_INSTALL_DEST=str(self.apps), NOVA_PORT=str(self.port),
                   NOVA_INSTALL_NO_OPEN="1")
        return subprocess.run(["/bin/bash", str(self.image / "Install NOVA.command")], env=env,
                              capture_output=True, text=True, timeout=120)

    def installed(self):
        return (self.apps / "NOVA.app" / "Contents" / "Info.plist").read_text(encoding="utf-8")

    def test_clean_install_then_upgrade_closes_the_running_copy(self):
        self.app(self.image, "1.0")
        self.assertEqual(self.install().returncode, 0)
        running = subprocess.Popen([str(self.apps / "NOVA.app" / "Contents" / "MacOS" / "NOVA"), "60"])
        self.addCleanup(running.kill)
        shutil.rmtree(str(self.image / "NOVA.app"))
        self.app(self.image, "2.0")
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIsNotNone(running.wait(5))
        self.assertIn("<string>2.0</string>", self.installed())
        self.assertEqual(sorted(os.listdir(str(self.apps))), ["NOVA.app"])

    def test_busy_port_or_damaged_image_leaves_the_old_copy(self):
        self.app(self.apps, "1.0")
        self.app(self.image, "2.0")
        with socket.socket() as s:
            s.bind(("127.0.0.1", self.port))
            s.listen()
            result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn("was NOT installed", result.stdout)
        self.assertIn("<string>1.0</string>", self.installed())
        with open(str(self.image / "NOVA.app" / "Contents" / "MacOS" / "NOVA"), "ab") as program:
            program.write(b"damage")
        result = self.install()
        self.assertEqual(result.returncode, 1)
        self.assertIn("damaged", result.stdout)
        self.assertIn("<string>1.0</string>", self.installed())
        self.assertIn("FAILED", (self.root / "Library" / "Logs" / "NOVA-install.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
