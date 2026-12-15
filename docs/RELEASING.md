# Releasing NOVA (owner)

All of this happens on your Mac. Nothing is uploaded.

## Once: make your signing key

    cd path/to/nova-opensource
    python3 tools/release.py key

Choose a long passphrase when asked (it asks a few times). Then:

- Save the passphrase in your password manager.
- Copy the folder `~/nova-signing-key` to a USB stick kept somewhere safe.
- Never email it, put it in OneDrive or add it to Git.

Anyone with the key and passphrase can make updates your customers' NOVA will accept.
If you lose them, existing customers can't be updated in-app: they install a new
installer over the old one (their data stays).

## Each release

1. Change the version number in `nova/__init__.py` (it must go up).
2. Run `python3 tools/release.py build` and enter your passphrase.
3. It writes `build/release-VERSION/` with the installer, the update file and
   `SHA256SUMS`, and stops if anything private is found inside.
4. New customers get the `.dmg`. Existing customers get the `.novaupdate` file.
5. Send the checksum separately from the file.

A change to `packaging/mac/NOVA.swift` or `nova/boot.py` needs the new `.dmg`; an update
file only replaces the program.

Do not give NOVA to anyone yet: see [ACCEPTANCE.md](ACCEPTANCE.md).

## Monthly licence codes (Personal edition)

The Personal installer checks a licence code each time it runs. It is switched on only when the build includes
the public update key, and the same key signs the codes. Keep the private key safe: anyone with it can make codes.

**Once: make the key** (you will be asked for a passphrase; run this yourself in Terminal):

    python3 tools/make_update.py new-key ~/nova-signing-key

**Your own copy: a code that never ends** (paste it into the licence screen once):

    python3 tools/make_licence.py ~/nova-signing-key/nova-update-private.pem "Your name" lifetime

**A customer: a code that works up to and including a day** (give it to them before that day):

    python3 tools/make_licence.py ~/nova-signing-key/nova-update-private.pem "Customer reference" 2027-01-31

**Building the Personal installer with the check on** (includes the public key, so it is enforced):

    python3 tools/build_mac.py --update-key ~/nova-signing-key/nova-update-public.json

Without `--update-key` the installer has no licence check and refuses updates.

## Automatic monthly codes (GitHub Pages)

Each customer gets one customer ID, once. The Personal copy then checks, about once a day while its code is
missing or ended, for a file at `licences/<customer ID>.txt` on the GitHub Pages site. It sends only that
customer ID in the address (GitHub sees the address and the customer's IP), and keeps a file only if it is signed
by your key and not expired.

**Warning: every published file is public.** Anyone who guesses or finds a customer ID can read that code until it
ends. Publish only codes you are happy for others to see.

**Once: turn on GitHub Pages for a folder only.** On GitHub: Settings → Pages → *Deploy from a branch* → branch
`gh-pages`, folder `/ (root)`. Keep the `gh-pages` branch to just the `licences` folder (never copy `docs/` or
the source there).

**For a new customer:**

    python3 tools/publish_licence.py new-id

Give the printed ID to the customer, once. They type it into the licence screen's *Customer ID* box.

**Each month, for each customer:**

    python3 tools/publish_licence.py ~/nova-signing-key/nova-update-private.pem CUSTOMER_ID "Customer reference" 2027-01-31 build/publish

Then copy `build/publish/licences/` into the `gh-pages` branch and push it (only you should do this).
