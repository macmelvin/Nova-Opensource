# Protecting your existing data

Chats, tasks, memories and the AI Brain index are plain files in `data/`. Only the WhatsApp
vaults are encrypted by NOVA. **Nothing below has been run on your data.** It needs your
decision.

## Step 0: check FileVault (do this whatever else you choose)

System Settings → Privacy & Security → FileVault. If it is on, the files are already
encrypted whenever the Mac is shut down. NOVA's Settings screen shows the state.

## Step 1: an encrypted disk image (optional)

This keeps the data unreadable even while the Mac is on, whenever the image is ejected.

1. Stop NOVA (Ctrl+C).
2. See what would happen. This changes nothing:
   `tools/protect_data.sh`
3. Make the encrypted copy. macOS asks you to choose a password:
   `tools/protect_data.sh --copy`
4. Start NOVA on the copy: `NOVA_DATA_DIR=/Volumes/NovaData/data ./run.sh`
5. Check your chats, tasks, memory and documents are all there.

**To go back:** stop NOVA and start it with plain `./run.sh`. The original `data/` folder is
never changed. Anything added while using the copy stays only in the copy.

**Only after a week or so of using the copy,** and only if you decide to, remove the original
`data/` folder yourself. Until then the plain files still exist, so there is no extra
protection yet.

## Before you rely on it

- **Forgetting the password loses the data.** There is no reset. Keep it in a password manager.
- Time Machine backs up the image in its encrypted form. Any older backups still hold the
  plain files.
- Deleting files on an SSD does not securely wipe them; FileVault covers that.
- While the image is open, any program running as you can read it.
- Open it before starting NOVA. If it is not open, NOVA cannot save there.

## Tested

Rehearsed on made-up data: the copy matched file for file, the text could not be found
inside the ejected image, the original was left in place, and a second run refused to
overwrite the image.
