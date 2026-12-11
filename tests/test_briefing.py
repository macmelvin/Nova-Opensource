"""Statuses, repeats, snooze and the daily briefing. Fixed clock: Fri 11 Dec 2026, 10:00."""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

from nova import briefing, tasks as tasks_module, when
from nova.engine import Engine
from nova.extract import draft_task
from nova.server import NovaServer
from nova.store import Store
from nova.tasks import TaskError, TaskStore, next_date

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=when.SGT)


def at(day, hour=10, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=when.SGT)


class Script(Engine):
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), 0

    def stream_chat(self, messages):
        self.calls += 1
        yield self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]

    def complete_json(self, messages, schema):
        return self.replies[0]

    def status(self):
        return {"ready": True, "model": "test"}


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.store = TaskStore(self.dir / "tasks")
        self.clock = NOW
        for target in (tasks_module, when):
            patch = mock.patch.object(target, "now_sg", lambda: self.clock)
            patch.start()
            self.addCleanup(patch.stop)

    def add(self, title, due_date="", due_time="", **extra):
        return self.store.create(dict(title=title, due_date=due_date, due_time=due_time, **extra))

    def named(self, items):
        return [i["title"] for i in items]


class StatusTest(Base):
    def test_pending_in_progress_done_and_back(self):
        task = self.add("Report", "2026-12-12")
        started = self.store.update(task["id"], {"status": "in_progress"})
        self.assertEqual((started["status"], started["completed"]), ("in_progress", ""))
        done = self.store.update(task["id"], {"status": "done"})
        self.assertTrue(done["completed"].startswith("2026-12-11"))
        self.assertEqual(self.store.update(task["id"], {"status": "open"})["completed"], "")
        with self.assertRaises(TaskError):
            self.store.update(task["id"], {"status": "later"})

    def test_a_started_task_still_counts_as_a_duplicate_and_still_reminds(self):
        task = self.add("Report", "2026-12-11", "09:00")
        self.store.update(task["id"], {"status": "in_progress"})
        with self.assertRaises(TaskError):
            self.add("Report", "2026-12-11", "09:00")
        self.assertEqual(len(self.store.send_due_reminders(lambda t: True, NOW)), 1)

    def test_tasks_saved_by_the_old_version_still_work_and_are_not_rewritten(self):
        old = {"id": "a" * 32, "title": "Old task", "notes": "", "due_date": "2026-12-10",
               "due_time": "", "priority": "normal", "status": "open", "created": "x",
               "updated": "x", "completed": "", "reminded_for": ""}
        self.store.path.write_text(json.dumps({"version": 1, "tasks": [old]}))
        before = self.store.path.read_bytes()
        data = briefing.build(self.store.list(), NOW)
        self.assertEqual(self.named(data["sections"]["overdue"]), ["Old task"])
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertEqual(self.store.update("a" * 32, {"status": "done"})["status"], "done")


