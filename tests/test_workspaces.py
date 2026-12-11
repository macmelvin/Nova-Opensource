"""Workspaces, notes, Excel/PowerPoint, follow-ups and auto-lock. All data is made up."""
import io
import json
import shutil
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from nova import auth as a
from nova import knowledge, office, workspaces
from nova.server import NovaServer, build_prompt
from nova.store import Store

PASS = "correct horse battery"
KEY = b"k" * 32
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
P = 'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
A = 'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"'


def zipped(parts):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, text in parts.items():
            archive.writestr(name, text)
    return out.getvalue()


def rels(*targets):
    return ('<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">%s'
            '</Relationships>' % "".join('<Relationship Id="%s" Type="%s" Target="%s"/>' % t for t in targets))


def workbook(extra=None):
    shared = ["Item", "Cost", "Due", "Projector", "Catering for the Marigold launch"]
    parts = {
        "xl/workbook.xml": '<workbook %s %s><sheets><sheet name="Budget" sheetId="1" r:id="r1"/></sheets></workbook>' % (S, R),
        "xl/_rels/workbook.xml.rels": rels(("r1", "worksheet", "worksheets/sheet1.xml")),
        "xl/sharedStrings.xml": "<sst %s>%s</sst>" % (S, "".join("<si><t>%s</t></si>" % s for s in shared)),
        "xl/styles.xml": '<styleSheet %s><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>' % S,
        "xl/worksheets/sheet1.xml": (
            '<worksheet %s><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>3</v></c><c r="B2"><v>850</v></c><c r="C2" s="1"><v>46374</v></c></row>'
            '<row r="3"><c r="A3" t="s"><v>4</v></c><c r="B3"><v>0.30000000000000004</v></c></row>'
            '<row r="4"><c r="A4" t="inlineStr"><is><t>password: hunter2secret</t></is></c></row>'
            '</sheetData></worksheet>' % S),
    }
    parts.update(extra or {})
    return zipped(parts)


def slides():
    def slide(text):
        return '<p:sld %s %s><a:p><a:r><a:t>%s</a:t></a:r></a:p></p:sld>' % (P, A, text)
    return zipped({
        "ppt/presentation.xml": '<p:presentation %s %s><p:sldIdLst><p:sldId id="1" r:id="b"/><p:sldId id="2" r:id="a"/></p:sldIdLst></p:presentation>' % (P, R),
        "ppt/_rels/presentation.xml.rels": rels(("a", "slide", "slides/slide1.xml"), ("b", "slide", "slides/slide2.xml")),
        "ppt/slides/slide1.xml": slide("Venue is the Orchid Hall"),
        "ppt/slides/slide2.xml": slide("Marigold launch plan"),
        "ppt/slides/_rels/slide1.xml.rels": rels(("n", "http://x/notesSlide", "../notesSlides/notesSlide1.xml")),
        "ppt/notesSlides/notesSlide1.xml": slide("Deposit is already paid"),
    })


class OfficeTest(unittest.TestCase):
    def test_excel_rows_keep_headings_dates_and_location(self):
        pages = office.xlsx_pages(workbook())
        where, text = pages[0]
        self.assertIn("sheet “Budget”", where)
        self.assertIn("Item: Projector; Cost: 850; Due: 2026-12-18", text)
        self.assertIn("Cost: 0.3", text)

    def test_powerpoint_follows_slide_order_and_includes_notes(self):
        pages = office.pptx_pages(slides())
        self.assertEqual([p[0] for p in pages], ["slide 1", "slide 2"])
        self.assertIn("Marigold", pages[0][1])
        self.assertIn("Deposit is already paid", pages[1][1])

    def test_passwords_are_removed(self):
        text = "".join(p[2] for p in knowledge.passages(knowledge.extract("x.xlsx", workbook())))
        self.assertNotIn("hunter2secret", text)

    def test_hostile_files_are_refused(self):
        bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]><sst %s/>' % S
        with self.assertRaises(ValueError):
            office.xlsx_pages(workbook({"xl/sharedStrings.xml": bomb}))
        with self.assertRaises(ValueError):
            office.xlsx_pages(workbook({"xl/sharedStrings.xml": bomb.encode("utf-16")}))
        with self.assertRaises(ValueError):
            office.xlsx_pages(workbook({"xl/sharedStrings.xml": " " * (office.MAX_MEMBER_BYTES + 1)}))

    def test_a_link_pointing_outside_the_file_is_not_followed(self):
        data = workbook({"xl/_rels/workbook.xml.rels": rels(("r1", "worksheet", "../../../etc/passwd"))})
        with self.assertRaises(KeyError):  # only names inside the zip exist
            office.xlsx_pages(data)


