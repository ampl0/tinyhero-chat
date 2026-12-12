# 🦸 TinyHero for Android

The phone **is** the server. Install the APK, tap **Start server**, scan the
QR (or open the address) on your PC — the same TinyHero chat & file sharing
runs entirely from this phone, fully offline.

- **≈6.4 MiB APK (5,703,644 B)**, Material 3 UI (AndroidX) over a dependency-free Java server core, min Android 7 (API 24)
- Material 3 control screen: hero server card, tappable address rows (QR modal with Open/Share/Copy + reachability test), toolbar Settings/Share/About
- Settings: custom server port (e.g. 4444 — saved, validated, server restarts on it), auto-start, VPN bypass, open-in-app/browser, theme
- Embedded Java server (`TinyServer`) serving the identical web UI as the desktop `server.py`
- **Share to TinyHero** (share sheet): send any file from any app into TinyHero and get a scannable LAN download link + QR
- **Phone files**: share the app folder, a chosen folder (SAF picker), or whole phone storage (all-files access) as the file-manager root
- Mic test / Camera / Video quick actions on the main screen
- Chat UI opens in a WebView on `127.0.0.1` (a secure context, so voice notes/calls work with mic permission), with file uploads + downloads to system Downloads
- Chats persist on the phone (`tinyhero.json`); shared files live in the app's `files/shared-files`

## Screenshots (v1.2)

<table>
<tr>
<td align="center"><img src="../docs/screenshots/android-v12-main.png" width="260" alt="TinyHero Android home with big Start server button"><br><sub>Big Start button</sub></td>
<td align="center"><img src="../docs/screenshots/android-v12-running.png" width="260" alt="TinyHero Android running state"><br><sub>Running — address + Phone access</sub></td>
<td align="center"><img src="../docs/screenshots/android-v12-settings.png" width="260" alt="TinyHero Android settings with port field"><br><sub>Settings — port, auto-start, VPN bypass</sub></td>
</tr>
</table>

## Install

Download `TinyHero-v1.2.1.apk` from the
[android-v1.0.0 release](https://github.com/ampl0/tinyhero-chat/releases/tag/android-v1.2.1)
(debug-signed test build, like cleanvoice's — use your own keystore for store
distribution) and install it, or build below.

## Build

```bash
cd android
# needs JDK 17+ and Android SDK platform 34 + build-tools 34
# (sdkmanager "platforms;android-34" "build-tools;34.0.0"; write sdk.dir in local.properties)
./gradlew :app:assembleDebug :app:testDebugUnitTest
# APK: app/build/outputs/apk/debug/app-debug.apk  (~5.5 MiB with Material)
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

### WebView provider in PenguDroid (complete-support fix)

The lite guest runtime already contains `com.android.webview` 145, but ART
rejects it because GSI extraction leaves it mode 0644 ("Writable dex file …
is not allowed"). One-time fix per runtime prepare, as `pengu`:

```bash
sudo -u pengu chmod 444 ~/.cache/pengudroid/runtime/android17-x86_64/system/product/app/webview/webview.apk
# persistent per-app flags (no kit patching):
cat >> ~/.local/share/pengudroid/prefixes/app.tinyhero/pengudroid.env <<'EOF'
PENGUDROID_WEBVIEW=1
PENGUDROID_WEBVIEW_SINGLE_PROCESS=1
PENGUDROID_WEBVIEW_SOFTWARE=1
PENGUDROID_FRAMEWORK_LOOPER=1
EOF
```

For launches, also export
`PENGUDROID_WEBVIEW_SWITCHES="disable-gpu;enable-unsafe-swiftshader;use-angle=swiftshader"`
 — without them Chromium FATALs in libEGL (`ro.hardware.egl` empty in the
guest); with them the provider installs and Chromium initializes. `pd-doctor`
will still print `[MISSING] WebView` (hard-coded static warning) — ignore it
and trust launch-log milestones (`webview: verified provider package …`).
Re-run the chmod after any runtime re-prepare. Full story:
`../docs/ANDROID-JOURNEY.md` §v1.1.

Notes from actually running this (details in `../docs/ANDROID-JOURNEY.md`):

- `pd-doctor` verdict: *launches on ART*; its `[MISSING] WebView` line is a
  hard-coded static warning — with the chmod/flags above the provider *does*
  load in the guest (Chromium initializes, `ChatActivity` launches; the
  guest frame dump just can't capture WebView/dialog surfaces). Where no
  provider exists at all, `ChatActivity` degrades gracefully instead of
  crashing. On a real phone the chat WebView works normally.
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
