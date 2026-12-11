# Recovering NOVA

## What you need

- **Passcode:** opens NOVA on this computer. It cannot be reset.
- **Recovery key:** opens your backups. Written down when you set up Backup.

Without both, your data cannot be recovered by anyone.

## Restore a backup (new computer, or forgotten passcode)

1. If NOVA is already installed and you forgot the passcode: quit NOVA. In Finder choose
   Go › Go to Folder, enter `~/Library/Application Support`, and **rename** the `NOVA`
   folder to `NOVA old`. Don't delete it.
2. Open NOVA and set a new passcode.
3. Open **Backup**. Under Restore, choose your backup file, enter the recovery key and
   check it.
4. Press **Restore when NOVA restarts**, quit NOVA from the Dock, open it and sign in.

Automations, reminders and remote access come back switched off. Add your document
folders again.

## An update went wrong

NOVA goes back by itself if the new version won't start. Otherwise: **Setup & updates ›
Go back to the previous version**, then restart.

## NOVA won't open

Open it again. If it still fails, send support the file
`~/Library/Application Support/NOVA/logs/app.log` after reading it yourself.
