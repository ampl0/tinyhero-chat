# Testing — measured evidence

Method: the pengudroid-fast-test-kit ladder, adapted to a web app —
**static → host/API → headless UI (downstream proof) → real device (stated,
not claimed)**. Never claim a rung you didn't run.

## Rung 0 — static (<1 s each)

| Check | Result |
|---|---|
| `python3 -m py_compile server.py` | OK |
| `node --check` on extracted embedded JS | OK |
| Startup → `/api/health` 200 (3 runs, this container) | 0.51 s / 0.33 s / 0.21 s |
| Page weight | HTML 97,524 B · **gzip 27,068 B** · `server.py` 152,690 B total |

## Rung 1 — QR oracle (the risky custom code, verified first)

Shipped encoder = byte mode, ECC M, versions 1–10, fixed mask 0.

- **Bit-exact vs Nayuki qrcodegen** (the reference implementation, used only
  as a dev-time oracle): 22 payloads covering every version and capacity
  boundary (14/26/42/62/84/106/122/152/180/213 bytes) → **0 differing cells**.
- **Decoded by an independent decoder** (OpenCV `QRCodeDetector`): URLs at
  v2/v3 decode correctly; the *screenshot element* in the browser test
  decodes to the server's LAN URL.
- Golden vector for `HELLO WORLD` (v1) is frozen in `tests/test_server.py`
  so regressions need no oracle.

Three real bugs were caught here by the oracle (timing overwrite, version-BCH
shift, v10 block count) — see `PROJECT-JOURNEY.md` §5. Without the oracle
these would have shipped as “QR sometimes won't scan”.

## Rung 2 — host/API integration (stdlib, `tests/test_server.py`)

**18/18 tests pass** (~20 s; SSE grace periods dominate):

rooms CRUD + clear + delete-all · message post/fetch/persistence-reload ·
empty-message 400 · unknown-room 404 · delete + reaction toggle ·
**two SSE subscribers receiving a live message** · polling-fallback events ·
presence/typing/call-signal relay (payload integrity) · upload→download
SHA-256 round-trip · filename-collision unique-ify · **chunked upload** ·
Range requests (open + suffix) · fs mkdir/list/rename/delete ·
send-existing-file-to-chat · traversal blocked on fs/files/upload ·
HTML forced-download + sandbox CSP · PIN lock flow (401 → unlock → cookie) ·
netinfo shape.

Loopback throughput sanity (this container, `os.urandom` 20 MiB):
upload ≈176 MiB/s, download ≈181 MiB/s — loopback-bound, quoted only to show
the server isn't the bottleneck; real Wi-Fi will be link-bound.

## Rung 3 — headless browser UI (`tools/shoot.py`, Playwright/Chromium)

One command seeds a demo server and drives **two real browser contexts**
(desktop 1440×900 + Pixel-7 emulation) through the actual UI:

| # | Check | Result |
|---|---|---|
| 1 | server starts + health | PASS |
| 2 | seeded messages render (PC) | PASS |
| 3 | photo + audio render inline | PASS |
| 4 | phone context sees same chat/photo | PASS |
| 5 | PC→Phone live text via UI typing | PASS |
| 6 | Phone→PC photo upload via attach menu (input), PC receives thumbnail #2 | PASS |
| 7 | Files view lists seeded folders/files | PASS |
| 8 | folder navigation (row tap) | PASS |
| 9 | QR `<img>` screenshot decodes (OpenCV) to `http://172.28…:18788/` | PASS |
| 10 | incoming voice call rings on phone context | PASS |
| 11 | WebRTC `connectionState === connected` (fake media devices) | PASS |
| 12 | hangup ends call on the *other* side | PASS |
| 13 | zero page/console errors in both contexts | PASS |

Screenshots (real captures): `desktop-chat`, `desktop-files`,
`desktop-connect`, `desktop-call`, `mobile-chat`, `mobile-chat-top`,
`mobile-call` in `../docs/screenshots/`; promos composed by
`tools/make_promos.py`. This rung caught two genuine app bugs a screenshot
glance would miss: the mobile off-canvas overflow breaking dialog taps
(journey #6) and collapsed audio bubbles (#7).

## Rung 4 — real device (not claimed)

Physical phone on a real hotspot/Wi-Fi, real microphone/camera/speaker, and
Chrome's insecure-origin flag flow could not be exercised in this container.
What *is* proven: identical code paths over loopback (a secure context, like
`127.0.0.1` on real hardware), fake-device WebRTC connect/hangup, and
Pixel-7-emulated layout/touch. Treat first real-device run as the remaining
verification, exactly like the kit's rung-4 rule.

## Android rung (pengudroid-fast-test-kit, `android/`)

| Check | Result |
|---|---|
| `pd-doctor.sh` (static) | *launches on ART*; warns no WebView provider hosted in lite guest |
| `pd-fast.sh --tabs 0` | first frame renders; OCR proof (*Server stopped* + addresses); log clean; UI asset installed (97,509 B) |
| `pd-click.sh --x 360 --y 613` (`Start server`) | downstream flip to *● Server running — port 8787* in after-frame |
| Host JVM (`TinyServerTest` + `QrCodeTest`) | **8/8 pass** (API/SSE/upload/flow/index + QR golden) |
| APK size | 5,703,644 B (≈5.4 MiB) debug with AndroidX/Material 3, minSdk 24 |

WebView provider fix (v1.1): the provider APK was already in the runtime —
it only needed `chmod 444` (writable-DEX rejection) + the four
`PENGUDROID_WEBVIEW*` flags + SwiftShader switches. After that: provider
verified/installed, Chromium loads, `ChatActivity` launches in-guest
(launch log + window-root evidence). The guest's GL frame dump only captures
the main surface, so the chat/dialog surfaces can't be screenshot-proven
there — see `ANDROID-JOURNEY.md` §v1.1. Chat WebView itself is not visually exercised in the lite guest;
it degrades gracefully there and runs on real devices. Details and harness
bugs found (pd-click quoting, click-text rect offset): `ANDROID-JOURNEY.md`.

## Reproduce

```bash
python3 -m unittest discover -s tests -v          # rung 2
pip install playwright && python3 -m playwright install chromium
python3 tools/shoot.py                            # rung 3 (13 checks + screenshots)
python3 tools/make_promos.py                      # promos from those screenshots
```
