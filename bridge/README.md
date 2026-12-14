# NOVA's WhatsApp bridge (Personal edition only)

A copy of https://github.com/lharries/whatsapp-mcp `whatsapp-bridge` (MIT, see LICENSE), changed for NOVA:

- listens on 127.0.0.1 only, on the port NOVA gives it (never 8080);
- refuses web-page requests, and requires NOVA's per-run token;
- reports pairing progress and the QR code to NOVA through two private files;
- optional phone-number linking.

It is compiled into the app by `tools/build_mac.py`. NOVA discards its output, which contains message text.
