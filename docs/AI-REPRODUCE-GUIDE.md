# AI reproduce guide — rebuild & re-verify TinyHero from scratch

For an agent (or human) starting cold. Everything needed, in order. Total
time ≈ 3–5 min on a warm machine; unit tests ≈20 s, browser shoot ≈1 min.

## 0. Prerequisites

- Python 3.8+ (any OS; Termux on Android works)
- Optional, only for rung-3 screenshots: Playwright + Chromium
  (`pip install playwright && playwright install chromium`, plus OS libs via
  `python3 -m playwright install-deps chromium` on Linux)

No other dependencies. **Do not** `pip install -r` anything — there is none.

## 1. Run it

```bash
# Windows: double-click run.bat        macOS/Linux:
./run.sh                               # or:
python3 server.py                      # flags: --port 9000 --pin 1234 --open --no-qr
```

Expect the banner with every URL + a terminal QR. Open
`http://127.0.0.1:8787/` on the host (works with all radios off), give a name,
send a message to yourself. Scan the QR from a phone on the same Wi-Fi/hotspot
to see live sync. Files you upload land in `shared-files/`; chats persist in
`tinyhero.json` beside `server.py`.

## 2. Static rung (<5 s)

```bash
python3 -m py_compile server.py
python3 - <<'PY'
import re,pathlib
s=pathlib.Path("server.py").read_text()
js=re.search(r"<script>\n(.*?)</script>", s, re.S).group(1)
pathlib.Path("/tmp/app.js").write_text(js)
assert "__JS" not in s and "__BODY__" not in s, "unexpanded template marker!"
import server
print(len(server.INDEX_HTML.encode()), len(server.INDEX_GZ))  # ~97.5 KB / ~27 KB
PY
node --check /tmp/app.js   # if node exists; else skip (browser rung covers it)
```

## 3. Unit rung (~20 s)

```bash
python3 -m unittest discover -s tests -v
# expect: Ran 18 tests ... OK
```

Covers QR golden vector + OpenCV decode (skips cleanly without cv2), SSE to
two subscribers, chunked upload, Range, traversal, PIN, persistence.

QR deep-check (optional, needs the Nayuki oracle + cv2):
compare `server._qr_run(text)` against `QrCode.encode_segments(..., mask=0,
boostecl=False)` for payloads of 14…213 bytes — must be bit-identical.

## 4. Browser rung (~1 min, produces the screenshots)

```bash
python3 tools/shoot.py
# expect 13/13 PASS and fresh PNGs in docs/screenshots/
python3 tools/make_promos.py   # docs/promo/*.jpg + docs/social-preview.jpg
```

`shoot.py` seeds a demo dataset on a throwaway port, drives a desktop and a
Pixel-7-emulated context through the real UI (type, attach-upload, file
manager, QR decode of the screenshot, WebRTC call with fake media), and
fails loudly (non-zero exit) on any regression. If it fails at the
name-dialog tap on mobile emulation, check the emulation has a device
descriptor (`p.devices["Pixel 7"]`) — plain `is_mobile=True` with a manual
viewport misreports layout width in headless Chromium (a harness trap we hit;
the app bug it exposed — off-canvas overflow — is documented in the journey).

## 5. Manual smoke (60 s, catches what automation can't)

1. Start server on PC; phone joins the **hotspot** (not the home Wi-Fi).
2. Scan the QR for the hotspot address; send text + a photo both ways.
3. Toggle airplane mode on the phone, rejoin hotspot, confirm it reconnects.
4. Open `127.0.0.1` on the PC with Wi-Fi off — chat still loads.
5. Restart server with `--pin 1234`; phone must hit the lock screen, unlock
   with the PIN, and keep working after a phone-browser restart.
6. Voice note / call on `127.0.0.1` (same-device) — then, on the phone over
   Wi-Fi, add the address in `chrome://flags` (“Insecure origins treated as
   secure”) and retest the mic. This is rung 4; automation cannot prove it.

## 6. Publish a release (maintainer)

```bash
git init -b main && git add -A && git commit -m "feat: TinyHero v1.0.0 ..."
gh repo create tinyhero-chat --public --source=. --push \
  --description "One-file offline LAN chat & files (PC ↔ phone), QR connect, zero dependencies"
gh repo edit --add-topic lan,offline,chat,file-sharing,qr-code,webrtc,pwa,python
# release bundle:
mkdir -p dist/TinyHero && cp server.py run.bat run.ps1 run.sh README.md LICENSE dist/TinyHero/
(cd dist && zip -r TinyHero-v1.0.0.zip TinyHero && sha256sum TinyHero-v1.0.0.zip > SHA256SUMS.txt)
gh release create v1.0.0 dist/TinyHero-v1.0.0.zip dist/SHA256SUMS.txt \
  --title "TinyHero v1.0.0" --notes-file RELEASE_NOTES.md
```

Commit style in this repo follows the android-agent-skills convention:
`feat(scope): description` / `fix(scope): …` / `docs(scope): …`, one concern
per commit, no generated state (`tinyhero.json`, `shared-files/*` contents)
committed.

## 7. Where things live

| Need | File |
|---|---|
| Everything runtime | `server.py` (QR → store → HTTP → UI → main) |
| One-click launch | `run.bat` / `run.ps1` / `run.sh` |
| Tests | `tests/test_server.py`, `tools/shoot.py` |
| Artwork | `tools/make_promos.py`, `docs/screenshots/`, `docs/promo/` |
| Story / rationale / evidence | `docs/PROJECT-JOURNEY.md`, `IDEA-AND-PROCESS.md`, `TESTING.md`, `UI-DESIGN.md` |
