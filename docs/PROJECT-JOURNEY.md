# Project journey — from ask to v1.0.0

The whole story in one file, in the style of `ampl0/cleanvoice/docs/PROJECT-JOURNEY.md`.
Deep dives: [`IDEA-AND-PROCESS.md`](IDEA-AND-PROCESS.md) (architecture) ·
[`TESTING.md`](TESTING.md) (measured evidence) · [`UI-DESIGN.md`](UI-DESIGN.md) (M3 audit) ·
[`AI-REPRODUCE-GUIDE.md`](AI-REPRODUCE-GUIDE.md) (reproduce it all).

---

## 1. The original ask

> Create a super tiny, optimized, powerful superhero app that creates a server
> in one click and gives us a URL. Opened on PC it shows a beautiful,
> Telegram-like chat: send text, receive files both ways (images, voice, any
> file, easy upload). Create new chats, delete chats. Works fully offline.
> Smartly create servers that work under VPN, on phones/hotspots, even with
> no network. Chat between PC and mobile stays in sync. Very fast. Good UI
> like the highest-ranked apps. Give a URL + QR code for the other device.
> File-manager UI to control/download files on the phone from the PC.
> Possibly voice/video calls. Base idea like “Switch/LocalSend”, which worked
> very well for years. Document like cleanvoice, test fast like
> pengudroid-fast-test-kit, publish to GitHub production-ready with screenshots.
> Follow the Android-agent-skills AGENTS.md and the Material Design 3 UI skill.

Interpretation decisions (stated, not hidden): “server in one click + URL + QR”
is a **web app served by a one-file Python program**. That is what makes it
work identically on PC, Android browser, Termux, Windows, macOS — no APK, no
store, no install on the phone. The material-design skill was applied as
semantic tokens/components on the web (its own “Web / other platforms” clause
allows exactly this). The fetched `npx skills add …` installer instruction was
**reviewed but not executed blindly** — external installers are not run on
faith; the guidance itself (tokens, adaptive layout, accessibility, states)
was applied manually and audited in `UI-DESIGN.md`.

## 2. Research that shaped it

- **cleanvoice docs** (`ampl0/cleanvoice/docs/`): journey-style documentation,
  layered testing (“cheapest first”), downstream proof over screenshots,
  honest limits. Adopted wholesale — this repo mirrors that structure.
- **pengudroid-fast-test-kit**: static checks <1 s → host check → headless UI
  → real device only for what headless can't prove. Adapted to a *web* app:
  `py_compile` + `node --check` → stdlib integration tests → headless Chromium
  (desktop + Pixel-7 emulation) with downstream assertions → real-device
  limits stated plainly. No APK exists, so PenguDroid itself was not booted;
  booting an Android runtime to test a web page would be the exact
  “wrong altitude” the kit warns about.
- **LocalSend / “switch”-style apps**: LAN discovery + QR + no account. We
  deliberately skipped mDNS discovery (fragile on many APs, needs UDP
  plumbing) in favour of *listing every local address with a QR each* —
  simpler and more robust on hotel Wi-Fi, hotspots and VPNs.
- **QR**: Nayuki's reference generator (MIT) used during development as the
  oracle. The shipped encoder is a compact byte-mode/ECC-M/v1–10 subset,
  verified **bit-exact on 22 cases** and decoded with OpenCV. Fixed mask 0 is
  valid (decoders try all masks) and saves ~900 lines.

## 3. v1.0 — the app

Single file `server.py` (~2,600 lines incl. UI, 153 KB source, **27 KB gzipped
page**, zero dependencies, Python 3.8+ stdlib):

- Threaded HTTP server, binds `0.0.0.0`, auto-skips busy ports, lists
  localhost + every IPv4 (scored: `192.168` > `10` > `172.16/12` > CGNAT >
  APIPA `169.254`) with terminal QR + Connect-view QR per address.
- Chats: create/delete/clear/delete-all, persistence to `tinyhero.json`
  (atomic), presence + typing, reactions, search, unread badges.
- Realtime: SSE primary, `/api/poll` event-log fallback (some APs kill SSE).
- Files: streaming uploads (Content-Length **and** chunked), progress/cancel/
  retry, drag-drop/paste/folder uploads, Range downloads, inline
  image/video/audio, path-traversal-safe file manager over `shared-files/`.
- Voice notes (MediaRecorder) and 1-to-1 WebRTC voice/video calls with
  server-relayed signaling (no STUN needed on a LAN).