class Base(unittest.TestCase):
    def setUp(self):
        # Not under /var/folders-only rules: check_folder works on any temporary folder.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "data"
        self.data.mkdir()
        self.spaces = workspaces.Workspaces(knowledge.Brain(self.data / "brain", self.data))
        self.notes = workspaces.Notes(self.spaces)
        self.client = self.spaces.add_client("Acme")["id"]
        self.other = self.spaces.add_client("Birch")["id"]

    def folder(self, name, files):
        path = self.root / "docs" / name
        path.mkdir(parents=True)
        for filename, content in files.items():
            (path / filename).write_bytes(content if isinstance(content, bytes) else content.encode())
        return str(path)

    def save(self, workspace, title, text, note_id=None):
        preview = self.notes.review(KEY, workspace, note_id, title, text)
        return self.notes.save(KEY, preview["change"], preview["approval"])

    def find(self, workspace, query):
        return self.spaces.brain(workspace).search(query, notes=self.notes.documents(KEY, workspace))


class IsolationTest(Base):
    def test_each_workspace_only_finds_its_own(self):
        self.spaces.add_folder(self.client, self.folder("acme", {"a.md": "The launch codename is Marigold."}))
        self.spaces.add_folder("business", self.folder("biz", {"b.md": "The launch codename is Teak."}))
        self.save(self.other, "Birch plan", "The launch codename is Saffron.")
        found = {w: " ".join(r["text"] for r in self.find(w, "launch codename"))
                 for w in ("personal", "business", self.client, self.other)}
        self.assertEqual(found["personal"], "")
        self.assertIn("Teak", found["business"])
        self.assertIn("Marigold", found[self.client])
        self.assertIn("Saffron", found[self.other])
        for workspace, text in found.items():
            self.assertLessEqual(sum(word in text for word in ("Teak", "Marigold", "Saffron")), 1, workspace)

    def test_a_folder_belongs_to_one_workspace(self):
        path = self.folder("acme", {"a.md": "text"})
        self.spaces.add_folder(self.client, path)
        for target, attempt in (("business", path), ("personal", str(Path(path).parent))):
            with self.assertRaisesRegex(knowledge.BrainError, "already in|only one"):
                self.spaces.add_folder(target, attempt)

    def test_made_up_workspace_ids_are_refused(self):
        for bad in ("../..", "client-00000000", "personal/../business", "", None, ["personal"]):
            with self.assertRaises(knowledge.BrainError):
                self.spaces.brain(bad)
            with self.assertRaises(knowledge.BrainError):
                self.notes.list(KEY, bad)

    def test_novas_own_data_cannot_be_added(self):
        self.save(self.client, "Secret", "client secret plan")
        with self.assertRaises(knowledge.BrainError):
            self.spaces.add_folder("personal", str(self.data / "brain" / "workspaces"))

    def test_a_note_file_moved_to_another_workspace_will_not_open(self):
        saved = self.save(self.client, "Plan", "Marigold")
        source = self.spaces.root / self.client / "notes" / (saved["id"] + ".vault")
        target = self.spaces.root / self.other / "notes"
        target.mkdir(parents=True)
        shutil.copy(source, target / source.name)
        with self.assertRaises(a.AuthError):
            self.notes.list(KEY, self.other)


