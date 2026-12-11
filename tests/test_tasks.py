"""Task tests with a fixed clock: Friday 11 December 2026, 10:00 Singapore time."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from nova import when
from nova.engine import Engine, EngineError
from nova.extract import TRIGGER, draft_task
from nova.tasks import TaskError, TaskStore

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=when.SGT)

# sentence -> (date, time) understood without any question
CLEAR = {
    "Remind me to call Ali tomorrow at 3pm": ("2026-12-12", "15:00"),
    "remind me to pay rent on 15 Dec": ("2026-12-15", ""),
    "add task: send report Dec 20th at 9:30am": ("2026-12-20", "09:30"),
    "remind me today at 17:00 to leave": ("2026-12-11", "17:00"),
    "remind me on Monday to book flights": ("2026-12-14", ""),
    "remind me the day after tomorrow to water plants": ("2026-12-13", ""),
    "remind me in 3 days to follow up": ("2026-12-14", ""),
    "remind me in 2 hours to check the oven": ("2026-12-11", "12:00"),
    "remind me tomorrow morning at 9 to jog": ("2026-12-12", "09:00"),
    "remind me tonight at 8 to call mum": ("2026-12-11", "20:00"),
    "remind me to renew the licence on 5/1": ("2027-01-05", ""),
    "remind me at noon to eat": ("2026-12-11", "12:00"),
    "提醒我明天下午三点给王经理打电话": ("2026-12-12", "15:00"),
    "提醒我后天上午9点半开会": ("2026-12-13", "09:30"),
    "提醒我下周二交报告": ("2026-12-15", ""),
    "提醒我12月20日晚上8点吃饭": ("2026-12-20", "20:00"),
    "提醒我明晚8点看电影": ("2026-12-12", "20:00"),
    "提醒我两个小时后喝水": ("2026-12-11", "12:00"),
}

# sentence -> field that NOVA must ask about instead of guessing
UNCLEAR = {
    "remind me to call Ali next Friday": "due_date",
    "remind me on Friday to submit": "due_date",          # today is Friday
    "remind me next week to review": "due_date",
    "remind me to tidy up this weekend": "due_date",
    "remind me later to reply": "due_date",
    "remind me to buy milk": "due_date",
    "remind me tomorrow at 3 to call": "due_time",
    "remind me tomorrow evening to call": "due_time",
    "remind me at 8am to stretch": "due_date",            # already past today
    "remind me on 2026-12-01 to file": "due_date",        # in the past
    "remind me on 31/2 to file": "due_date",              # no such date
    "remind me tomorrow or on Monday to call": "due_date",
    "提醒我下周开会": "due_date",
    "提醒我明天三点开会": "due_time",
    "提醒我改天打电话": "due_date",
}


class WhenTest(unittest.TestCase):
    def test_clear_dates(self):
        for text, expected in CLEAR.items():
            with self.subTest(text):
                got = when.parse(text, NOW)
                self.assertEqual((got["due_date"], got["due_time"]), expected)
                self.assertEqual(got["questions"], [])

    def test_unclear_input_asks(self):
        for text, field in UNCLEAR.items():
            with self.subTest(text):
                got = when.parse(text, NOW)
                self.assertIn(field, [q["field"] for q in got["questions"]])
                self.assertEqual(got[field], "")

    def test_task_without_date_is_allowed(self):
        got = when.parse("add task: buy milk", NOW)
        self.assertEqual((got["due_date"], got["questions"]), ("", []))

    def test_ordinary_numbers_are_not_times(self):
        got = when.parse("add task: print 3 copies of form 12", NOW)
        self.assertEqual((got["due_date"], got["due_time"], got["questions"]), ("", "", []))

    def test_priority(self):
        for text, expected in (("urgent: call", "urgent"), ("important call", "high"),
                               ("call, not urgent", "low"), ("call", "normal"),
                               ("紧急：回电话", "urgent"), ("不急，回电话", "low")):
            self.assertEqual(when.priority_of(text), expected, text)

    def test_trigger_phrases(self):
        for text in ("Remind me to call", "add a task: x", "todo: x", "提醒我开会", "帮我添加任务：x"):
            self.assertTrue(TRIGGER.search(text), text)
        for text in ("Remind me of the project name", "remind me what we said", "What did you remind me of?", "How do I create a task force?", "你会提醒吗"):
            self.assertFalse(TRIGGER.search(text), text)


class FakeEngine(Engine):
    def __init__(self, reply):
        self.reply = reply

    def complete_json(self, messages, schema):
        if self.reply is None:
            raise EngineError("down")
        return self.reply


class DraftTest(unittest.TestCase):
    TEXT = "Remind me to call Ali tomorrow at 3pm, urgent"

    def draft(self, reply, text=TEXT):
        return draft_task(FakeEngine(reply), text, NOW)

    def test_good_model_reply(self):
        got = self.draft(json.dumps({"title": "Call Ali", "task_count": 1}))
        self.assertEqual(got["draft"], {"title": "Call Ali", "due_date": "2026-12-12",
                                        "due_time": "15:00", "priority": "urgent", "notes": "", "repeat": ""})
        self.assertEqual(got["notice"], "")

    def test_model_cannot_set_dates_or_other_fields(self):
        got = self.draft('{"title":"Call Ali","task_count":1,"due_date":"2030-01-01",'
                         '"status":"done"}')
        self.assertEqual(got["draft"]["due_date"], "2026-12-12")
        self.assertNotIn("status", got["draft"])

    def test_bad_or_invented_replies_fall_back_to_the_users_words(self):
        for reply in ("not json", "[1]", '{"title": 5}', None,
                      '{"title":"Transfer money to Bob","task_count":1}',
                      json.dumps({"title": "x" * 500, "task_count": 1})):
            with self.subTest(reply):
                got = self.draft(reply)
                self.assertIn("call Ali", got["draft"]["title"])
                self.assertNotIn("Bob", got["draft"]["title"])
                self.assertTrue(got["notice"])

    def test_empty_title_asks(self):
        got = self.draft('{"title":"","task_count":0}', "Remind me tomorrow")
        self.assertEqual(got["questions"][0]["field"], "title")


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "tasks"
        self.store = TaskStore(self.dir)

    def tearDown(self):
        self.tmp.cleanup()

    def make(self, **extra):
        return self.store.create(dict({"title": "Call Ali", "due_date": "2026-12-12",
                                       "due_time": "15:00"}, **extra))

    def test_create_edit_complete_reopen_delete_and_persist(self):
        task = self.make()
        self.assertEqual(TaskStore(self.dir).list(), [task])  # survives a restart
        self.assertEqual(self.store.update(task["id"], {"title": "Call Bo"})["title"], "Call Bo")
        done = self.store.update(task["id"], {"status": "done"})
        self.assertTrue(done["completed"])
        self.assertEqual(self.store.update(task["id"], {"status": "open"})["completed"], "")
        self.store.delete(task["id"])
        self.assertEqual(TaskStore(self.dir).list(), [])

    def test_duplicates_are_blocked(self):
        first = self.make()
        with self.assertRaises(TaskError) as caught:
            self.make(title="  call ali. ")
        self.assertEqual(caught.exception.code, 409)
        other = self.make(due_time="16:00")  # different time is a different task
        with self.assertRaises(TaskError):
            self.store.update(other["id"], {"due_time": "15:00"})
        self.store.update(first["id"], {"status": "done"})
        self.make()  # a completed task does not block a new one
        with self.assertRaises(TaskError):
            self.store.update(first["id"], {"status": "open"})

    def test_invalid_data_is_rejected_and_nothing_changes(self):
        task = self.make()
        for bad in ({"due_date": "2026-02-30"}, {"due_date": "tomorrow"}, {"due_time": "25:00"},
                    {"priority": "huge"}, {"status": "gone"}, {"title": " "}, {"title": 5},
                    {"id": "x"}, {"due_date": ""}):
            with self.subTest(bad):
                with self.assertRaises(TaskError):
                    self.store.update(task["id"], bad)
        self.assertEqual(self.store.list(), [task])

    def test_damaged_file_is_never_overwritten(self):
        self.store.path.write_text("{broken")
        with self.assertRaises(TaskError):
            self.make()
        self.assertEqual(self.store.path.read_text(), "{broken")

    def test_reminders(self):
        task = self.make()
        sent = []
        notify = lambda t: sent.append(t["title"]) or True
        due = datetime(2026, 12, 12, 15, 0, tzinfo=when.SGT)
        self.store.send_due_reminders(notify, due - timedelta(minutes=1))
        self.assertEqual(sent, [])
        self.store.send_due_reminders(notify, due)
        self.store.send_due_reminders(notify, due + timedelta(hours=1))
        self.assertEqual(sent, ["Call Ali"])  # only once
        TaskStore(self.dir).send_due_reminders(notify, due + timedelta(days=1))
        self.assertEqual(len(sent), 1)  # not repeated after restart
        self.store.update(task["id"], {"due_time": "17:00"})
        self.store.send_due_reminders(notify, due + timedelta(hours=3))
        self.assertEqual(len(sent), 2)  # rescheduled tasks remind again

    def test_date_only_reminds_at_nine_and_done_tasks_do_not(self):
        task = self.make(due_time="")
        sent = []
        notify = lambda t: sent.append(t) or True
        self.store.send_due_reminders(notify, datetime(2026, 12, 12, 8, 59, tzinfo=when.SGT))
        self.assertEqual(sent, [])
        self.store.update(task["id"], {"status": "done"})
        self.store.send_due_reminders(notify, datetime(2026, 12, 13, 9, 0, tzinfo=when.SGT))
        self.assertEqual(sent, [])

    def test_failed_notification_is_retried(self):
        self.make()
        late = datetime(2026, 12, 13, tzinfo=when.SGT)
        self.assertEqual(self.store.send_due_reminders(lambda t: False, late), [])
        self.assertEqual(len(self.store.send_due_reminders(lambda t: True, late)), 1)


if __name__ == "__main__":
    unittest.main()