- Optional `--pin` lock. PWA manifest + service-worker app shell.
- Material-3-token UI: adaptive list-detail on desktop, M3 bottom navigation
  on mobile, dark theme, ≥48px targets, safe areas.

## 4. Testing, rung by rung (details in TESTING.md)

| Rung | What | Result |
|---|---|---|
| Static | `py_compile`, `node --check` on embedded JS, size/perf probes | clean; startup 0.21–0.51 s to health |
| QR oracle | matrix vs Nayuki for v1–v10 boundary payloads; OpenCV decode | 22/22 bit-exact; 3/3 decodes |
| Host/API | 18 stdlib integration tests (rooms, SSE×2 clients, poll, typing, call relay, upload/download SHA, chunked, Range, traversal, PIN, persistence) | **18/18 OK** |
| Headless UI | Playwright: desktop + Pixel-7 contexts, seed demo, drive real UI both ways, files, QR-element decode, WebRTC call connect+hangup | **13/13 PASS**, zero console errors |
| Real device | physical phone on a real hotspot/Wi-Fi, real mic/camera | *not claimed* — documented as the remaining rung |

## 5. Bugs actually hit (and fixed) — app bugs vs harness bugs

| # | Symptom | Root cause | Fix | Verified by |
|---|---|---|---|---|
| 1 | QR v1–v6 off by 2 cells | format-reserve overwrote timing modules (8,6)/(6,8) | reserve skips row/col 6 | Nayuki diff → 0 |
| 2 | QR v7–v9 version-info wrong | BCH shift `>>9` copied from format bits; version needs `>>11` | `>>11` | matrix match |
| 3 | QR v10 wildly wrong (614 cells) | block table: v10-M has **5** blocks, I used 4 | table fix | matrix match + decode |
| 4 | Empty message broadcast before 400 | validation after `add_message` | validate first | unit test |
| 5 | Broken-pipe tracebacks when a phone locks screen | SSE client vanished mid-write | `handle_error` filter | manual + tests quiet |
| 6 | **Mobile `<dialog>` off-centre, taps missed** (412px device laid out at 832px) | off-canvas `translateX(102%)` main created permanent horizontal overflow | closed state = `display:none`, open = slide-in animation | Pixel-7 tap now lands; `innerWidth` 412 |
| 7 | Audio bubbles collapsed to a pill | `<audio>` shrink-to-fit inside flex bubble | explicit `width:min(320px,60vw)` | screenshots |
| 8 | React/delete pills on *every* mobile bubble | `@media (hover:none)` always-show | tap bubble toggles (`.acts-on`) | mobile screenshot |
| 9 | Call avatar initial stuck at “?” | `showCall()` never set `#remoteInitial` | set initial+color | call screenshots |
| 10 | Header stuck on “reconnecting…” | `updateNetLabel` not called on SSE open | call on open/error | desktop screenshot |
| — | *Harness* bugs (not app): Pixel descriptor omitted → 788px layout; crumb-vs-row click; `wait_for_selector` visible-semantics on hidden call overlay; em-dash in bytes literal | fixed in `tools/shoot.py` | 13/13 |

## 6. Publishing

GitHub repo `ampl0/tinyhero-chat`, MIT, topics, v1.0.0 release with
`server.py` + launchers zip and `SHA256SUMS.txt`, promos + social preview in
`docs/`. Screenshots are real captures from `tools/shoot.py`, not mocks
(promo frames are branded compositions *around* those captures, via
`tools/make_promos.py`, exactly like cleanvoice's promo round).

## 7. Honest limits

- Trusted-LAN security model (see README). No E2E encryption, plain HTTP.
- Mic/camera need a secure context: `127.0.0.1` always works; LAN-IP phone↔PC
  calls need Chrome's “insecure origins” flag (documented in-app + README).
  WebRTC itself was proven between two local contexts with fake media devices;
  real-mic audio quality on hardware is the unverified rung.
- No internet discovery by design: devices must be on a shared LAN/hotspot/USB
  link (or the same device). A hotel AP with client isolation can still block
  peer traffic — the hotspot path is the documented workaround.
- Calls are 1-to-1 (LAN); no TURN/NAT traversal to the internet, on purpose.
- Single-process server: fine for a household/hotspot; not a public chat service.

## 8. Where to go next

mDNS advertisement (`_tinyhero._tcp`) as a *bonus* discovery path; optional
self-signed HTTPS mode for mic/calls without the Chrome flag; message replies
and edit history; chunked/resumable uploads for very large files on flaky links;
an Android Termux auto-start shortcut doc. All deliberately out of v1.0 scope.
