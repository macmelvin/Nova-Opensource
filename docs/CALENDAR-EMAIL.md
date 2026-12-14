# Calendar and email (NOVA-013)

Until you connect something, both tabs show **made-up demo data**. No real account has been
connected or read during development.

## Connector choice

Checked on 11 December 2026. Provider rules change; recheck before relying on them.

| Option | Needs | Cost | Decision |
|---|---|---|---|
| **IMAP + SMTP** (Gmail, iCloud, Yahoo, most hosts) | An app password. Gmail needs 2-Step Verification; a Workspace admin can block it | Free; open standard, Python standard library | **Chosen for email** |
| **Apple Calendar** (EventKit) | macOS permission. Covers iCloud, Google and Exchange calendars already added to the Mac | Free; part of macOS | **Chosen for calendar** |
| Apple Mail (scripting) | Mail app set up, automation permission | Free | Not chosen: scripting is slow to search and depends on the app |
| Gmail API / Google Calendar API | A Google Cloud project and OAuth. Reading mail is a "restricted" scope with verification and security-assessment rules; apps left in testing sign in again every 7 days ([Google](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification)) | No fee to use; verification is a heavy process | Not now |
| Outlook / Microsoft 365 (Graph) | Microsoft app registration and OAuth. Password and app-password sign-in over IMAP has been switched off | No fee for this use | Not now; Outlook calendars still work through Apple Calendar |

No third-party code or paid service was added.

## What it does

- **Calendar:** today and the next 14 days, search (90 days back, a year ahead), location and
  notes, clash detection, add / edit / cancel with a confirmation that shows the exact change.
- **Email:** inbox (latest 40 per account), search within those, unread and important
  summaries by Qwen, suggested replies you can edit, sending with confirmation, and task
  suggestions that are saved only if you press Save task.
- **Today:** appointments, clashes, coming up, important unread email, beside your tasks.

"Important" means you flagged it, or the subject says it is urgent. Times, counts and clashes
are worked out in code, not by Qwen. All times are Singapore time.

## Safeguards

- Needs a NOVA passcode and an unlocked session, demo included.
- Connecting a real account also needs FileVault on, and is done only in a terminal.
- Real connections start **read-only**. Sending and calendar changes are separate permissions,
  also given only in a terminal.
- App passwords are kept in the macOS Keychain.
- Email and events are not saved by NOVA. Drafts are encrypted, one file per account.
- An approval covers one exact change, or one sender, recipient list, subject and message.
  It works once and expires in five minutes. A send with an unclear result is never retried.
- Events with guests can't be changed from NOVA, so nobody is emailed by surprise.
- Email and event text is treated as untrusted: sentences aimed at an AI are removed before
  Qwen sees them, HTML is reduced to text, and links are not clickable. This filter is pattern
  based and will not catch every wording; the confirmations are what prevent actions.

## Connecting real accounts (your decision, NOVA-032)

In NOVA: **Setup & updates › Email and calendar**. No Terminal needed.

1. Turn on FileVault and set your NOVA passcode first (NOVA says so if either is missing).
2. **Email:** type the address and an *app password* (not your normal one; the card says how
   for Gmail and iCloud), then your NOVA passcode. NOVA signs in once to check it. It starts
   **read only**; the password goes to the Keychain.
3. **Calendar:** press Connect Apple Calendar and allow the macOS prompt. Read only to start.
4. Sending email and changing events are separate buttons with a tick box and the passcode.
   **Make everything read only** and **Disconnect** need no passcode, since they only reduce access.

Every connect or widen asks for the passcode again, works only from this computer, and takes
effect at once. The Terminal route (`python3 -m nova.connect`) still works. Outlook.com and
Microsoft 365 mail aren't supported; their calendars work through Apple Calendar. For Outlook mail,
turn on forwarding to Gmail (Outlook.com Settings › Mail › Forwarding and IMAP) and connect Gmail.

Tested with made-up servers and a made-up calendar (12 tests). **No real account has been
connected by NOVA's developers.** Your first real connection is the first real test: connect
read only and compare with your own apps.

## Not yet verified or built

- **Never run against a real mail server or your real calendar.** IMAP, SMTP and the calendar
  adapter are tested with stand-ins; the calendar script compiles and loads. Connect read-only
  first and compare with your own apps.
- macOS shows the calendar permission request under the Terminal app.
- No attachments, folders other than the inbox, reply-all, invitations, or editing of all-day
  or whole repeating series. Sent mail may not appear in the Sent folder on some providers.
- Qwen's wording needs reading: a draft once offered an update "on Monday" because the sender
  had mentioned Monday.
- Smart Inbox is NOVA-014.

## Screenshots (demo data)

![Today](screenshots/calendar-email/1-today.jpg)
![Calendar](screenshots/calendar-email/2-calendar.jpg)
![Confirm event](screenshots/calendar-email/3-confirm-event.jpg)
![Confirm email](screenshots/calendar-email/4-confirm-email.jpg)
![Email](screenshots/calendar-email/5-email-light.jpg)

## Google Calendar (read only)

Setup & updates › Email and calendar › Use Google Calendar. It uses the Google client you saved for Google Tasks;
turn on the Google Calendar API in that project once. NOVA asks only for `calendar.readonly`, keeps the sign-in
encrypted, and sends nothing but the date range to Google. Repeating events are not listed.
