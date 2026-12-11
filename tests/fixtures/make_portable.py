"""Writes portable-v1.novabak: made-up content with a published key, used to check that
every system can open a backup made on another. Run once; the file is committed."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from nova import backup  # noqa: E402

KEY = bytes(range(32))  # not a secret: test data only
FILES = {
    "chats/%s.json" % ("a" * 32): '{"id": "%s", "title": "Sample 样本", "messages": []}' % ("a" * 32),
    "tasks/tasks.json": '[]',
    "notes/business/note-1.json": '{"made": "up"}',
    "documents/personal/0/plain.txt": "first line\nsecond line\r\n\x1a end",
    "documents/personal/0/Q3: plan?.txt": "a Mac file name",
    "documents/personal/0/CON.txt": "a name Windows reserves",
}

if __name__ == "__main__":
    out = Path(__file__).parent / "portable-v1.novabak"
    header = {"format": 1, "created": "2026-01-01T00:00:00+08:00", "salt": "00" * 16,
              "key_id": backup.key_id(KEY)}
    digests = {}
    with open(str(out), "wb") as handle:
        stream = backup.Encryptor(handle, KEY, header)
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, text in FILES.items():
                archive.writestr(name, text.encode())
                digests[name] = hashlib.sha256(text.encode()).hexdigest()
            archive.writestr("manifest.json", json.dumps({
                "data_version": 1, "created": header["created"], "files": digests,
                "documents": True, "messages": False, "folders": {}}))
        stream.finish()
    print(out.name, out.stat().st_size, "bytes. Recovery key:", backup.key_text(KEY))
