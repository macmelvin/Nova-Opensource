# macOS and Windows (NOVA-021)

One codebase. Differences between systems live in `nova/platforms.py` (paths, programs,
notifications, folder picker, what is unavailable), `nova/sysmon.py` (readings),
`nova/wincred.py` (Windows passwords) and `nova/aes.py` (encryption library).

`python3 -m nova.platforms` lists what is unavailable on the computer it runs on.
Settings in the app shows the same list.

## Status by processor

| | Status |
|---|---|
| Mac, Apple Silicon | **Tested** (M3, 16 GB, macOS 15). |
| Mac, Intel | Not tested. Ollama supports it on the processor only, so replies will be much slower. |
| Windows x64 | **Written, not tested on Windows.** Ollama publishes an x64 build. |
| Windows on ARM | **Written, not tested.** Ollama publishes an ARM64 build; Python and its encryption library on ARM still need checking. |

Linux is not a target.

## Hardware

| | Minimum (estimate) | Recommended |
|---|---|---|
| System | macOS 14, or Windows 10 22H2 (Ollama's requirements) | Current macOS or Windows 11 |
| Memory, Qwen 4B (default) | 8 GB | 16 GB |
| Memory, Qwen 9B (optional) | 16 GB | 24 GB or more |
| Free disk | 10 GB (4B model is 4.0 GB, voice model 0.2 GB) | 25 GB (adds the 7.6 GB 9B model and backups) |
| Processor | 64-bit | Apple M-series, or a PC with a supported graphics card |
| Python | 3.9 or newer | |

Only the 16 GB Apple M3 was measured. The other figures are estimates.

## Features

| Feature | macOS | Windows (untested) |
|---|---|---|
| Chat, tasks, memory, notes, documents search, automations | Yes | Yes |
| PDF documents | Yes | No: skipped. Word, Excel, PowerPoint, text work |
| Data location | `data/` in the NOVA folder | `%LOCALAPPDATA%\NOVA\data`, restricted to your account |
| Passwords and keys | Keychain | Windows Credential Manager |
| Spoken replies | `say` | Built-in Windows voices (Chinese needs the Windows Chinese voice) |
| Voice input | whisper.cpp via `tools/setup_voice.sh` | Manual: provide `whisper-cli.exe` (`NOVA_WHISPER_BIN`) and the model (`NOVA_WHISPER_MODEL`) |
| Notifications | Yes | Tray balloon |
| Start at login | LaunchAgent instructions | Task Scheduler instructions |
| Demo calendar | Yes | Yes |
| Real calendar | Apple Calendar | No |
| Real email | Needs FileVault | No: disk encryption can't be confirmed yet |
| Added MCP servers | Sandboxed | No: no sandbox, so only the built-in demo runs |
| System Health | Full | Memory and disk; processor, swap and process sizes show as unknown |
| Encrypted backup and restore | Yes | Yes |
| OneDrive folder detection | By folder name | By Windows' OneDrive settings and folder name |
| Remote access | Yes (off by default) | No |

Where something is unavailable NOVA refuses and says why. It never runs a weaker version.

## Backups between systems

The backup file format is the same everywhere. Verified on a Mac: files written with
Apple's encryption library open with OpenSSL (what Windows uses) and the reverse.
`tests/fixtures/portable-v1.novabak` is a made-up backup with a published key that any
system must open. Mac file names that Windows forbids are renamed on restore. Very long
document paths may fail to restore on Windows.

## Trying it on Windows

Not verified. When a Windows computer is available:

1. Install Python 3 and [Ollama](https://ollama.com/download), then `ollama pull qwen3.5:4b`.
2. In the NOVA folder: `py -3 -X utf8 -m nova.auth` to set a passcode, then `run.cmd`.
3. `py -3 -X utf8 -m unittest discover -s tests -t .` (some tests expect macOS and may fail;
   record them).
4. Check by hand: the data folder's permissions; a chat; a notification; the folder
   picker; a spoken reply; saving and reading a password; a backup, then restoring the
   Mac sample and a real Mac backup of made-up data; start at login.

Do not describe Windows as supported until these pass.

## Licences

NOVA adds **no third-party packages**. What it uses, all free:

| Component | Licence | How it arrives |
|---|---|---|
| Ollama | MIT | You install it |
| Qwen 3.5 4B and 9B | Apache 2.0 (checked with `ollama show --license`) | `ollama pull` |
| whisper.cpp | MIT | Optional, for voice input |
| Whisper model weights | MIT | Optional, `tools/setup_voice.sh` |
| Python | PSF licence | System or you install it |
| OpenSSL (Windows encryption) | Apache 2.0 (3.x) | Comes with Python |
| Keychain, CommonCrypto, Credential Manager, PowerShell, system voices | Part of macOS or Windows | |

Web search can optionally use a Tavily key you create yourself (free tier); it is a
service, not a bundled component. An installer that bundles any of these must include
their licence texts.

## Installers (NOVA-022)

- Mac: an app and DMG, with data kept apart in Application Support. See
  [INSTALL.md](INSTALL.md).
- Windows: `packaging/windows/nova.iss` builds a standard or customer edition and warns if
  Python is missing. Not built or tested.

## Windows release blockers (NOVA-029)

No Windows computer was available, so none of these are verified:

1. Build the installer and run it on a clean Windows 10 and 11 account.
2. Run the test suite there and fix what fails.
3. Check the data folder's permissions, Credential Manager, and encryption through OpenSSL.
4. In-app updates do not work on Windows: nothing there loads an installed update.
5. No code signing, so SmartScreen will warn.
6. No sandbox for added tool servers, no PDF reading, no remote access.
- Python is not bundled and Ollama is only detected, with a link to get it. Signing is
  free ad-hoc signing; paid certificates were not bought.
