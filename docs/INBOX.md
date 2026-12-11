# Smart Inbox

One list of what needs your attention. It needs a passcode, like calendar and email.

## Sources

| Source | What appears |
| --- | --- |
| Email | Unread or flagged messages |
| Calendar | Events in the next 7 days, clashes |
| Smart Tasks | Overdue, due today, due within a week, high priority |
| Automation Studio | New results, suggested tasks, failed or switched-off automations |
| MCP | Tool requests waiting for approval, failures in the last day |
| WhatsApp | **Demo only.** Made-up chats you allowed on the WhatsApp screen |

## Categories

Chosen by code, never by the model: Security warning, Urgent, Action required, Follow-up,
Upcoming, Information.

A security warning means a message shows a common sign of a trick: replies going to another
address, a request for a password, money or a one-time code, or text aimed at an AI. It will
miss some tricks and can flag honest messages. Such items get no reply, task or calendar button.

## What you can do

- Filter by category and source, search in English or Chinese.
- Mark read or unread, snooze (1 hour, tomorrow 9am, a week), archive, dismiss, restore.
  These stay inside NOVA; the mailbox, calendar and tasks are not changed.
- **Reply…**, **Add task…** and **Add to calendar…** open the usual screen. Nothing is saved
  or sent until you confirm there.
- **Summarise with Qwen** when you want it. Security warnings are never given to the model.

A calendar button appears only when an email both invites you to something and gives one
clear date.

## Daily briefing

The Today screen has a Smart Inbox card. Asking for your "daily briefing" in chat, while
signed in, adds a line of counts. The notification is unchanged.

## What is stored

`data/inbox.json` holds only what you did with each item, under a scrambled identifier: no
names, subjects or text. Items are rebuilt from the sources each time, so nothing is
duplicated. A dismissed item comes back only if it becomes more important, for example a task
turning overdue. Records are dropped 60 days after an item disappears.

## Limits

- The list updates when you open or refresh it. There are no inbox notifications.
- Categories rely on keywords and dates, so an unusually worded request may show as Information.
- Qwen's summary can add or reword things. The items are the record.
- WhatsApp is demo only. No live account is connected.
