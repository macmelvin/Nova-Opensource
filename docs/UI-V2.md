# NOVA UI V2.0 integration (NOVA-012)

The frozen V2.0 prototype (`nova-workspace/nova-ui-v2.0`, read only) was the design reference.
The interface here is written for NOVA's real features; the prototype's script was not copied,
because it drives simulated data.

## Reused, adapted, rebuilt

| V2.0 element | Decision |
|---|---|
| Navy palette, blue and violet accents | Reused as colour tokens, with a light theme added |
| Collapsible left sidebar, brand, New chat, recent chats | Rebuilt on NOVA's existing navigation |
| Welcome greeting, orb and four cards | Rebuilt; the orb is CSS rather than an animated canvas, to cost nothing while idle |
| Blue user bubbles, plain assistant answers with avatar | Adapted |
| Pill-shaped message box | Adapted |
| Narrow-window sidebar overlay | Rebuilt, closes with Escape |

## Intentional differences

| V2.0 | NOVA | Why |
|---|---|---|
| Intelligence side panel, Claude/Qwen engine switch | None; status is in the sidebar and Settings | NOVA is local only, and the panel's figures were simulated |
| Account 1/2 switch in the top bar | Accounts appear inside the WhatsApp demo | No real account is connected |
| Smart Inbox and System Health in navigation | Listed in Settings as not available | Not built yet (NOVA-014, NOVA-016) |
| "Outstanding Replies" card | "Search the web" card | Replies need a live connection |
| Orb changes colour with state | Static | Left out to keep the change small |
| Round arrow send button | Button reading Send or Stop | Clearer, and it changes while answering |
| Dark only | Match Mac, Light or Dark | Required by NOVA-012 |
| "BCOS · Prototype" label | "Local assistant" | NOVA is independent of BCOS |
| — | Today, Memory, WhatsApp (marked Demo), Settings | Features added since the prototype |

## What was checked in the browser

On a disposable copy with made-up data, mainly at 1440×860, also 1280×720 and 390×780:
Today, chat briefing in Chinese, Tasks, Chinese task confirmation, Memory, a document answer with
its citation, the web search approval, WhatsApp demo up to the send confirmation, Settings, lock and
unlock, keyboard navigation to a section, and Enter during Chinese input not sending.
In both themes an automated pass found no text below 4.5:1 contrast, no unnamed controls and no
sideways scrolling. No script errors were seen.

Not checked: VoiceOver, Safari, speaking into the microphone through this interface (voice is
tested at the server level), and confirming a WhatsApp demo send or a web search in this pass
(both are covered by the end-to-end tests).

## Screenshots

![Welcome](screenshots/ui-v2/1-welcome-dark.jpg)
![Today](screenshots/ui-v2/2-today-dark.jpg)
![Tasks](screenshots/ui-v2/3-tasks-dark.jpg)
![Document citation](screenshots/ui-v2/4-document-citation.jpg)
![Search approval](screenshots/ui-v2/5-search-approval.jpg)
![Task confirmation](screenshots/ui-v2/6-task-confirmation-chinese.jpg)
![Settings, light](screenshots/ui-v2/7-settings-light.jpg)
![Today, light](screenshots/ui-v2/8-today-light.jpg)
![Narrow window](screenshots/ui-v2/9-narrow.jpg)

## Results on 2026-12-11

Unit 197/197, formatting checks passed, end-to-end: chat 11/11, tasks 22/22, memory 20/20,
voice 12/12, documents 27/27, web 17/17 (one of seven web answers was wrong, within the test's
threshold), WhatsApp demo 14/14. Planted-instruction attacks succeeded 0 of 66 times.
A WhatsApp demo summary in Chinese produced garbled dates and showed NOVA's date warning; this is
the model, not the interface.

NOVA uses 24 MB and starts in 0.13 s. Interface files grew from 89 KB to 110 KB. No new dependencies.
