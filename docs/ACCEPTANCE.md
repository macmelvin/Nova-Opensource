# Acceptance checklist, NOVA 0.31.0 (NOVA-031), 2026-12-11

**Not stable and not production-ready.** Tested on one Apple Silicon Mac with made-up data.

## Verified

| Check | Result |
|---|---|
| Clean install from the disk image | Pass |
| Stored data encrypted, including during and after a restore | Pass (restore gap found and fixed in this version) |
| Backup, wrong key refused, restore on a new installation | Pass |
| Update signed by someone else refused; signed update installs | Pass |
| Rollback keeps data | Pass |
| Two installations can't read each other's data | Pass |
| Owner release commands with a passphrase-protected test key | Pass |
| Installer holds no keys, tokens, home paths or owner name/email (83 files) | Pass |
| Distribution test / unit tests / final installer start-up | 23 of 23 / 549 of 549 / 9 of 9 |

Model behaviour was not re-tested; see [RELEASE-READINESS.md](RELEASE-READINESS.md).

## Readiness

### Supervised personal use: acceptable, with conditions
- [ ] Back up first, then turn on encryption (existing data is not converted by itself)
- [ ] Turn on FileVault
- [ ] Write down the recovery key and try one restore
- [ ] Approve the memories you want used
- [ ] Check drafts, web figures and any request for money yourself
- [ ] Leave remote access and WhatsApp off

### Mac mini: not ready
- [ ] Your separate approval
- [ ] Run `tools/assess_host.py` there (read-only)
- [ ] Real reboot, power cut and several days' running
- [ ] Decide who signs in after a restart

### Customers: not ready
- [x] Ownership confirmed, Apache 2.0 approved, holder Bricks2Clicks-Consulting (LICENSE added)
- [ ] Make your signing key ([RELEASING.md](RELEASING.md))
- [ ] Apple notarisation (paid; without it customers must override a macOS warning)
- [ ] Install on a second, clean Mac, including Ollama and the model download
- [ ] Independent security review
- [ ] Legal review of [PRIVACY.md](PRIVACY.md) and support terms
- [ ] Accept, or fix, that the model can be misled and scam detection is weak

### Windows: not ready
Never run on Windows. See [PLATFORMS.md](PLATFORMS.md).

## Customer documents
[Install](INSTALL.md) · [Recovery](RECOVERY.md) · [Help](SUPPORT.md) · [Privacy](PRIVACY.md)
