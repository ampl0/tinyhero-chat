<div align="center">

# 🦸 TinyHero

**Chat and share any file between your PC and phone — fully offline.**

One file starts a private local server. Scan the QR code, and every device
on your Wi-Fi, hotspot, or USB cable is chatting and sharing files.
No internet. No account. No install on the receiving device.

![Python](https://img.shields.io/badge/python-3.8%2B-blue)
![Dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen)
![Offline](https://img.shields.io/badge/offline-100%25-success)
![Android](https://img.shields.io/badge/Android-APK-green)
![License](https://img.shields.io/badge/license-MIT-green)

**Download:** [Android APK v1.2.1](https://github.com/ampl0/tinyhero-chat/releases/tag/android-v1.2.1) ·
[Desktop zip v1.0.0](https://github.com/ampl0/tinyhero-chat/releases/tag/v1.0.0) ·
[Promo video](https://github.com/ampl0/tinyhero-chat/releases/download/android-v1.2.1/tinyhero-promo.mp4) ·
[All releases](https://github.com/ampl0/tinyhero-chat/releases)

<video src="https://github.com/ampl0/tinyhero-chat/releases/download/android-v1.2.1/tinyhero-promo.mp4" controls muted playsinline loop poster="docs/promo/promo-1.jpg" width="320">
Your browser doesn't support embedded video — <a href="https://github.com/ampl0/tinyhero-chat/releases/download/android-v1.2.1/tinyhero-promo.mp4">watch the promo (MP4, 8.3 MB)</a>.
</video>

<sub>Promo video (46 s) · generated with the cinecode pipeline in <code>tools/</code></sub>

</div>

---

## Screenshots

<sub>Real captures (PenguDroid guest + headless Chromium), not mockups. Full set: [`docs/screenshots/`](docs/screenshots/).</sub>

**Android app — the phone is the server**

<table>
<tr>
<td align="center"><img src="docs/screenshots/android-v12-main.png" width="270" alt="Android home screen with the big Start server button"><br><sub>Big Start button</sub></td>
<td align="center"><img src="docs/screenshots/android-v12-running.png" width="270" alt="Android running state with address"><br><sub>Running — address + phone-access actions</sub></td>
<td align="center"><img src="docs/screenshots/android-v12-settings.png" width="270" alt="Android settings with port field"><br><sub>Settings — port, auto-start, VPN bypass</sub></td>
</tr>
</table>

**Chat — desktop and phone, same live conversation**

<div align="center">
<img src="docs/screenshots/desktop-chat.png" width="920" alt="TinyHero chat on desktop">
<br><sub>Desktop view</sub>
</div>

<table>
<tr>
<td align="center"><img src="docs/screenshots/mobile-chat-top.png" width="320" alt="TinyHero chat on a phone"><br><sub>Phone view</sub></td>
<td align="center"><img src="docs/screenshots/mobile-chat.png" width="320" alt="TinyHero phone receiving a photo from the PC"><br><sub>Photo + voice note arriving live</sub></td>
</tr>
</table>

**Files, QR connect, and calls**

<table>
<tr>
<td align="center"><img src="docs/screenshots/desktop-files.png" width="460" alt="TinyHero file manager"><br><sub>File manager</sub></td>
<td align="center"><img src="docs/screenshots/desktop-connect.png" width="460" alt="TinyHero connect screen with QR code"><br><sub>QR connect for every network address</sub></td>
</tr>
<tr>
<td align="center"><img src="docs/screenshots/desktop-call.png" width="460" alt="TinyHero voice call on desktop"><br><sub>Voice call — desktop</sub></td>
<td align="center"><img src="docs/screenshots/mobile-call.png" width="320" alt="TinyHero voice call on a phone"><br><sub>Voice call — phone</sub></td>
</tr>
</table>

---

## Features

| Area | What you get |
|---|---|
| **Chat** | Multiple chats (create / delete / clear), live sync, presence, typing indicators, reactions, search, unread badges |
| **Files** | Any file, both ways — drag & drop, paste, camera, folders; progress + cancel + retry; inline photo/video/audio; built-in file manager |
| **Voice & calls** | Voice notes and 1-to-1 WebRTC voice/video calls (in the Android app, recording is native — see below) |
| **Android app** | The phone itself runs the server: big Start button, custom port, QR per address, share-to-app download links, phone-files roots |
| **Networks** | Every local address listed with a QR — Wi-Fi, hotspot, USB tethering, VPN, even link-local; `127.0.0.1` always works |
| **Sharing** | From any app: **Share → TinyHero** copies the file in and returns a scannable download link |
| **Privacy** | Fully offline, zero dependencies, nothing leaves your network; optional PIN lock for public Wi-Fi |

---

## Quick start

**Desktop (Windows / macOS / Linux):**

```bash
python3 server.py        # or double-click run.bat / ./run.sh
```

**Android:** install the [APK](https://github.com/ampl0/tinyhero-chat/releases/tag/android-v1.2.1),
tap **Start server**, scan the QR on your other device.
Build from source: [`android/`](android/README.md).

The terminal prints URLs and a QR code:

```
TinyHero v1.0.0 — superhero LAN chat & files (fully offline)
  http://127.0.0.1:8787/   localhost — always works, no network needed
  http://192.168.43.1:8787/   local network
  [QR code]
```

Chats persist in `tinyhero.json`; shared files live in `shared-files/`
(next to `server.py` on desktop, in the app folder by default on Android).

---

## Options

```bash
python3 server.py [--port 8787] [--host 0.0.0.0] [--pin 1234] [--dir shared-files] [--state tinyhero.json] [--open] [--no-qr]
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

The Android app exposes the equivalent settings (port, auto-start, VPN
bypass, shared folder, theme) in its Settings screen.

---

## Networks, permissions & troubleshooting

| Situation | What to do |
|---|---|
| Same Wi-Fi | Scan the QR — done. |
| Phone hotspot | Hotspot on → PC joins it (or run TinyHero on the phone). Use the `192.168.43.x` address. |
| USB tethering | Enable it on the phone; use the `192.168.42.x` address. |
| VPN is on | Use the Wi-Fi address, not the tunnel address. In the Android app, enable **Force LAN (bypass VPN)** in Settings. |
| Hotel / public Wi-Fi | Client isolation often blocks device-to-device traffic — use a hotspot, and lock with `--pin`. |
| No network at all | Open `http://127.0.0.1:8787/` on the same device. |
| Mic/camera blocked in a browser | Browsers require a secure context: use the `127.0.0.1` address on the same device, or add the address in `chrome://flags` (“Insecure origins treated as secure”). In the Android app, use the built-in **Mic test / Camera** actions or the chat's native voice recorder — no browser permission involved. |
| Port already in use | TinyHero auto-skips to the next port and prints the real URL; or set your own (`--port 4444`, or Settings in the app). |
| Windows firewall prompt | Allow Python/TinyHero through on **Private** networks. |

**Security model:** trusted-LAN by design — anyone who can reach the URL can
chat and see shared files. Use `--pin` on networks you don't control.
Uploaded HTML/SVG is force-downloaded with a sandbox CSP; paths are
traversal-checked. Traffic is plain HTTP on your own network (no E2E
encryption) — don't use it for secrets on untrusted networks.

---

## Development

```bash
# Desktop server tests (stdlib only)
python3 -m unittest discover -s tests -v

# Real-browser E2E + screenshots (needs Playwright + Chromium)
python3 tools/shoot.py

# Promo images / video (cinecode pipeline)
python3 tools/make_promos.py
pip install edge-tts segno && python3 tools/tts_en.py
python3 tools/make_promo_video.py

# Android app
cd android && ./gradlew :app:assembleDebug :app:testDebugUnitTest
python3 ../tools/shoot.py  # (web UI) — Android headless checks: see android/README.md
```

## Documentation

- [Project journey](docs/PROJECT-JOURNEY.md) — decisions, bugs hit, measured numbers
- [Architecture & API](docs/IDEA-AND-PROCESS.md)
- [Testing evidence](docs/TESTING.md)
- [Android journey](docs/ANDROID-JOURNEY.md) — app design, PenguDroid results, v1.1/v1.2 rounds
- [Android app](android/README.md) — build, permissions, PenguDroid WebView fix
- [UI design audit](docs/UI-DESIGN.md) · [Reproduce guide](docs/AI-REPRODUCE-GUIDE.md)

---

<div align="center">
<sub>TinyHero — one file, zero dependencies. MIT license (see <a href="LICENSE">LICENSE</a>).</sub>
</div>