class NoteTest(Base):
    def test_versions_are_kept_and_can_be_restored(self):
        note = self.save(self.client, "Plan", "first")["id"]
        self.save(self.client, "Plan", "second", note)
        preview = self.notes.restore(KEY, self.client, note, 1)
        self.assertIn("+first", preview["diff"])
        self.notes.save(KEY, preview["change"], preview["approval"])
        read = self.notes.read(KEY, self.client, note)
        self.assertEqual((read["current"], read["version"]["text"]), (3, "first\n"))
        self.assertEqual(self.notes.read(KEY, self.client, note, 2)["version"]["text"], "second\n")

    def test_nothing_is_written_without_the_exact_approval(self):
        preview = self.notes.review(KEY, self.client, None, "Plan", "approved text")
        changed = dict(preview["change"], text="something else\n")
        moved = dict(preview["change"], workspace=self.other)
        for change, token in ((preview["change"], "guess"), (changed, preview["approval"]),
                              (moved, preview["approval"])):
            with self.assertRaises(knowledge.BrainError):
                self.notes.save(KEY, change, token)
        self.assertEqual(self.notes.list(KEY, self.client) + self.notes.list(KEY, self.other), [])
        preview = self.notes.review(KEY, self.client, None, "Plan", "approved text")
        self.notes.save(KEY, preview["change"], preview["approval"])
        with self.assertRaises(knowledge.BrainError):  # once only
            self.notes.save(KEY, preview["change"], preview["approval"])

    def test_a_stale_edit_cannot_overwrite_a_newer_one(self):
        note = self.save(self.client, "Plan", "first")["id"]
        stale = self.notes.review(KEY, self.client, note, "Plan", "mine")
        newer = workspaces.Notes(self.spaces)  # another window or process
        other = newer.review(KEY, self.client, note, "Plan", "theirs")
        newer.save(KEY, other["change"], other["approval"])
        with self.assertRaisesRegex(knowledge.BrainError, "changed while"):
            self.notes.save(KEY, stale["change"], stale["approval"])
        self.assertEqual(self.notes.read(KEY, self.client, note)["version"]["text"], "theirs\n")

    def test_path_traversal_ids_are_refused(self):
        for bad in ("../../auth", "..", "a" * 15, "A" * 16, 5):
            with self.assertRaises(knowledge.BrainError):
                self.notes.read(KEY, self.client, bad)

    def test_titles_never_become_file_names(self):
        saved = self.save(self.client, "../../../escape", "text")
        files = [p.name for p in self.spaces.root.rglob("*.vault")]
        self.assertEqual(files, [saved["id"] + ".vault"])

    def test_notes_are_encrypted_on_disk(self):
        self.save(self.client, "Marigold plan", "The deposit is 900 dollars.")
        self.find(self.client, "deposit")  # searching must not write them out either
        for path in self.data.rglob("*"):
            if path.is_file():
                content = path.read_bytes()
                self.assertNotIn(b"Marigold", content, path)
                self.assertNotIn(b"deposit", content, path)
                if path.suffix == ".vault":
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_notes_are_searchable_with_their_version(self):
        note = self.save(self.client, "Venue", "The venue is Orchid Hall.")["id"]
        self.save(self.client, "Venue", "The venue is Lotus Room.", note)
        results = self.find(self.client, "venue")
        self.assertEqual([r["file"] for r in results], ["Venue"])
        self.assertIn("Lotus", results[0]["text"])
        self.assertIn("version 2", results[0]["ref"])

    def test_external_files_are_never_changed(self):
        path = self.folder("acme", {"a.md": "original", "b.xlsx": workbook(), "c.pptx": slides()})
        before = {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in Path(path).iterdir()}
        self.spaces.add_folder(self.client, path)
        self.assertTrue(self.find(self.client, "Marigold launch"))
        self.save(self.client, "a.md", "a note with the same name")
        self.assertEqual(before, {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in Path(path).iterdir()})


