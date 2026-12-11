# Third-party notices

The NOVA installer contains only NOVA's own code. It bundles no third-party libraries,
fonts, models or programs. NOVA works with the following, which you install separately
under their own licences.

| Component | Used for | Licence | Source |
|---|---|---|---|
| Ollama | Runs the AI model | MIT | https://github.com/ollama/ollama |
| Qwen 3.5 (4B, 9B) | The AI model | Apache 2.0 | https://ollama.com/library/qwen3.5 |
| Python | Runs NOVA | PSF License | https://www.python.org |
| whisper.cpp (optional) | Voice input | MIT | https://github.com/ggml-org/whisper.cpp |
| Whisper model weights (optional) | Voice input | MIT | https://github.com/openai/whisper |
| OpenSSL (Windows) | Encryption | Apache 2.0 | https://www.openssl.org |

Parts of macOS and Windows that NOVA calls (Keychain, CommonCrypto, Credential Manager,
system voices) are covered by the operating system's licence. Web search, if you use it,
sends queries to Wikipedia or, with your own key, Tavily, under their terms.

Qwen, Ollama, Whisper and other names belong to their owners. NOVA is not endorsed by them.
If a future installer bundles any of these, it must include their full licence texts.
