# System Health

The **System Health** screen shows whether this computer, the local model and each part
of NOVA are working. It is worked out by ordinary code; the model is not involved.

## What it shows

- **Computer:** model, processor use, memory, memory pressure, swap, disk space.
- **NOVA:** version, how long it has been running, memory it uses.
- **AI model:** whether Ollama answers, the selected model (4B by default, 9B optional),
  installed and loaded models, reply time and speed over the last 20 replies.
- **Services:** model, tasks, reminders, automations, AI Brain, MCP, email, calendar,
  Smart Inbox, WhatsApp, web search, voice, passcode lock.
- **Automation runs:** recent history, including failed, missed and interrupted runs.

## States

| State | Meaning |
|---|---|
| Operational | Working |
| Degraded | Partly working, or something needs your attention |
| Unavailable | Not working |
| Demo only | Made-up data; nothing real is connected |
| Not set up | Nothing to check yet |
| Not tested yet | Set up, but NOVA has not contacted it |

## Checking costs and what it never does

- Checks happen only while the screen is open and visible, once a minute, or when you
  press **Refresh**. Results are reused for 5 seconds.
- Looking at the screen never runs the model and never reads calendar or email.
  **Test model** and **Test connections** do so once, only when pressed.
- The timed check never renews your sign-in, so NOVA still locks after 8 hours.
- Nothing is restarted, repaired or changed. Each warning says what you can do.

## Warning limits

Open **Warning limits** to change when you are warned: free disk space (15 GB), swap in
use (4 GB), processor use (90%), typical reply time (20 seconds). Saved in
`data/health.json`.

## Diagnostic report

**Diagnostic report…** shows plain text, with a download link. It is built from a fixed
list: versions, numbers, states and warning codes. It contains no names, file paths,
error messages, messages, documents, passwords or keys. Nothing is sent anywhere.

## Other systems

Readings come from one class per operating system in `nova/sysmon.py`. macOS is
implemented. Elsewhere only disk space, processor count and basic system details are
reported, and the rest shows as unknown. Supporting Windows means adding one subclass.

## Limits

- Processor use is a snapshot and can jump while the model is answering.
- "Ollama's memory" counts its processes only; memory the model holds on the graphics
  processor is shown separately under "In memory now".
- Reply timings reset when NOVA restarts.
- Real email and calendar show "Not tested yet" until you test them, and the result is
  as old as the last test.
- Web search is never tested, so that nothing is sent without your approval.
- The scheduler and reminder checks run only while NOVA is running; NOVA cannot report
  on itself when it is closed.
