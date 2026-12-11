# NOVA-003: Smart Tasks and Markdown, 2026-12-11

## Using it
Start a chat message with **Remind me to…**, **Add a task: …**, **todo: …**, **提醒我…** or
**添加任务：…**, or use the Tasks tab. NOVA shows a form; nothing is stored until you press
**Save task**. If a date or time is unclear it asks first.

## Reminders
- **They work only while NOVA is running** (`./run.sh` open) and the Mac is awake. The browser
  tab can be closed. Reminders missed while NOVA was closed are sent when it next starts.
- Sent as macOS notifications at the due time, or 09:00 for date-only tasks. If none appear,
  allow notifications for Script Editor in System Settings > Notifications.
- All times are Singapore time.

## Design
- Qwen only proposes the task title. Its reply is checked (valid JSON, length, words taken
  from your sentence); otherwise your own words are used and you are told.
- Dates, times and priority come from fixed rules in `nova/when.py`, not from the model.
- Every save is validated again by `nova/tasks.py`. The "Task saved" message is built from
  the stored task.
- Duplicate = an open task with the same title, date and time.
- Stored in `data/tasks/tasks.json` (unencrypted, not in Git).

## Reuse from Smart Tasks V1 (this project's own prototype; no third-party code)
Reused as design: priority levels, Singapore dates, Overdue/Today/Upcoming grouping,
validation rules, edit form. Rewritten: all code (V1 stored data in the browser and had no
AI). Left out: suggestions, categories, import/export, "in progress" status.

## Test results
- Unit and server tests: 30 pass. Markdown formatting and safety: `node tests/markdown_test.js` passes.
- Live tasks with `qwen3.5:4b` (e2e-tasks-results.txt): 22/22, including restart and one
  reminder handed to macOS. Whether the banner appeared on screen was not observed.
- Live chat regression (e2e-results-4b.txt): 11/11. The first run was 8/11 because a new
  system-prompt sentence made the model over-cautious; it is now added only when a message
  mentions tasks.
- Browser: formatted reply, clarification, save, complete, reopen, edit, delete; no console errors.

## Resources
No new dependencies or models. NOVA server about 16 MB RAM, idle CPU 0%. Qwen 4B about
4.2 GB while loaded (single short session). A task draft takes about 1 s once loaded.

## Limitations
- Date rules cover common English and Chinese phrasing only. Unusual wording (for example
  "end of next quarter", "三天内") may be missed: check the form before saving.
- One task per sentence. No repeating tasks. No snooze.
- Chat cannot list, edit or complete tasks; use the Tasks tab.
- Similar but differently worded tasks are not detected as duplicates.
- Markdown renderer covers the common features; maths notation is shown as typed.
