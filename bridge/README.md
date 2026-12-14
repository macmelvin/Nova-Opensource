# NOVA's WhatsApp bridge (Personal edition only)

A copy of https://github.com/lharries/whatsapp-mcp `whatsapp-bridge` (MIT, see LICENSE), changed for NOVA:

- listens on 127.0.0.1 only, on the port NOVA gives it (never 8080);
- refuses web-page requests, and requires NOVA's per-run token;
- reports pairing progress and the QR code to NOVA through two private files;
- optional phone-number linking.

It is compiled into the app by `tools/build_mac.py`. NOVA discards its output, which contains message text.

## Licences and source for the bridge program

- NOVA's changes and the upstream code: MIT, see `LICENSE`.
- **libsignal** (`go.mau.fi/libsignal`) is **GPL 3.0**. The program as a whole is therefore
  distributed under GPL 3.0. Licence text: `COPYING-GPL-3.0`.
- **Complete source:** this folder, including `vendor/`, holds every Go module the program is built
  from (`go mod vendor`, versions locked in `go.mod` and `go.sum`). Anyone who gets a compiled copy
  can build the same program from here.
- NOVA itself (the rest of the app) is a separate program that starts this one. It is not part of
  this program.

To rebuild from source: install Go 1.26 or newer, then in this folder run
`go build -mod=vendor -o nova-whatsapp-bridge .`
