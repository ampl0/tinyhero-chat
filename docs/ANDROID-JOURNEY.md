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
