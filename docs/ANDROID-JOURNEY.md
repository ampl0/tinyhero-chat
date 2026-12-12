# Android journey — TinyHero APK (addendum to PROJECT-JOURNEY.md)

## Why an Android app this way

Ask: “I want Android app bro.” The desktop TinyHero is a server + web UI, so
the Android app makes the **phone the server**: a tiny native shell
(start/stop, addresses, QR) around an embedded Java port of `server.py`,
with the identical web UI served to the phone's own WebView and to any other
device's browser. No AndroidX, no Gradle dependencies beyond AGP — 124,727 B (≈122 KiB)
debug APK, same philosophy as cleanvoice's framework-only app.

## What was built

- `android/` project: Java 17, minSdk 24, target/compile 34, framework Views.
- `MainActivity` — native control screen (status, scored address list, QR bitmap rendered by a Java port of the verified QR encoder, copy-address, open-chat).
- `TinyServer`/`Store` — ServerSocket port of the Python server: same routes,
  JSON shapes, SSE+poll, streaming upload (length + chunked), Range downloads,
  file manager over `files/shared-files`, `tinyhero.json` persistence.
- `ChatActivity` — WebView with file-chooser forwarding, mic/camera
  `PermissionRequest` handling, DownloadManager downloads, and a graceful
  fallback screen where no WebView provider exists.
- Unit tests: `QrCodeTest` (golden v1 vector, capacities, SVG) +
  `TinyServerTest` (host JVM: health/state, room→message→upload→download→fs
  flow, traversal, empty-message, live SSE) — **7/7 pass**.

## Testing with the pengudroid-fast-test-kit (the ladder, honestly)

| Rung | Command | Result |
|---|---|---|
| Static | `pd-doctor.sh app-debug.apk` | verdict *launches on ART*; `[MISSING] WebView` (lite guest hosts no WebView provider — expected, see below) |
| Static | `aapt2 dump badging` | `app.tinyhero`, minSdk 24, target 34, permissions as declared |
| Headless UI | `pd-fast.sh --tabs 0` | first frame renders; OCR reads *Server stopped* + both addresses; launch log clean of FATAL/link errors; assets (97,509 B UI) installed |
| Tap | `pd-click.sh --x 360 --y 613` | synthetic click delivered → frame flips to **● Server running — port 8787**, button becomes *Stop server*, primary address switches to LAN IP (downstream proof) |
| WebView chat in guest | — | **not exercised**: lite PenguDroid hosts no WebView provider, so `ChatActivity`'s WebView can't instantiate there (it now degrades gracefully). On real phones a provider is always present. Server logic it would talk to is proven by the JVM tests; the UI itself by the Chromium rung in TESTING.md. |

Screenshots (MangoHud disabled in the guest launch env, cleanvoice-style):
`docs/screenshots/android-main-stopped.png`,
`docs/screenshots/android-server-running.png`.

## Bugs hit (app vs harness, kept separate like the kit preaches)

**App bugs**
1. `start()` returned the loop port variable — `start(0)` returned `0` while
   actually bound to an ephemeral port (JVM test bind assert). Returns the
   bound port now (`ss.getLocalPort()`).
2. `FileChooserParams.getAllowMultiple()` doesn't exist — compile error;
   use `getMode() == MODE_OPEN_MULTIPLE`.

