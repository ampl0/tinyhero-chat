<div align="center">

# 🦸 TinyHero

**One file. One click. Chat + share any file between PC & phone — fully offline.**

A zero-dependency local server that turns any computer (or phone) into a tiny
Telegram-style hub for your home Wi-Fi, hotspot, or USB cable.
No internet. No account. No pip install. No cloud — ever.

![Python](https://img.shields.io/badge/python-3.8%2B-blue) ![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen) ![Offline](https://img.shields.io/badge/offline-100%25-success) ![License](https://img.shields.io/badge/license-MIT-green)

**⬇ Download:** [📱 Android APK v1.2.0](https://github.com/ampl0/tinyhero-chat/releases/tag/android-v1.2.1) · [🖥️ Desktop v1.0.0 (zip)](https://github.com/ampl0/tinyhero-chat/releases/tag/v1.0.0) · [All releases](https://github.com/ampl0/tinyhero-chat/releases)

<img src="docs/promo/promo-1.jpg" width="300" alt="TinyHero on a phone, completely offline">
<img src="docs/promo/promo-2.jpg" width="300" alt="TinyHero chats synced on desktop">
<img src="docs/promo/promo-3.jpg" width="300" alt="TinyHero QR connect screen for weird networks">

</div>

## 📸 Screenshots

<sub>Real captures from the app (PenguDroid guest + headless Chromium) — not mockups. Full set in [`docs/screenshots/`](docs/screenshots/).</sub>

### 🎬 Promo video (46 s)

<div align="center">
<video src="https://github.com/ampl0/tinyhero-chat/releases/download/android-v1.2.1/tinyhero-promo.mp4" controls muted playsinline loop poster="docs/promo/promo-1.jpg" width="320">
Your browser doesn't support embedded video — <a href="https://github.com/ampl0/tinyhero-chat/releases/download/android-v1.2.1/tinyhero-promo.mp4">watch the promo (MP4, 8.3 MB)</a>.
</video>
<br><sub>▶ <a href="https://github.com/ampl0/tinyhero-chat/releases/download/android-v1.2.1/tinyhero-promo.mp4">Watch the promo video</a> · cinecode pipeline: <code>tools/make_promo_video.py</code> + <code>tools/tts_en.py</code></sub>
</div>

### 📱 Android app — the phone is the server (v1.2)

<table>
<tr>
<td align="center"><img src="docs/screenshots/android-v12-main.png" width="270" alt="TinyHero Android home screen with the big Start server button"><br><sub><b>Big Start button</b> — one tap starts the phone server (port shown, settings one tap away)</sub></td>
<td align="center"><img src="docs/screenshots/android-v12-running.png" width="270" alt="TinyHero Android running state with address and QR"><br><sub><b>Running</b> — live address for other devices + Phone-access quick actions (mic test, camera, video, files)</sub></td>
<td align="center"><img src="docs/screenshots/android-v12-settings.png" width="270" alt="TinyHero Android settings with server port field"><br><sub><b>Settings</b> — custom port (e.g. 4444 when 8787 is blocked), auto-start, VPN bypass, shared-folder roots</sub></td>
</tr>
</table>

### 💬 Chat — desktop & phone, same live conversation

<div align="center">
<img src="docs/screenshots/desktop-chat.png" width="920" alt="TinyHero chat on desktop with photo and voice note">
<br><sub><b>Desktop:</b> text, inline photos and voice notes in one synced conversation (presence, reactions, search built in)</sub>
</div>

<table>
<tr>
<td align="center"><img src="docs/screenshots/mobile-chat-top.png" width="320" alt="TinyHero chat on a phone from the first message"><br><sub><b>Phone:</b> same chat, synced instantly — zero internet needed</sub></td>
<td align="center"><img src="docs/screenshots/mobile-chat.png" width="320" alt="TinyHero phone chat receiving a photo uploaded from the PC"><br><sub><b>Phone:</b> photo + voice note arriving live, sent from the PC</sub></td>
</tr>
</table>

### 🗂️ Files & QR connect

<table>
<tr>
<td align="center"><img src="docs/screenshots/desktop-files.png" width="460" alt="TinyHero file manager with folders and files"><br><sub><b>File manager:</b> browse, upload, rename, delete, send-to-chat — from any device</sub></td>
<td align="center"><img src="docs/screenshots/desktop-connect.png" width="460" alt="TinyHero connect screen with QR code and network addresses"><br><sub><b>Connect:</b> QR for every address (Wi-Fi / hotspot / USB / VPN) + plain-language network help</sub></td>
</tr>
</table>

### 📞 Voice & video calls

<table>
<tr>
<td align="center"><img src="docs/screenshots/desktop-call.png" width="460" alt="TinyHero voice call screen on desktop"><br><sub><b>Call on desktop:</b> connected timer, mute/camera/end controls</sub></td>
<td align="center"><img src="docs/screenshots/mobile-call.png" width="320" alt="TinyHero voice call screen on a phone"><br><sub><b>Call on phone:</b> same conversation, peer-to-peer over the local network</sub></td>
</tr>
</table>

## ⚡ Quick start (30 seconds)

| Your system | Do this |
|---|---|
| **Windows** | Double-click **`run.bat`** (or `run.ps1`) |
| **macOS / Linux** | `./run.sh` |
| **Android phone (as server)** | Install Termux → `pkg install python` → `python3 server.py` |
| **Anywhere** | `python3 server.py` |

TinyHero prints a URL **and a QR code** in the terminal. Scan it with your
phone's camera — the chat opens in the phone browser. No app to install.

```
==============================================================
  TinyHero v1.0.0 — superhero LAN chat & files (fully offline)
==============================================================
  Open this on your phone / other device (same Wi-Fi or hotspot):
    http://127.0.0.1:8787/                    localhost — always works, no network needed
    http://192.168.43.1:8787/                 local network
  [QR code printed here]
  Press Ctrl+C to stop.
```

On the PC the same page works at `http://127.0.0.1:8787/` — **even with every
network on the device switched off** (localhost needs no network at all).

### 📱 Android app — the phone *is* the server

Download **`TinyHero-v1.2.1.apk`** (≈6.4 MiB, Material 3 UI) from the
[android-v1.0.0 release](https://github.com/ampl0/tinyhero-chat/releases/tag/android-v1.2.1),
install it, tap **Start server**, and scan the QR on your PC. The app embeds
the same server + chat UI (native control screen with addresses/QR, chat in a
WebView, files on the phone). Build it yourself from [`android/`](android/README.md):
`cd android && ./gradlew :app:assembleDebug`. Tested headlessly with the
PenguDroid fast-test-kit — see [`docs/ANDROID-JOURNEY.md`](docs/ANDROID-JOURNEY.md).

## ✨ What it does

- 💬 **Live chat** — multiple chats you can create/delete, synced instantly
  (SSE with automatic polling fallback for APs that kill long-lived streams)
- 📎 **Any file, both ways** — drag & drop, paste, attach, camera, whole
  folders, with progress + cancel + retry. Photos/videos/audio play inline,
  everything else downloads. Server-side streaming + HTTP Range (video seeking)
- 🎙️ **Voice notes** — tap-record in the composer (see the secure-context note below)
- 📞 **Voice & video calls** — 1-to-1 WebRTC calls via the local server, mute/camera/hangup
- 🗂️ **File manager** — browse `shared-files/` like a mini file explorer:
  folders, search, sort, grid/list, rename, delete, send-to-chat. MXplorer-style, in the browser
- 🔳 **QR connect** — per-address QR codes in the terminal *and* in Connect view.
  Our encoder is ~150 lines, bit-exact vs Nayuki's reference, and OpenCV-verified
- 👥 **Presence, typing indicators, reactions, unread badges, in-chat search**
- 🔒 **Optional PIN lock** for public Wi-Fi: `python3 server.py --pin 1234`
- 📴 **PWA shell** — “Add to Home Screen” works; the UI (27 KB gzipped) loads
  instantly and there is **nothing external to fetch** — fonts/icons are system/inline
- 🧠 **Smart network handling** (below)

## 📡 It works on weird networks

TinyHero enumerates **every** IPv4 address of the host — Wi-Fi, phone hotspot
(`192.168.43.x`), USB tethering (`192.168.42.x`), VPN tunnels, CGNAT overlays,
and even APIPA `169.254.x.x` link-local addresses (seen when a hotspot/cable
link has no DHCP) — and prints all of them with QR codes. Pick whichever
address your other device can reach:

| Situation | What to do |
|---|---|
| Same Wi-Fi | Scan the QR. Done. |
| Phone hotspot | Phone hotspot ON → PC joins it (or run TinyHero on the phone via Termux). Use the `192.168.43.x` address. |
| USB tethering | Enable it on the phone; use the `192.168.42.x` address. No Wi-Fi needed. |
| VPN is on | Choose the Wi-Fi/hotspot address, not the tunnel one. If the VPN blocks LAN, disable it or split-tunnel this device. |
| Hotel/public Wi-Fi | AP client-isolation often blocks device-to-device traffic — use a hotspot instead, and lock with `--pin`. |
| No network at all | `http://127.0.0.1:8787/` on the same device always works. |
| Port 8787 busy | TinyHero auto-skips to 8788, 8789… and tells you the real URL. |

## 🎙️ A note on voice notes & calls (browser rule, not ours)

Browsers only expose mic/camera on `https://` pages **or** `http://127.0.0.1`.
So voice recording/calls work out of the box:
- on the PC itself (`127.0.0.1`), and
- on a phone when TinyHero runs **on that phone** (Termux → `127.0.0.1`).

For phone↔PC calls over Wi-Fi, do this **once** in Chrome on the phone:
`chrome://flags` → “Insecure origins treated as secure” → add TinyHero's
address (e.g. `http://192.168.43.1:8787`) → Relaunch. Everything remains local.
The in-app Connect view repeats these steps; the app detects the situation and
explains it instead of failing silently.

## 🗂️ Files

Everything lives in **`shared-files/`** next to `server.py` — that folder *is*
the shared drive. Upload from any device, open the Files tab on another device
and download. Chat attachments land there too. Chats persist in `tinyhero.json`
(simple, inspectable, atomic writes). Filenames are sanitized, collisions get
` (2)` suffixes instead of overwriting, and path traversal is rejected.

## ⚙️ Options

```
python3 server.py [--port 8787] [--host 0.0.0.0] [--pin 1234]
                  [--dir shared-files] [--state tinyhero.json] [--open] [--no-qr]
```

| Flag / env | Default | Meaning |
|---|---|---|
| `--port` / `TINYHERO_PORT` | `8787` | First port to try (auto-increments if busy) |
| `--host` / `TINYHERO_HOST` | `0.0.0.0` | Bind address (`127.0.0.1` = this device only) |
| `--pin` / `TINYHERO_PIN` | off | PIN lock for public Wi-Fi |
| `--dir` / `TINYHERO_FILES` | `./shared-files` | Shared files folder |
| `--state` / `TINYHERO_STATE` | `./tinyhero.json` | Chats database |
| `--open` | off | Open the UI in the default browser |
| `--no-qr` | off | Skip the terminal QR code |

## 🛠️ Troubleshooting

| Symptom | Fix |
|---|---|
| Phone can't open the page | Same network? Try the other listed addresses; disable VPN; on Windows allow Python through the firewall (Private networks). Public Wi-Fi isolation → use a hotspot. |
| “Microphone unavailable” | See the secure-context note above — usually `127.0.0.1` or the Chrome flag fixes it instantly. |
| Another app uses 8787 | TinyHero already skips ports; or pass `--port 9000`. |
| Chat doesn't update live | TinyHero auto-falls-back to polling; check the dot in the header — if it stays red, the network is dropping the connection (try the hotspot address). |
| I deleted a file in Files | It's gone from `shared-files/` on the server device. That's the design — back up that folder. |

## 🔐 Security model (honest)

TinyHero is a **trusted-LAN** tool: anyone who can reach the URL can chat and
see shared files. On networks you don't control, run with `--pin`. Uploaded
HTML/SVG is always served as a download with a sandbox CSP, filenames and
paths are sanitized/traversal-checked, and the UI escapes all user text.
There is no encryption in transit (plain HTTP on your LAN) and no end-to-end
encryption — don't use it for secrets on untrusted networks.

## 🧪 Tests

```bash
python3 -m unittest discover -s tests -v     # 18 integration tests, stdlib only
python3 tools/shoot.py                        # real-browser E2E + screenshots (needs Playwright)
python3 tools/make_promos.py                  # regenerate promos/social preview
```

## 📁 Layout

```
server.py            the whole app (server + UI + QR encoder), stdlib-only
run.bat / run.ps1 / run.sh   one-click launchers
shared-files/        your files (created on first run)
tinyhero.json        chats database (created on first run)
tests/               integration tests
android/             Android app (embedded Java server; phone = server)
tools/               shoot.py (browser E2E), make_promos.py
docs/                journey, architecture, testing, UI audit, screenshots
```

## 📚 Docs

- [`docs/PROJECT-JOURNEY.md`](docs/PROJECT-JOURNEY.md) — the full story, bugs hit, numbers
- [`docs/IDEA-AND-PROCESS.md`](docs/IDEA-AND-PROCESS.md) — architecture & API
- [`docs/TESTING.md`](docs/TESTING.md) — measured test evidence
- [`docs/UI-DESIGN.md`](docs/UI-DESIGN.md) — Material 3 token/component audit
- [`docs/AI-REPRODUCE-GUIDE.md`](docs/AI-REPRODUCE-GUIDE.md) — reproduce everything step by step

## 📄 License

MIT — see [`LICENSE`](LICENSE). QR encoding follows the QR Code specification
(model 2) and was cross-checked against Nayuki's generator during development.
Material 3 guidance informed the UI tokens/components (web implementation).

<div align="center"><sub>Built like a superhero, sized like a sidekick: one file, zero dependencies.</sub></div>
