# NOVA-007: Web search with citations, 2026-12-11

## Using it
- Say `Search the web for …` / `上网查一下…`, or tick **Search the web**.
- NOVA shows the exact text it will send. Edit it, then press **Search** or **Cancel**.
- The answer is labelled **From the web** and lists clickable sources with titles and dates.

Other answers are labelled too: *From your documents*, *Qwen's own knowledge + your saved
memory*, or *Qwen's own knowledge, not checked online*.

With Wikipedia the switch reads **Search Wikipedia (encyclopaedia)**: it is not a search of the
whole web. Later safeguards are described in [SECURITY.md](SECURITY.md).

## Providers
Checked against official pages on 11 December 2026.

| Provider | Cost and limits | Terms and privacy | Decision |
|---|---|---|---|
| **Wikipedia API** | Free, no account. [Rate limits](https://www.mediawiki.org/wiki/Wikimedia_APIs/Rate_limits): about 10 requests a minute unidentified, 200 with a compliant User-Agent | Content CC BY-SA. [User-Agent policy](https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy) asks for contact details; NOVA sends a generic name | **Backup**, and the default in Customer builds |
| **Tavily** | [1,000 free searches a month, no card](https://docs.tavily.com/documentation/api-credits), [100 a minute](https://docs.tavily.com/documentation/rate-limits). Account and key needed | [Privacy policy](https://www.tavily.com/privacy): stores queries, may use them to improve the service, may pass them to other search indexes | **Optional** |
| Brave Search API | [$5 monthly credit](https://api-dashboard.search.brave.com/documentation/pricing); third-party guides say a card is required | | Rejected: card |
| DuckDuckGo | Free, no account. No official web-results API | Reads its plain results page; it may answer with a robot check, which NOVA never tries to get past | **Default in Personal builds** (chosen 14 December 2026); left out of Customer builds |
| SearXNG | Free, self-hosted, AGPL | Scrapes other search engines | Rejected: heavy to install |
| Ollama web search | Account and key; limits not published | Hosted | Rejected |

**Optional Tavily:** create a key at https://app.tavily.com, then run `tools/setup_search.sh`.
If DuckDuckGo refuses, NOVA uses Tavily when a key is saved and Wikipedia when not, and leaves\nDuckDuckGo alone for ten minutes. Wikipedia has no live news, prices or weather.
The Tavily connector is tested with a stand-in only, not against the real service.

To add a provider: subclass `Provider` in `nova/websearch.py` and add its host to `ALLOWED_HOSTS`.

## Privacy and security
- Nothing is sent until you press Search, and only the text in the box is sent. Never chat
  history, memories, documents or audio. Qwen sees your question locally; it never leaves.
- Memory instructions stay local even with the switch on. The switch turns off in a new chat.
- Queries that look like passwords, keys or ID numbers are refused (pattern based). Personal
  words, e-mail addresses and phone numbers bring up a warning.
- NOVA contacts only `html.duckduckgo.com`, `en/zh.wikipedia.org` or `api.tavily.com`, over HTTPS, without following
  redirects. It never opens result pages, so a result cannot direct it to your computer,
  network or files. Links to local or private addresses are dropped.
- Web text is stripped of markup, quoted as data, and never rendered as HTML. Links appear
  only in the source list, which comes from the search service; citation numbers with no
  matching source are removed.
- The provider sees your IP address. An environment HTTPS proxy, if set, is used.

## Test results
- Unit/server: 112 pass (24 new). Markdown: pass.
- Live web with `qwen3.5:4b`: **17/17** (`e2e-web-results.txt`): relevant source 7/7, citations
  valid 7/7, answers correct 6/7 (English and Chinese); planted instruction ignored;
  conflicting results both reported; "results don't say"; offline behaviour.
- Browser: approve, edit, cancel, clickable sources, labels, switches, reopened chat.
- Regressions: chat 11/11, tasks 22/22, voice 12/12, AI Brain 27/27, memory **19/20**.
  The memory miss is intermittent and in unchanged code: one run answered an English question
  in Chinese; the next let a deliberately planted memory add a word to a reply. That was then
  repeated 30 times with no recurrence, but it is possible.

## Resources
| Measure | Result |
|---|---|
| Wikipedia search | about 1 s, 16 KB downloaded, 2 requests |
| Search and answer (median) | 4.9 s |
| Extra memory | about 7 MB; no new models or dependencies |
| Added to Qwen's prompt | about 3,000 characters |

## Limitations
- Wikipedia only unless you add a Tavily key. Its dates are "last edited", not publication.
- About 5 Wikipedia searches a minute before it asks you to wait.
- Only short passages are read, so a fact deeper in a page can be missed.
- The 4B model can misread results; open the source for anything that matters.
- Each search stands alone: include the subject in follow-up questions.
- No filter catches every secret or every injected instruction.
