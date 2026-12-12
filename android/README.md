# 🦸 TinyHero for Android

The phone **is** the server. Install the APK, tap **Start server**, scan the
QR (or open the address) on your PC — the same TinyHero chat & file sharing
runs entirely from this phone, fully offline.

- **≈122 KiB APK (124,727 B)**, framework-only (no AndroidX, no dependencies), min Android 7 (API 24)
- Native control screen: start/stop, every local address (Wi-Fi/hotspot/VPN/USB), native QR code
- Embedded Java server (`TinyServer`) serving the identical web UI as the desktop `server.py`
- Chat UI opens in a WebView on `127.0.0.1` (a secure context, so voice notes/calls work with mic permission), with file uploads + downloads to system Downloads
- Chats persist on the phone (`tinyhero.json`); shared files live in the app's `files/shared-files`

## Install

Download `TinyHero-v1.0.0.apk` from the
[android-v1.0.0 release](https://github.com/ampl0/tinyhero-chat/releases/tag/android-v1.0.0)
(debug-signed test build, like cleanvoice's — use your own keystore for store
distribution) and install it, or build below.

## Build

```bash
cd android
# needs JDK 17+ and Android SDK platform 34 + build-tools 34
# (sdkmanager "platforms;android-34" "build-tools;34.0.0"; write sdk.dir in local.properties)
./gradlew :app:assembleDebug :app:testDebugUnitTest
# APK: app/build/outputs/apk/debug/app-debug.apk  (~122 KiB)
```

## Test (the pengudroid-fast-test-kit ladder)

```bash
# static rung — verdict, manifest, ABIs (~seconds, no boot)
scripts/pd-doctor.sh app/build/outputs/apk/debug/app-debug.apk

# headless UI rung — boot the APK in PenguDroid and screenshot/OCR the first screen
scripts/pd-fast.sh app/build/outputs/apk/debug/app-debug.apk --tabs 0 --out /tmp/shots

# tap rung — synth-click the Start button; check the AFTER frame shows
# "Server running — port 8787" (downstream proof, not just click delivery)
scripts/pd-click.sh app/build/outputs/apk/debug/app-debug.apk --x 360 --y 613 --out /tmp/shots-click
```

Notes from actually running this (details in `../docs/ANDROID-JOURNEY.md`):

- `pd-doctor` verdict: *launches on ART*; warns WebView provider is missing —
  true inside the lite guest runtime (no hosted WebView provider). The main
  screen is native and renders there; `ChatActivity` degrades gracefully
  instead of crashing where no provider exists. On a real phone (provider
  present) the chat WebView works normally.
- `pd-click.sh` in the kit currently has the known quoting bug
  (`setsid './$(basename …)'` literal) — use pd-fast's quoting form, allow a
  settle delay before reading the after-frame, and prefer a **coordinate**
  click from the view-tree dump: click-text's rect missed our button inside
  the scroll card (offset by the card's Y).
- Embedded-server logic (API/SSE/upload/files) is covered by host-JVM tests
  (`TinyServerTest`, 4 tests) — same code path as on-device.

## Layout

```
app/src/main/java/app/tinyhero/
  MainActivity.java   native control screen (status, addresses, QR bitmap)
  ChatActivity.java   WebView chat (file chooser, mic/camera permission, downloads)
  TinyHeroApp.java    process-wide server holder
  TinyServer.java     embedded HTTP/SSE/upload/file server (port of server.py)
  Store.java          rooms/messages/presence/files + tinyhero.json persistence
  QrCode.java         QR encoder (byte mode/ECC-M/v1–10, JVM-unit-tested)
  IpUtil.java         address enumeration + scoring
app/src/main/assets/index.html   the shared TinyHero web UI (from server.py)
app/src/test/...                 QrCodeTest (golden vector), TinyServerTest (API/SSE)
```

Permissions: `INTERNET` (bind/listen + LAN), `ACCESS_NETWORK_STATE`,
`ACCESS_WIFI_STATE` (address listing), `RECORD_AUDIO`/`CAMERA` (voice
notes/calls in the WebView, requested at use time). Cleartext HTTP is allowed
because the whole point is a local `http://` server on your own network.
