# NOVA customer edition (0.30.0)

Not yet for real customers: see the blockers in [RELEASE-READINESS.md](RELEASE-READINESS.md).

## What differs

- Nothing works until the customer sets a passcode.
- Stored data is always encrypted and this cannot be turned off.
- No WhatsApp and no remote access.
- Each installation makes its own keys. Nobody else, including you, can open a customer's
  data or backups. A lost passcode and lost recovery key mean the data is gone.

## Customer setup

1. Open the installer, drag NOVA to Applications, open it. macOS warns because the app is
   not notarised.
2. In Setup: check the computer, download the model, set a passcode.
3. Set up Backup: choose a folder, write down the recovery key.
4. Press Start using NOVA.

Needs an Apple Silicon Mac, macOS 14 or newer, Ollama, and Apple's Command Line Tools
(for Python).

## Updates (your side)

Once only, make your signing key and keep it off GitHub:

    python3 tools/make_update.py new-key ~/nova-signing-key

Build the customer installer with its public half:

    python3 tools/build_mac.py --customer --update-key ~/nova-signing-key/nova-update-public.json

For each new version, make an update file and hand it over privately:

    python3 tools/make_update.py build ~/nova-signing-key/nova-update-private.pem VERSION OUTPUT_FOLDER

The customer puts it in a folder, and in Setup › Updates chooses that folder. NOVA only
accepts files signed with your key, refuses older versions, makes a backup first (or asks),
and goes back by itself if the new version fails to start. There is no update server and no
GitHub sign-in on the customer's computer.

See also [PRIVACY.md](PRIVACY.md) and [SUPPORT.md](SUPPORT.md). `python3 tools/e2e_distribution.py`
installs from a disk image and checks updates, rollback and isolation (23 of 23 on this Mac).

## Not done

No in-app passcode change; no online update download; not tried on a second computer.

## Test results

| Check | Result |
|---|---|
| Unit tests | 545 of 545 |
| Installed app, signed update and rollback | 39 of 39 |
| Customer app: first run, encryption, restart | 9 of 9 |
| Background service simulation | 29 of 29 |
| Basic chat with the model | 11 of 11 |

First-run failures: the app test (36 of 39) found that installing an update twice before
restarting lost the version to roll back to; fixed, with a test. The service simulation
(27 of 29) still installed without choosing a backup, which is now refused by design; the
test was updated. The model security evaluations were not repeated: no prompt or filter
changed.
