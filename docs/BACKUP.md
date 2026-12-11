# Backup and recovery (NOVA-020)

A backup is one encrypted file (`nova-backup-<date>-<id>.novabak`) in a folder you choose.
If that folder is inside OneDrive, OneDrive's own app uploads it. NOVA never talks to
OneDrive, and its live data never goes into that folder.

## Set it up

1. Open **Backup**, choose **Create recovery key**, save the key in a password manager (or
   on paper, away from this computer), then type its last group to confirm.
2. Choose a folder. Choose a schedule if you want one: daily or weekly.
3. Press **Back up now**.

**Without the recovery key a backup cannot be opened.** There is no reset. While this
computer works you can see the key again with your passcode.

## What is in a backup

| Always | Only if you tick it | Never |
|---|---|---|
| Chats, memory, tasks, notes (all workspaces), automations and their results and history, daily briefing time, inbox state, mail/calendar/MCP settings, health thresholds, the list of AI Brain folders | Original AI Brain documents (the types AI Brain reads; files over 50 MB, hidden files and links are skipped; 2 GB limit). Message drafts and WhatsApp demo data | Passcode, API keys, anything in the macOS Keychain, device identity, paired devices, remote-access certificate, the search index (rebuilt from your documents), AI models |

Anything that looks like a key or token typed into an MCP server's command line is
replaced with `REMOVED`. Text you typed yourself (a chat, a note) is backed up as it is,
including any secret in it; it is encrypted like the rest.

## Encryption

- A random 256-bit recovery key. Shown as 14 groups of letters with a checksum, so a typing
  mistake is reported as one.
- Each backup gets its own key derived from it. AES-256-CBC with HMAC-SHA256
  (encrypt-then-MAC), in 1 MB pieces, each tied to the file header, its position and
  whether it is the last. Changing, cutting, reordering or adding bytes is detected.
- Uses the system's own cipher: CommonCrypto on macOS, the OpenSSL library that ships with
  Python on Windows. No added packages.
- This computer keeps the recovery key only in a file locked with your passcode.
- Readable without the key: file size, date made, format number, a short key fingerprint.

## "Verified" and OneDrive

A backup is reported as successful only after NOVA has read the whole file back, decrypted
it and compared every item. It is written under a temporary name first, so an interrupted
backup never looks like a finished one.

"Verified" means saved **on this computer**. NOVA cannot see whether OneDrive has uploaded
it. Check onedrive.com, then press **I've seen it on onedrive.com** if you want that
recorded.

## Schedule, retention, failures

Scheduled backups run while NOVA is open, after you have signed in once since it started,
and only on the computer in charge of scheduled work. A missed time runs once when NOVA is
next able to. NOVA keeps the newest N backups (default 10) and deletes only older files it
made itself. A failure shows a macOS notification, appears on the Backup screen and in
System Health.

## Restore

1. On the NOVA computer (new or old), open **Backup** > **Restore**.
2. Give the file and the recovery key, press **Check backup**. It is unpacked to one side;
   nothing changes.
3. Press **Restore when NOVA restarts**, then quit NOVA and start it again.

A new computer needs a passcode first (`python3 -m nova.auth`); the passcode there does
not have to match the old one.

After a restore, so that two computers never do the same work twice:

- the computer has a **new identity** and runs no reminders or automations until you claim
  it: `python3 -m nova.device claim --old-device-gone` (only if the old one really is off);
- every automation is off, the daily briefing is off, remote access is off and no device
  is paired;
- MCP servers must be approved again; email sending and calendar changes are off;
- passwords and API keys must be entered again;
- original documents appear in a folder named `NOVA restored documents …` next to NOVA's
  data. Add it in AI Brain;
- choose your backup folder again.

**Undo the restore** (then restart) brings back what was there before. Your previous data
is kept in `data/restore/previous/`; NOVA does not delete it.

## Limits

- Tested on macOS only. The Windows cipher path was checked on macOS against OpenSSL (a
  file written by one library reads with the other); nothing has run on Windows.
- Tested with a folder named like a OneDrive folder, not with your real OneDrive.
- Each backup is a full copy, not just the changes.
- The old computer keeps working: a restore cannot switch it off.
- Checking or restoring briefly writes decrypted data into NOVA's own private data folder
  (the same place your chats already live), never into the backup folder.
- No one-click installer yet.

## Cost

On an M3 MacBook Air with made-up data: 3 MB of chats backs up and verifies in under
0.1 s; 108 MB including documents takes 2.7 s and makes a 60 MB file; peak memory about
80 MB while doing it. No AI model is used.
