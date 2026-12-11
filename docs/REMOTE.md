# Multiple devices and remote access

Remote access is **off** until you turn it on in a terminal. Nothing here changes how
NOVA works on one computer.

## Three ways to run

| Mode | Meaning |
|---|---|
| Standalone (default) | NOVA and Qwen on this computer, for this computer only |
| Host | A computer that stays on; may serve your other devices |
| Client | A device that uses NOVA but never runs scheduled work |

A phone or second computer needs no installation: it uses a web browser.

```
python3 -m nova.device                      # this installation
python3 -m nova.device name "Study Mac"
python3 -m nova.device mode host
```

## Who runs automations

Exactly one installation runs reminders, the daily briefing and scheduled automations.

- Each installation has its own ID in `data/device.json`.
- A data folder copied or restored onto another computer gets a new ID and runs nothing.
- A second NOVA window on the same data folder runs nothing while the first is open.

To move the job to another computer:

```
python3 -m nova.device release --to OTHER_ID     # on the old computer: stops it there first
python3 -m nova.device claim CODE                # on the new one, with the code it printed
```

Between the two steps nobody runs anything, so nothing runs twice. Runs that fell due
before the handover are not repeated. Switch each automation on again on the new computer.
If the old computer is lost: `python3 -m nova.device claim --old-device-gone`.

The handover code prevents mistakes; it is not proof. The two computers never talk to
each other and no data is synchronised.

## Turning remote access on

Needs all of: a passcode, host mode, FileVault on, data readable only by you, and a
private network address (home network or private VPN such as Tailscale). Public
addresses and `0.0.0.0` are refused. Do not forward a router port to it.

```
python3 -m nova.device mode host
python3 -m nova.remote enable --address 192.168.1.20     # type ENABLE, then your passcode
./run.sh                                                 # restart NOVA
python3 -m nova.remote pair                              # one-time code, 10 minutes
```

On the other device open `https://192.168.1.20:8843/` and enter the code, then your
passcode.

The certificate is made on your computer, so the browser warns you the first time. Check
that the fingerprint it shows matches the one printed when you enabled remote access. It
is restricted to that one address, so trusting it cannot be used to fake other websites.
It lasts 825 days. A new address means a new certificate and pairing again.

## Protection

- HTTPS only (TLS 1.2 or later). The ordinary `http://127.0.0.1:8830` stays local.
- Two things are needed: a paired device **and** your passcode.
- Pairing codes work once, expire in 10 minutes and allow 5 tries. Wrong passcodes are
  slowed down.
- A sign-in works only from the device that made it, and ends after 1 idle hour.
  Background refreshes don't count as use. Pairing lasts 90 days.
- Remove a device in **Settings**, or `python3 -m nova.remote revoke ID` (or `all`).
  It is shut out at once. `python3 -m nova.remote disable` closes everything.

## What a paired device can do

Chat (with your documents), tasks, memory, conversations, and read calendar, email,
Smart Inbox, automation results, notes and System Health.

Only on the NOVA computer: adding folders, saving notes, changing or running
automations, MCP tools, sending email, changing the calendar, web search, voice,
WhatsApp, and all device and security settings.

## After a restart

`python3 -m nova.device autostart` shows how to have macOS start NOVA when you log in.
NOVA never installs this itself. No passcode or key is stored, so:

- NOVA comes back locked; paired devices stay paired and need the passcode.
- Reminders and the daily briefing resume at once.
- Scheduled automations wait until you sign in once, which you can do remotely.
- With FileVault on, someone must first log in to the Mac after a reboot.

## Later: Windows, backup, installer

Everything that belongs to one computer is `data/device.json`, `data/remote/` and
`data/scheduler.lock`. A future backup should leave them out; if restored anyway they
are ignored. The scheduler lock already has a Windows version (untested). Windows still
needs its own encryption, notifications, disk-encryption check and certificate tool. An
installer would run the same terminal steps.

## Limits

- Tested only on one MacBook Air, over its own loopback address. Not yet tried from a
  real second device or over a real network.
- Anyone on your network can see the pairing page while remote access is on.
- No protection against someone flooding the port.
- Data on the host is protected by FileVault and file permissions, not encrypted by NOVA
  (except what was already encrypted).
- If the host's network address changes, remote access stops until you enable it again.