class FollowUpTest(unittest.TestCase):
    def history(self, workspace="personal"):
        return [{"role": "user", "content": "When is the lease renewal?"},
                {"role": "assistant", "content": "In May [1].", "origin": "documents",
                 "workspace": workspace}]

    def test_follow_up_borrows_the_earlier_question_from_the_same_workspace(self):
        for question in ("How much is it?", "What about the deposit?", "那押金呢？"):
            self.assertEqual(knowledge.earlier_questions(self.history(), question, "personal"),
                             ["When is the lease renewal?"], question)

    def test_never_from_another_workspace_or_ordinary_chat(self):
        self.assertEqual(knowledge.earlier_questions(self.history("business"), "How much is it?", "personal"), [])
        plain = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
        self.assertEqual(knowledge.earlier_questions(plain, "How much is it?", "personal"), [])

    def test_a_new_topic_stands_alone(self):
        self.assertEqual(knowledge.earlier_questions(
            self.history(), "How many days of annual leave do staff get?", "personal"), [])

    def test_ordinary_chat_does_not_see_client_answers(self):
        history = self.history("client-0123abcd") + [
            {"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
        sent = json.dumps(build_prompt(history, "what did we discuss?")[0])
        self.assertNotIn("In May", sent)
        self.assertIn("hello", sent)

    def test_citations_are_counted_by_code(self):
        self.assertEqual(knowledge.cited("Yes [2], and 【1】. Not [9].", 3), [1, 2])


class Qwen:
    def __init__(self):
        self.prompts = []

    def stream_chat(self, messages):
        self.prompts.append("\n".join(m["content"] for m in messages))
        yield "The venue is Orchid Hall [1]."

    def complete_json(self, messages, wanted):
        return "{}"

    def status(self):
        return {"ok": True}


class ServerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.auth = a.Auth(tmp.name, iterations=1000)
        self.auth.set_passcode(PASS)
        self.qwen = Qwen()
        self.server = NovaServer(("127.0.0.1", 0), self.qwen, Store(Path(tmp.name)), auth=self.auth)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.cookie = ""
        self.cookie = self.call("/api/auth/login", {"passcode": PASS})[2].split(";")[0]

    def call(self, path, body=None, idle=False):
        headers = {"Content-Type": "application/json", "Cookie": self.cookie,
                   "X-Nova-Build": self.server.build}
        if idle:
            headers["X-Nova-Idle"] = "1"
        request = urllib.request.Request(
            "http://127.0.0.1:%d%s" % (self.server.server_address[1], path),
            None if body is None else json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.status, r.read().decode(), r.headers.get("Set-Cookie", "")
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode(), ""

    def new_note(self, workspace, title, text):
        preview = json.loads(self.call("/api/notes/review", {
            "workspace": workspace, "title": title, "text": text})[1])
        return self.call("/api/notes/save", {"change": preview["change"], "approval": preview["approval"]})

    def test_notes_and_questions_stay_in_their_workspace(self):
        client = json.loads(self.call("/api/brain/client", {"name": "Acme"})[1])["id"]
        self.assertEqual(self.new_note(client, "Venue", "The venue is Orchid Hall.")[0], 200)
        cid = json.loads(self.call("/api/conversations", {})[1])["id"]

        def ask(text, workspace):
            return self.call("/api/chat", {"conversation_id": cid, "message": text, "brain": True,
                                           "workspace": workspace})

        reply = ask("Where is the venue?", "business")[1]
        self.assertNotIn("Orchid", reply)
        self.assertEqual(self.qwen.prompts, [])
        events = [json.loads(line) for line in ask("Where is the venue?", client)[1].splitlines()]
        self.assertTrue(events[-1]["sources"][0]["cited"])
        self.assertEqual(events[-1]["sources"][0]["workspace"], "Acme")
        ask("How big is it?", client)
        self.assertIn("Earlier questions", self.qwen.prompts[-1])
        self.assertEqual(ask("Where is the venue?", "client-ffffffff")[0], 404)

    def test_requests_from_an_untouched_page_do_not_keep_you_signed_in(self):
        session = self.auth.sessions[self.cookie.split("=")[1]]
        polls = [("/api/inbox/list", {}), ("/api/cal/agenda", {}), ("/api/mail/overview", {}),
                 ("/api/brain/status", {}), ("/api/notes/list", {"workspace": "personal"}),
                 ("/api/auto/overview", {}), ("/api/mcp/overview", {}), ("/api/briefing", None),
                 ("/api/tasks", None), ("/api/status", None), ("/api/auth", None)]
        long_ago = time.time() - a.IDLE_SECONDS + 100
        for path, body in polls:
            session[2] = long_ago
            self.call(path, body, idle=True)
            self.assertEqual(session[2], long_ago, path)
        # The timed checks don't count even without the mark.
        for path in ("/api/briefing", "/api/tasks", "/api/status", "/api/auth"):
            self.call(path)
            self.assertEqual(session[2], long_ago, path)
        self.call("/api/inbox/list", {})  # you, using it
        self.assertGreater(session[2], long_ago)

    def test_it_locks_while_the_page_keeps_polling(self):
        self.auth.sessions[self.cookie.split("=")[1]][2] = time.time() - a.IDLE_SECONDS - 1
        self.assertEqual(self.call("/api/inbox/list", {}, idle=True)[0], 401)
        self.assertEqual(self.call("/api/notes/list", {"workspace": "personal"})[0], 401)


if __name__ == "__main__":
    unittest.main()
