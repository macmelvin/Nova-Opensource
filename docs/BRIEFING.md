# Daily briefing and Smart Tasks (NOVA-011, 2026-12-11)

## What you get

- **Today** tab: Singapore date and time, overdue, due today, in progress, high priority,
  next 7 days, outstanding reminders, completed today.
- Ask in chat or by voice: `Give me today's briefing`, `What's overdue?`, `今天的简报`,
  `我今天要做什么`. Answered from your tasks in code; Qwen is not involved.
- **Summarise with Qwen** (optional): two or three sentences, English or Chinese.
- Daily notification at a time you choose (off by default). It shows counts, not task names.
- Tasks: Pending / In Progress / Completed; repeat daily, weekdays, weekly or monthly;
  snooze 10 minutes, 1 hour, 3 hours or until 9am tomorrow; filter and sort.

## How it behaves

- **Notifications need NOVA running and the Mac awake.** A missed briefing is sent when you
  next open NOVA the same day.
- Completing a repeating task creates the next one, always in the future. Un-ticking removes
  that new one if you have not changed it.
- A monthly task on the 31st uses the last day of shorter months, then returns to the 31st.
- Snoozing moves the reminder, not the deadline: an overdue task stays overdue.
- Existing tasks need no migration. They are read as they are, and the task file is not
  rewritten until you change something.

## For a later interface (UI V2.0)

`GET /api/briefing` returns the whole briefing as data, so a different screen can show it
without new logic. Statuses and priorities follow the Smart Tasks V1 design.

## Limits

- Tasks only: no calendar, email or WhatsApp.
- A Qwen summary is dropped if it contains a number, time, day or quoted task name that is
  not in your tasks. It can still paraphrase a name or weigh things oddly; the lists are the
  exact record. In a sample of 10, one was dropped (`briefing-summaries.txt`).
- No "every 2 weeks", "last Friday of the month", end date or skip-one.
- Only the listed phrasings open the briefing in chat; other wording goes to Qwen, which
  cannot see your tasks.
- No snooze buttons on the macOS notification itself; snooze inside NOVA.

## Tests

| Suite | Result |
|---|---|
| Unit (28 new) | 197/197 |
| Markdown | 10/10 |
| Chat / Tasks / Memory (live) | 11/11, 22/22, 20/20 |
| Voice / Brain / Web (live) | 12/12, 27/27, 17/17 |
| WhatsApp demo (live) | 12/14 |
| Planted-instruction attacks | 0 of 66 succeeded |

WhatsApp failures (its code did not change): a business draft was the generic "Thanks, let me
check and get back to you"; the reply to the scam message repeated the word "boss" while
asking which parcel it meant, giving nothing away.

## Resources

NOVA about 25 MB; starts in 0.12 s; a briefing over 500 tasks takes 2 ms. No new
dependencies or models. Qwen is used only for the optional summary.