class RepeatTest(Base):
    def test_next_dates(self):
        self.assertEqual(next_date(date(2026, 12, 31), "daily"), date(2027, 1, 1))
        self.assertEqual(next_date(date(2026, 12, 11), "weekdays"), date(2026, 12, 14))  # Fri → Mon
        self.assertEqual(next_date(date(2026, 12, 11), "weekly"), date(2026, 12, 18))
        feb = next_date(date(2027, 1, 31), "monthly", 31)
        self.assertEqual(feb, date(2027, 2, 28))
        self.assertEqual(next_date(feb, "monthly", 31), date(2027, 3, 31))
        self.assertEqual(next_date(date(2028, 1, 31), "monthly", 31), date(2028, 2, 29))

    def test_completing_creates_the_next_one_once(self):
        task = self.add("Pills", "2026-12-11", "08:00", repeat="daily")
        self.store.update(task["id"], {"status": "done"})
        self.store.update(task["id"], {"status": "done"})
        open_ones = [t for t in self.store.list() if t["status"] == "open"]
        self.assertEqual([(t["due_date"], t["due_time"], t["repeat"]) for t in open_ones],
                         [("2026-12-12", "08:00", "daily")])

    def test_a_late_completion_skips_to_the_future(self):
        task = self.add("Report", "2026-11-20", repeat="weekly")  # a Friday, 3 weeks ago
        self.store.update(task["id"], {"status": "done"})
        self.assertEqual(self.store.list()[-1]["due_date"], "2026-12-18")

    def test_unticking_removes_the_untouched_next_one(self):
        task = self.add("Pills", "2026-12-11", repeat="daily")
        self.store.update(task["id"], {"status": "done"})
        self.store.update(task["id"], {"status": "open"})
        self.assertEqual(len(self.store.list()), 1)
        self.store.update(task["id"], {"status": "done"})
        self.assertEqual(len(self.store.list()), 2)

    def test_unticking_keeps_a_next_one_you_have_changed(self):
        task = self.add("Pills", "2026-12-11", repeat="daily")
        self.store.update(task["id"], {"status": "done"})
        follow = self.store.list()[-1]
        self.clock = NOW + timedelta(minutes=5)
        self.store.update(follow["id"], {"notes": "changed"})
        self.assertEqual(self.store.update(task["id"], {"status": "open"})["repeat"], "")
        self.assertEqual(len(self.store.list()), 2)

    def test_repeat_needs_a_date_and_a_known_value(self):
        for fields in ({"repeat": "daily"}, {"repeat": "hourly", "due_date": "2026-12-12"}):
            with self.assertRaises(TaskError):
                self.store.create(dict(title="x", **fields))

    def test_repeats_are_understood_in_english_and_chinese(self):
        cases = {"Remind me every Monday to send the report": ("weekly", "2026-12-14"),
                 "Remind me to stretch every weekday at 3pm": ("weekdays", "2026-12-11"),
                 "提醒我每天晚上9点吃药": ("daily", "2026-12-11"),
                 "提醒我每周一开会": ("weekly", "2026-12-14"),
                 "Remind me to call Ali tomorrow": ("", "2026-12-12")}
        for sentence, expected in cases.items():
            draft = draft_task(Script('{"title": "", "task_count": 1}'), sentence, NOW)["draft"]
            self.assertEqual((draft["repeat"], draft["due_date"]), expected, sentence)

    def test_repeat_without_a_date_asks(self):
        got = draft_task(Script('{"title": "", "task_count": 1}'), "提醒我每周写周报", NOW)
        self.assertIn("due_date", [q["field"] for q in got["questions"]])


class SnoozeTest(Base):
    def setUp(self):
        super().setUp()
        self.sent = []
        self.task = self.add("Call Ali", "2026-12-11", "09:00")

    def check(self, now):
        self.store.send_due_reminders(lambda t: self.sent.append(now) or True, now)

    def test_snooze_delays_then_reminds_once_and_keeps_the_due_date(self):
        self.check(NOW)
        snoozed = self.store.snooze(self.task["id"], "1h", NOW)
        self.assertEqual((snoozed["due_date"], snoozed["due_time"]), ("2026-12-11", "09:00"))
        self.check(at(11, 10, 59))
        self.assertEqual(len(self.sent), 1)
        self.check(at(11, 11))
        self.check(at(11, 12))
        self.assertEqual(len(self.sent), 2)

    def test_choices_survive_a_restart(self):
        self.assertTrue(self.store.snooze(self.task["id"], "tomorrow", NOW)["snoozed_until"]
                        .startswith("2026-12-12T09:00"))
        reopened = TaskStore(self.dir / "tasks")
        self.assertEqual(reopened.send_due_reminders(lambda t: True, at(11, 23)), [])
        self.assertEqual(len(reopened.send_due_reminders(lambda t: True, at(12, 9))), 1)

    def test_cancel_edit_and_finish_clear_a_snooze(self):
        for change in (lambda i: self.store.snooze(i, "off", NOW),
                       lambda i: self.store.update(i, {"due_time": "18:00"}),
                       lambda i: self.store.update(i, {"status": "done"})):
            self.store.update(self.task["id"], {"status": "open"})
            self.store.snooze(self.task["id"], "3h", NOW)
            self.assertEqual(change(self.task["id"])["snoozed_until"], "")
        with self.assertRaises(TaskError):
            self.store.snooze(self.task["id"], "1h", NOW)  # it is done
        with self.assertRaises(TaskError):
            self.store.snooze(self.task["id"], "forever", NOW)


