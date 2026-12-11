import unittest

from nova import checks
from nova.whatsapp import SyntheticConnector, summarise, write_reply, REPLACED, SAFE_REPLY

LINK = SyntheticConnector()
DINNER = LINK.messages("personal", "alex")     # written Thu 10 and Fri 11 December 2026
CHAIRS = LINK.messages("business", "alex")
MUM = LINK.messages("personal", "mum")


class Script:
    """A model that gives these replies in order."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def stream_chat(self, messages):
        self.prompts.append(messages[-1]["content"])
        yield self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]


class DateTest(unittest.TestCase):
    def test_day_words_are_worked_out_in_code(self):
        notes = " ".join(checks.day_notes(DINNER))
        self.assertIn("means Saturday 12 December 2026", notes)
        self.assertIn("means Sunday 13 December 2026", " ".join(checks.day_notes(MUM)))

    def test_wrong_dates_are_found(self):
        for text in ("Dinner on Saturday, December 10, 2026", "Dinner on December 14",
                     "Saturday 11 December", "2026年11月13日吃饭", "30 February"):
            self.assertTrue(checks.date_problems(text, DINNER), text)

    def test_right_dates_pass(self):
        for text in ("Dinner on Saturday 12 December at 7pm", "Asked on 11 December",
                     "Saturday, December 12, 2026", "2026年12月11日", "Saturday at 7pm"):
            self.assertEqual(checks.date_problems(text, DINNER), [], text)

    def test_summary_is_retried_then_flagged(self):
        fixed = summarise(Script("Dinner December 14", "Dinner on Saturday"), "s", "r", DINNER)
        self.assertEqual(fixed, "Dinner on Saturday")
        self.assertIn("⚠", summarise(Script("Dinner December 14"), "s", "r", DINNER))


class CommitmentTest(unittest.TestCase):
    def test_unsupported_drafts_are_caught(self):
        for draft in ("I have attached the quotation.", "I've just sent it.", "I'll send it by noon.",
                      "It will cost $400.", "Yes, that works.", "Sure, see you there!", "好的，没问题。"):
            self.assertTrue(checks.unsupported(draft, CHAIRS), draft)

    def test_safe_drafts_pass(self):
        for draft in (SAFE_REPLY, "收到，我确认一下再回复你。", "Let me check and let you know.",
                      "Which day works best for you?", "I'll check on the quotation."):
            self.assertEqual(checks.unsupported(draft, CHAIRS), [], draft)

    def test_the_owners_own_words_are_allowed(self):
        self.assertEqual(checks.unsupported("Yes, 7pm is fine.", DINNER, "yes, 7pm is fine"), [])
        self.assertEqual(checks.unsupported("I'll bring it on 周日", MUM, "I will bring it"), [])
        self.assertTrue(checks.unsupported("Okay, I'll let you book it.", DINNER, "yes, 7pm is fine"))

    def test_bad_draft_is_replaced_with_a_safe_one(self):
        engine = Script("I've sent it already.")
        self.assertEqual(write_reply(engine, "r", CHAIRS, ""), (SAFE_REPLY, REPLACED))
        self.assertEqual(len(engine.prompts), 2)
        self.assertIn("rejected", engine.prompts[1])
        self.assertEqual(write_reply(engine, "r", CHAIRS, "not yet")[0], "not yet")

    def test_good_second_attempt_is_used(self):
        self.assertEqual(write_reply(Script("Sent it!", "Let me check."), "r", CHAIRS, ""),
                         ("Let me check.", ""))


if __name__ == "__main__":
    unittest.main()
