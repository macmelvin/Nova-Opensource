# Hosting NOVA on a Mac mini

**Status: prepared and simulated on a MacBook Air. Never run on any Mac mini.** Nothing
below should be done on a computer that runs other services without its owner's go-ahead.

NOVA stays separate from everything else on the host:

| | NOVA's | Change with |
|---|---|---|
| Program | `/Applications/NOVA.app` | |
| Data, logs, backups settings | `~/Library/Application Support/NOVA` | `NOVA_HOME` |
| Service name | `local.nova.service` | `NOVA_SERVICE_LABEL` |
| Web port (this Mac only) | 8830 | `--port` |
| Its own model server | 11435 | `--ollama-port` |
| Remote access (off) | 8843 | `nova.remote enable --port` |
| Keychain entries | `nova-mail`, `nova-mcp` | |

For stronger separation, give NOVA its own macOS user account. It then cannot read the
other services' files. (Not tested.)

## Requirements

Apple Silicon, macOS 14+, Python 3.9+ (Apple's Command Line Tools), Ollama, 10 GB free
disk. Memory: Qwen 4B uses about 4.3 GB while loaded; NOVA itself under 0.1 GB. It leaves
memory 2 minutes after the last reply. On a 16 GB machine use 4B only; do not use 9B
beside other services.

## 1. Check the machine (read-only)

Copy `tools/assess_host.py` to the host and run:

```
python3 assess_host.py
```

It only reads system information and prints a verdict. It writes and changes nothing.
Stop here if it lists blockers.

## 2. Install

1. Install NOVA.app from the DMG ([INSTALL.md](INSTALL.md)). Install Ollama.
2. Open NOVA once, finish Setup (passcode, model, backup), then **quit it**. Leave "Start
   at login" off: the service replaces it.
3. In Terminal:

```
cd /Applications/NOVA.app/Contents/Resources/app
python3 -B -m nova.service install
python3 -B -m nova.service start
```

Run every `nova` command from that folder, with `-B` so nothing is written inside the app,
and with `NOVA_HOME="$HOME/Library/Application Support/NOVA"` in front for `nova.device`
and `nova.remote`.

## 3. Verify

```
python3 -B -m nova.service status
```

Expect "running", answering "yes", model server "up". Then open
`http://127.0.0.1:8830/`, sign in, ask one question, and look at System Health. Restart
the Mac once and check again. Watch memory pressure while the other services are at their
busiest.

## What happens when…

| Event | Result |
|---|---|
| NOVA crashes | Restarted in seconds; slower if it keeps failing (up to every 5 min) |
| NOVA freezes | Noticed after about 3 checks (about 2 min), then restarted |
| Model server dies | Restarted; you stay signed in |
| Port taken | NOVA waits and says so; the other program is left alone |
| Memory pressure critical | Scheduled AI work is postponed; reminders continue |
| Model busy | A second question is refused with "still answering" |
| NOVA restarts | **Locked.** Automations and backups wait for your passcode. With encryption on, reminders wait too; without it they continue |
| Power cut, FileVault on | Nothing runs until someone logs in at the Mac |
| An update will not start | The previous version is started automatically |

## Unlocking after a restart

No passcode or key is stored, so someone has to sign in once. On the host, open NOVA. Or
from another device, if you turned remote access on ([REMOTE.md](REMOTE.md)). Do not
work around this with a saved passcode or a script.

## Only one NOVA runs scheduled work

If another computer ran your automations until now, hand over first
(`nova.device release` there, `nova.device claim` here — see [REMOTE.md](REMOTE.md)).
Restoring a backup onto the host does not make it run anything until you claim it.

## Remote access

Off unless you turn it on. It needs a passcode, host mode, FileVault and a private
network address, is HTTPS only, and needs each device paired. Never forward a router
port to it. It has not been tried between two real computers.

## Backups and rollback

- Set a daily encrypted backup in Settings, to a folder that leaves the machine (such as
  OneDrive). Keep the recovery key elsewhere. Backups run only while NOVA is unlocked.
- Restore: Backup screen › check, apply, restart. It can be undone.
- A bad update: Setup › Updates › Go back. Automatic if it fails to start.
- Back out of hosting entirely: uninstall below; your data stays.

## Maintenance

Weekly: `status`, System Health, and that last night's backup exists. Monthly: try a
restore check. Logs are in `Application Support/NOVA/logs` and are capped at about 5 MB
each. To update the app: `stop`, replace NOVA.app, `start`. Stop the service before
opening NOVA.app by hand, or the two compete for the port.

## Uninstall

```
cd /Applications/NOVA.app/Contents/Resources/app
python3 -B -m nova.service uninstall
```

Then move NOVA.app to the Bin. Data stays until you delete
`~/Library/Application Support/NOVA` yourself.

## What was simulated, and what was not

`python3 tools/e2e_deploy.py --launchd` on a MacBook Air (M3, 16 GB), test ports,
temporary folder, made-up data: 32/32.

Not verified: any Mac mini; running beside BCOS or its load; a reboot or power cut; days
of continuous running; remote access from a second device; a separate user account.

## Upgrading (0.34.0)
- Quit NOVA, open the DMG, run `Install NOVA.command`. Data in Application Support is kept.
- WhatsApp needs no Go or Terminal: the bridge is inside the app. NOVA picks a free local port, never 8080, and
  only manages bridges in its own folders, so another system's bridge or ports are not touched.
- Voice needs Homebrew once, then **Setup & updates › Voice input › Install voice programs**.