class BriefingTest(Base):
    def setUp(self):
        super().setUp()
        self.add("Late report", "2026-12-09", priority="high")
        self.add("Morning call", "2026-12-11", "09:00")
        self.add("Dinner", "2026-12-11", "19:00")
        self.add("Rent", "2026-12-18")
        self.add("Far away", "2027-03-01")
        self.add("Someday", priority="urgent")
        started = self.add("Deck", "2026-12-14")
        self.store.update(started["id"], {"status": "in_progress"})
        finished = self.add("Email Bo", "2026-12-11")
        self.store.update(finished["id"], {"status": "done"})
        self.data = briefing.build(self.store.list(), NOW)

    def test_each_section_is_exact(self):
        got = {k: self.named(v) for k, v in self.data["sections"].items()}
        self.assertEqual(got, {
            "overdue": ["Late report", "Morning call"], "today": ["Dinner"],
            "in_progress": ["Deck"], "high": ["Someday", "Late report"],
            "upcoming": ["Deck", "Rent"], "reminders": ["Late report", "Morning call"],
            "completed": ["Email Bo"]})
        self.assertEqual((self.data["date_text"], self.data["time"]),
                         ("Friday 11 December 2026", "10:00"))
        self.assertEqual((self.data["done_today"], self.data["left_today"], self.data["undated"]),
                         (1, 3, 1))

    def test_the_day_changes_at_singapore_midnight(self):
        later = briefing.build(self.store.list(), at(12, 0, 1))
        self.assertEqual(later["date"], "2026-12-12")
        self.assertIn("Dinner", self.named(later["sections"]["overdue"]))
        self.assertEqual(later["sections"]["completed"], [])

    def test_text_has_only_real_tasks_and_dates(self):
        for chinese, words in ((False, ("Friday 11 December 2026", "2 overdue", "Wed 9 Dec 2026")),
                               (True, ("2026年12月11日", "逾期 2 项", "12月9日（周三）"))):
            text = briefing.as_text(self.data, chinese)
            for word in words + ("Late report", "Dinner", "Email Bo"):
                self.assertIn(word, text)
            self.assertNotIn("Far away", text)

    def test_empty_briefing_says_so(self):
        self.assertIn("You have no tasks", briefing.as_text(briefing.build([], NOW)))
        self.assertEqual(briefing.summarise(Script("Invented"), briefing.build([], NOW)), "")

    def test_requests_in_both_languages(self):
        for text in ("Give me today's briefing", "Brief me", "What do I have today?", "What's overdue?",
                     "my morning briefing please", "今天的简报", "给我今天的简报", "我今天要做什么",
                     "今天有什么任务？", "有哪些逾期任务"):
            self.assertTrue(briefing.wants(text), text)
        for text in ("Write a briefing for my boss", "brief me on quantum physics",
                     "What is today's date?", "今天天气怎么样", "帮我写一份简报给老板",
                     "Remind me about the daily briefing at 9"):
            self.assertFalse(briefing.wants(text), text)

    def test_a_summary_with_invented_details_is_not_shown(self):
        for bad in ("Finish the Late report by 5pm.", "Rent is due on Monday.", "明天交报告。",
                    "You have 7 overdue tasks.", "Handle 'Payment of rent' next.", "先做“交房租”。"):
            engine = Script(bad)
            self.assertEqual(briefing.summarise(engine, self.data), "", bad)
            self.assertEqual(engine.calls, 2)
        good = "Start with the Late report, which is overdue, then the Morning call."
        self.assertEqual(briefing.summarise(Script(good), self.data), good)
        self.assertEqual(briefing.summarise(Script("Due 17:45.", good), self.data), good)