**Harness (kit) bugs — patched only in my local kit clone, not app code**
3. `pd-click.sh` quoting bug (known from cleanvoice journey #21): literal
   `./$(basename …)` handed to `setsid`. Replaced with pd-fast's quoting form.
4. Click-text rect missed the button inside our scroll card (offset by the
   card's Y; delivered to the wrong spot, state unchanged). Coordinate click
   at the view-tree-dump center (360,613) landed; with a 25 s settle the
   after-frame shows the flipped state. Lesson reused from the kit: prove by
   downstream screen change, never by exit code.
5. MangoHud FPS overlay baked into frames until disabled via guest launch env.

## Honest limits

- `ChatActivity` WebView chat + in-WebView mic/calls are **real-device
  territory** (no WebView provider in the lite guest; fake-media behaviour on
  hardware unverified). The native screen, server toggle/bind, QR rendering,
  and all server logic are verified as above.
- Debug-signed test APK (installable as-is); use your own keystore for stores.
- Server runs while the app process lives (tap Stop to shut down; killing the
  app kills the server). No foreground-service residency in v1.0 — deliberate,
  to avoid FGS-type restrictions and keep the app tiny.
- No PIN lock in the Android build yet (desktop has `--pin`); LAN-trusted
  model applies. Same data dir layout as desktop for easy mental migration.

## Get it

Release **android-v1.0.0**: `TinyHero-v1.0.0.apk` + `SHA256SUMS.txt`.
Build: `cd android && ./gradlew :app:assembleDebug` (see `android/README.md`).

---

## v1.1.0 — production redesign (user feedback round)

Feedback on v1.0, verbatim themes: *"UI is shitty… doesn't look professional…
no settings menu — I can set up server port myself, some ports are blocked,
I want 4444. Open chat just shows a white screen. URLs can't be clicked or
selected; which URL becomes QR? Clicking one should pop up its QR with
open/share buttons. I'm on VPN but the link doesn't open on PC/browser."*
Every item was addressed:

### Design (Material 3 migration)
- AndroidX AppCompat + Material 3 (DayNight) replaces the framework-only
  skeleton: hero gradient server card with status pill, MaterialToolbar with
  Settings/Share/About, MaterialCards, SwitchMaterial, outlined text fields,
  bottom-sheet→**centered modal** for URLs (bottom-sheet peek kept hiding the
  actions in the guest; a modal guarantees QR + Open/Share/Copy visible).
- Screenshots: `android-v11-main.png`, `android-v11-running.png`,
  `android-v11-settings.png` (real guest captures, MangoHud off).

### Settings & port (the headline ask)
- New **SettingsActivity**: server port with validation (1024–65535, helper
  hints 4444), *Save & restart server* (live-restarts on the new port, reverts
  on bind failure), auto-start toggle, **Force LAN (bypass VPN)** toggle,
  open-chat-in-app/browser choice, System/Light/Dark theme (AppCompat
  night modes), reset. Persisted in SharedPreferences via `Prefs`.

### Addresses, QR modal, VPN
- Every address is now a tappable row (icon by network kind). Tapping opens
  the modal: that address's QR, selectable URL text, detail line, a live
  **reachability test** (socket-connect result shown in the sheet), and
  **Open link / Share / Copy** buttons. Long-press copies.
- `NetworkUtil` labels addresses from ConnectivityManager transports:
  Wi‑Fi/Ethernet are marked reachable, **VPN tunnel** and mobile-data are
  flagged with the honest reason (a VPN address is only reachable inside the
  tunnel; carrier NAT blocks inbound). **VPN bypass**: when enabled (default),
  `TinyServer.start()` binds the process to a Wi‑Fi/Ethernet network
  (`ConnectivityManager.bindProcessToNetwork`) so replies to LAN devices
  don't vanish into the tunnel — the fix for "on VPN, link won't open".
- Main screen also shows a VPN warning card when a VPN network is present.

### White screen — root cause found & fixed
The JVM `indexServed` test (added this round) caught it instantly:
`TinyServer.sendBytes()` returned after writing the index page's *headers*
without writing the **body** (the custom-CSP branch) — WebView waited forever
on Content-Length bytes that never arrived = blank page. One-line fix.
`ChatActivity` was also hardened so it can never strand the user again:
toolbar (back/refresh/open-in-browser/copy/share), progress bar, 12 s load
watchdog, and an error card with **Retry / Open in browser / Copy address**.
The Android server now serves a self-unregistering service worker (no stale
cached shell).

### PenguDroid: complete WebView support (background investigation → fix)
The lite guest *already contains* the provider (`com.android.webview`
145.0.7632.218 in the GSI runtime); it died because GSI extraction left it
0644 and ART rejects writable DEX. Fix (documented in `android/README.md`):
`chmod 444 …/webview.apk` + the 4 `PENGUDROID_WEBVIEW*` flags in the per-app
`pengudroid.env`, plus SwiftShader switches
(`disable-gpu;enable-unsafe-swiftshader;use-angle=swiftshader`) — without
those Chromium FATALs in libEGL (`ro.hardware.egl` empty in the guest).
After the fix, launch logs show, in order: provider verified → installed →
single-process switch → `WebViewFactory: Loading com.android.webview` →
Chromium loads → **ChatActivity starts** (binder `start …ChatActivity`,
`handleLaunchActivity`) and stays alive. `pd-doctor` still prints its
hard-coded `[MISSING] WebView` — ignore it, trust the log (see plan).
Remaining harness limit, stated plainly: the guest frame dump only captures
the main GL surface (s0), so ChatActivity/dialog *surfaces* don't appear in
PNGs (dialog proven by `window root 1 was added` log line) — visual chat
rendering in-guest remains unproven; on a real phone the WebView path is
standard Android. Server logic is JVM-proven (8/8 tests), the served UI is
Chromium-proven from v1.0's desktop/mobile rung.

### v1.1 guest evidence
- `pd-fast`: redesigned main screen renders + OCR (toolbar, hero, rows).
- `pd-click` Start (214,620): flips to **● Running · 8787**, primary URL switches.
- `pd-click` Port/Settings row (210,745): **Settings screen** renders (port
  field/helper, save button, switches) — downstream navigation proof.
- `pd-click` address row (360,1125): modal window added in guest log.
- Local kit-copy patches used (harness only): pd-click quoting fix, 25 s
  settle, MangoHud-off exports.

---

## v1.2.0 — welcome/mic/files/share round

Feedback: *"Welcome message doesn't go away, covers the chat. Mic permission
waits then errors and the error stays. Browser blocks mic/camera somehow.
Give in-app camera/mic access. File browser of the phone, publicly
accessible with permission. Share files to TinyHero and get a download URL.
First page is messy — give a big Start button."*

- **Welcome**: first-run modal `<dialog>` removed from the shared web UI.
  A name is auto-generated (editable anytime in the sidebar), with a short
  auto-dismissing toast (Change-name action). Verified by the browser shoot
  (13/13) re-run against the new flow.
- **Mic permission that waits**: Android `ChatActivity` pre-requests mic
  permission with a rationale dialog *before* the page can race it; the web
  side retries `getUserMedia` (3 attempts, permission-state aware) and shows
  only auto-dismissing snackbars — no stuck modal error. Main-screen
  **Mic test** (record→play back), **Camera** and **Video** quick actions
  give native, browser-independent access, each with its own rationale +
  permission flow.
- **Big Start button**: hero buttons restacked full-width — 72dp primary
  Start/Stop dominates the first screen (guest-verified tap → Running).
- **Phone files**: shared root is selectable in Settings — private app
  folder (default), **whole phone storage** (Android all-files access via
  system settings), or a **chosen folder** (SAF tree picker, persisted URI
  permission, document-id→path conversion in pure `FileRootUtil`, JVM-tested).
  Root switches live (`Store.setFilesRoot`); the file manager + uploads use
  it immediately. `MANAGE_EXTERNAL_STORAGE` is declared for the sideload
  grant flow — store builds would need the Play all-files declaration policy.
- **Share to TinyHero**: `ShareActivity` (ACTION_SEND/SEND_MULTIPLE) copies
  shared files into the shared root, starts the server if needed, and shows
  the LAN download URL + QR with Copy/Share/Open actions. Honest scope:
  "anywhere" = anywhere on the same Wi-Fi/hotspot/VPN network — a phone
  behind carrier NAT cannot mint a public-internet URL without a relay,
  and none is faked here.
- **Insecure-context help that doesn't block**: dismissible chat banner
  (Connect steps) replaces the old modal error dialog for browser mic/camera.

Guest evidence (v1.2): `pd-fast` renders the stacked hero (big Start,
Phone-access card); `pd-click` Start → *Running*; `pd-click` Port/Settings →
Settings screen. Mic-test tapped flow and ShareActivity intent delivery are
not exercisable headlessly (no intent injection; recorder needs hardware) —
stated limits, code paths reviewed + permission flows shared with the chat.

---

## v1.2.1 — native voice recording, phone-files hang fix, snackbar that dies

Feedback: *"Inside the app I still can't get microphone access (HTTP, not
HTTPS). Use something native for mic inside the chat. File browser: when I
grant all-files access the chat UI stops working. The snackbar/toast never
dies on mobile."*

- **Native voice notes in ChatActivity** (toolbar mic): rationale →
  runtime permission → `MediaRecorder` dialog with live timer → upload to
  the *current* room (room/name read from the page's localStorage) via
  TinyServer's chat-upload endpoint, delivered live over SSE. No WebView
  `getUserMedia`, no secure-context dependency — the reliable path on HTTP.
  The web mic button now also retries permission prompts (3 attempts,
  permission-state aware) and only ever shows auto-dismissing snackbars.
- **Whole-phone root hang**: `storageUsage()` walked the entire shared tree
  on *every* `/api/state` call — with Whole-phone-storage selected that froze
  chat load. Both servers now cache totals (30 s, async refresh on Android).
- **Snackbar that never dies**: the hidden state used
  `translateY(140%)`, which for a tall wrapped mobile snackbar still peeks
  above the viewport bottom. Now `240%` + `visibility:hidden` with a delayed
  visibility transition (and `pointer-events:none` while hidden), in both
  the desktop UI and the synced Android asset. (v1.2.0's APK predated this
  fix — upgrade to v1.2.1.)
- Guest evidence: build + 10/10 JVM tests; PenguDroid main renders and the
  big Start button flips to Running on the final build. Native recording
  needs a real microphone — real-device rung, stated.
