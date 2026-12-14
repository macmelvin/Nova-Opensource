# Installing NOVA

For Apple Silicon Macs with macOS 14 or newer. 8 GB of memory at least (16 GB
recommended) and 10 GB of free space.

## Install

1. Open `NOVA-<version>-arm64.dmg` and double-click **Install NOVA.command**. It closes a
   running NOVA, puts the new one in Applications and opens it. Data is kept. If it cannot,
   it says why and what to do, keeps the old NOVA, and notes it in
   `~/Library/Logs/NOVA-install.log`.
2. Follow **Setup & updates**: it checks your Mac, helps you get Ollama and the model,
   sets a passcode, and offers to copy earlier data, set up backup and start at login.

The customer edition has no installer script: quit NOVA and drag **NOVA** onto
**Applications**.

Click the Dock icon to open NOVA again. Quit it from the Dock to stop it.

**If NOVA asks for Apple's developer tools:** press Install and follow Apple's window.
They are free and include Python, which NOVA runs on.

**If macOS says it can't verify the developer** (when the DMG came from the internet or
another computer): NOVA is not signed with a paid Apple certificate. If you built it or
trust who gave it to you, Apple's way to allow it is System Settings › Privacy & Security
› **Open Anyway**. Never turn Gatekeeper off.

## Where things are

| | |
|---|---|
| The program | `/Applications/NOVA.app` |
| Your data, settings, logs, installed updates | `~/Library/Application Support/NOVA` |
| AI models | `~/.ollama` (managed by Ollama) |

## Bringing in data from the source-folder NOVA

In Setup, **Used NOVA before?**: quit the old NOVA, choose its folder, press Look, enter
its passcode, tick the box, then **Back up, check and copy**, and restart. The old folder
is only read. A checked copy is kept in `Application Support/NOVA/migration`, and
**Undo the copy** puts things back. This is offered only while the new NOVA is still empty.
Afterwards, use one or the other, not both: both would run the same automations.

The voice-input model is not copied. To use voice input, put `ggml-small-q5_1.bin` in
`~/Library/Application Support/NOVA/models` (see `tools/setup_voice.sh`).

## Updating

**Without an update key** (the default build): open the newer DMG and double-click
**Install NOVA.command**. Your data is not touched.

**With signed updates:** NOVA installs a `.novaupdate` file only if it was signed with
your key. In Setup › Updates, choose the folder it is in, **Check for updates**,
**Install**, **Restart**. If the new version fails to start, NOVA goes back to the
previous one by itself. You can also press **Go back**. NOVA never looks for updates
online.

## Removing

Turn off Start at login, quit NOVA, move NOVA.app to the Bin. Your data stays. To delete
it too, delete `~/Library/Application Support/NOVA` yourself.

## If something goes wrong

| Problem | What to do |
|---|---|
| "NOVA stopped unexpectedly" | Open it again. Details: `Application Support/NOVA/logs/app.log` |
| Port busy | Another NOVA is running (for example from Terminal). Quit it. |
| Model download stopped | Press Download again; it carries on. |
| Ollama "not running" | Press Start Ollama, or open the Ollama app. |
| An update misbehaves | Setup › Updates › Go back |
| Lost passcode | It can't be recovered. Restore a backup with your recovery key into a new installation. |

## Building it

Needs a Mac with Apple's Command Line Tools. Nothing is downloaded.

```
python3 tools/build_mac.py
```

Output: `build/NOVA.app` and `build/NOVA-<version>-arm64.dmg`.

To release a customer version with signed updates, see [RELEASING.md](RELEASING.md).

## Limits

- Some advanced actions still need a terminal: connecting real email or calendar
  accounts, adding MCP servers, remote access, and taking over scheduled work after a
  restore. The installed app does not yet offer them.
- The Mac needs Apple's Command Line Tools (or another Python 3.9+); Python is not
  bundled.
- Ollama is installed by you from its website; NOVA does not install it silently.
- Not tried on a second, clean Mac.

## Signing and notarisation

- The app is **ad-hoc signed**: free, detects damage, but does not say who made it.
- It is **not notarised**. Apple notarisation needs the Apple Developer Program, which is
  paid; it was not bought. So a downloaded copy needs "Open Anyway" once.
- Update signing is separate, uses your own free key, and is checked by NOVA itself.
- Windows: `packaging/windows/nova.iss` is a starting configuration, **not built or
  tested**. Unsigned Windows installers show a SmartScreen warning; certificates cost
  money.

## Licences

The app contains only NOVA's own code. It uses what you install separately: Ollama (MIT),
Qwen 3.5 (Apache 2.0), Python (PSF licence) from Apple's tools, optionally whisper.cpp
and the Whisper model (MIT). See [PLATFORMS.md](PLATFORMS.md#licences).