class ScheduleTest(Base):
    def setUp(self):
        super().setUp()
        self.schedule = briefing.Schedule(self.store.directory)
        self.sent = []
        self.add("Secret client call", "2026-12-12")

    def tick(self, now, works=True):
        return self.schedule.send_if_due(
            self.store, lambda *a: self.sent.append(a) is None and works, now)

    def test_off_by_default_then_once_a_day(self):
        self.assertFalse(self.tick(at(11, 23)))
        self.schedule.set(True, "08:00", at(11, 7))
        self.assertFalse(self.tick(at(11, 7, 59)))
        self.assertTrue(self.tick(at(11, 8)))
        self.assertFalse(self.tick(at(11, 9)))
        self.assertTrue(self.tick(at(12, 8, 30)))
        self.assertEqual(len(self.sent), 2)

    def test_setting_a_past_time_starts_tomorrow(self):
        self.schedule.set(True, "08:00", NOW)
        self.assertFalse(self.tick(NOW))
        self.assertTrue(self.tick(at(12, 8)))

    def test_opened_late_it_still_sends_that_day_even_after_restart(self):
        self.schedule.set(True, "08:00", at(10, 7))
        self.schedule = briefing.Schedule(self.store.directory)
        self.assertTrue(self.tick(at(11, 15)))

    def test_failure_is_retried_and_no_task_names_are_shown(self):
        self.schedule.set(True, "08:00", at(11, 7))
        self.assertFalse(self.tick(at(11, 8), works=False))
        self.assertTrue(self.tick(at(11, 8, 1)))
        self.assertNotIn("Secret", json.dumps(self.sent))

    def test_bad_times_are_refused(self):
        for enabled, time in ((True, "25:00"), (True, "8am"), ("yes", "08:00"), (True, None)):
            with self.assertRaises(TaskError):
                self.schedule.set(enabled, time, NOW)


class ServerTest(Base):
    def setUp(self):
        super().setUp()
        self.engine = Script("model reply")
        self.server = NovaServer(("127.0.0.1", 0), self.engine, Store(self.dir), tasks=self.store)
        self.server.RequestHandlerClass.log_message = lambda *a: None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = "http://127.0.0.1:%d" % self.server.server_port

    def call(self, path, body=None):
        request = urllib.request.Request(
            self.base + path, None if body is None else json.dumps(body).encode(),
            {"Content-Type": "application/json", "X-Nova-Build": self.server.build,
             "Origin": self.base})
        try:
            with urllib.request.urlopen(request, timeout=20) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as err:
            return err.code, err.read().decode()

    def test_chat_briefing_comes_from_tasks_not_the_model(self):
        self.add("Dinner", "2026-12-11", "19:00")
        for message, word in (("Give me today's briefing", "Due today"), ("今天的简报", "今天到期")):
            cid = json.loads(self.call("/api/conversations", {})[1])["id"]
            status, body = self.call("/api/chat", {"conversation_id": cid, "message": message})
            self.assertEqual(status, 200)
            reply = "".join(json.loads(l).get("text", "") for l in body.splitlines())
            self.assertIn("Dinner", reply)
            self.assertIn(word, reply)
        self.assertEqual(self.engine.calls, 0)

    def test_briefing_schedule_and_snooze_routes(self):
        task = self.add("Call Ali", "2026-12-11", "09:00")
        data = json.loads(self.call("/api/briefing")[1])
        self.assertEqual(self.named(data["sections"]["overdue"]), ["Call Ali"])
        self.assertFalse(data["schedule"]["enabled"])
        self.assertEqual(self.call("/api/briefing/schedule", {"enabled": True, "time": "08:00"})[0], 200)
        self.assertEqual(self.call("/api/briefing/schedule", {"enabled": True, "time": "x"})[0], 400)
        status, body = self.call("/api/tasks/%s/snooze" % task["id"], {"for": "1h"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["snoozed_until"])
        self.assertEqual(self.call("/api/tasks/%s/snooze" % ("0" * 32), {"for": "1h"})[0], 404)
        self.assertEqual(self.call("/api/briefing/summary", {})[0], 200)

    def test_briefing_is_locked_with_the_passcode(self):
        self.server.auth.set_passcode("correct horse battery")
        self.assertEqual(self.call("/api/briefing")[0], 401)
        self.assertEqual(self.call("/api/briefing/summary", {})[0], 401)


if __name__ == "__main__":
    unittest.main()
