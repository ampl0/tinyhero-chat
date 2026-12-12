#!/usr/bin/env python3
"""TinyHero end-to-end browser shoot + interaction proof (Playwright).

Seeds a demo server, drives a desktop context and a mobile-emulated context
through the real UI: naming, sending text, uploading a photo, file manager,
Connect/QR view, and a WebRTC voice call between the two contexts.
Writes screenshots to docs/screenshots/ and prints PASS/FAIL evidence.

Usage: python3 tools/shoot.py [--port 18788]
Requires: pip install playwright && playwright install chromium (+ deps)
Exit code 0 only if every check passes.
"""
import argparse, hashlib, io, json, math, struct, subprocess, sys, time, urllib.request, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "docs" / "screenshots"
DEMO = Path("/tmp/opencode/tinyhero-demo")

RESULTS = []
def check(name, ok, extra=""):
    RESULTS.append((name, bool(ok)))
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {extra}", flush=True)

def http(method, path, body=None, raw=None):
    url = f"http://127.0.0.1:{PORT}{path}"
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, json.loads(r.read().decode() or "{}")

def make_photo(path):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (840, 520))
    px = img.load()
    for y in range(520):
        for x in range(840):
            px[x, y] = (int(90 + 120 * x / 840), int(70 + 130 * y / 520), 200)
    d = ImageDraw.Draw(img, "RGBA")
    d.ellipse([560, 40, 760, 240], fill=(255, 215, 90, 255))          # sun
    d.polygon([(0, 520), (260, 220), (520, 520)], fill=(60, 140, 120, 255))
    d.polygon([(320, 520), (620, 300), (840, 520)], fill=(40, 110, 150, 255))
    d.text((36, 36), "Trip 2026 — TinyHero demo photo", fill=(255, 255, 255, 255))
    img.save(path)
    return path

def make_voice(path):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
        frames = b"".join(struct.pack("<h", int(9000 * math.sin(2 * math.pi * 440 * i / 22050)))
                          for i in range(22050 * 2))
        w.writeframes(frames)
    return path

def seed():
    http("POST", "/api/rooms", {"name": "Family"})
    http("POST", "/api/rooms", {"name": "Trip planning"})
    def msg(room, user, text="", file_path=None):
        p = f"/api/upload?dir=Trip%202026&name={Path(file_path).name}" if file_path else None
        if file_path:
            _st, up = http("PUT", p, raw=Path(file_path).read_bytes())
            http("POST", "/api/messages/file", {"room": room, "path": up["path"],
                                               "userId": user[0], "userName": user[1]})
        else:
            http("POST", "/api/messages", {"room": room, "userId": user[0], "userName": user[1], "text": text})
    ana, sam = ("ana-phone", "Ana"), ("sam-pc", "Sam")
    msg("general", ana, "Landed! ✈️ TinyHero works with zero internet?")
    msg("general", sam, "It does — this server is running locally. Watch this photo sync to your phone:")
    msg("general", ana, file_path=make_photo(DEMO / "sunset.png"))
    msg("general", sam, "And a voice note (recorded file, plays anywhere):")
    msg("general", sam, file_path=make_voice(DEMO / "voice-note.wav"))
    msg("family", ana, "Dinner at 8? 🍝 I uploaded the menu to Files.")
    msg("trip-planning", sam, "Itinerary v3 is in Files → Trip 2026.")
    # file-manager content (folder may already exist from chat uploads above)
    try:
        http("POST", "/api/fs/mkdir", {"path": "", "name": "Trip 2026"})
    except Exception:
        pass
    http("PUT", "/api/upload?dir=Trip%202026&name=itinerary.txt",
         raw=b"TinyHero Trip 2026 itinerary\nDay 1: arrive, sunset photo\nDay 2: mountains\n")
    http("PUT", "/api/upload?dir=Trip%202026&name=budget-notes.md",
         raw=b"# Budget\n\nFuel, food, ferry - all shared in chat.\n")
    http("PUT", "/api/upload?name=packing-list.txt", raw=b"charger, passport, sunscreen, TinyHero cable\n")

def wait_health(timeout=15):
    end = time.time() + timeout
    while time.time() < end:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=2)
            return True
        except Exception:
            time.sleep(0.2)
    return False

def main():
    global PORT
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=18788)
    ap.add_argument("--keep", action="store_true", help="leave demo server running")
    args = ap.parse_args()
    PORT = args.port
    SHOTS.mkdir(parents=True, exist_ok=True)
    DEMO.mkdir(parents=True, exist_ok=True)
    for f in ("state.json",):
        (DEMO / f).unlink(missing_ok=True)
    import shutil
    shutil.rmtree(DEMO / "files", ignore_errors=True)
    proc = subprocess.Popen([sys.executable, str(ROOT / "server.py"), "--port", str(PORT),
                             "--dir", str(DEMO / "files"), "--state", str(DEMO / "state.json"), "--no-qr"],
                            cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        check("server starts + health", wait_health())
        seed()
        from playwright.sync_api import sync_playwright
        errors = []
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox", "--use-fake-device-for-media-stream",
                                              "--use-fake-ui-for-media-stream"])
            # ---- PC context ----
            pc = browser.new_context(viewport={"width": 1440, "height": 900})
            page = pc.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.goto(f"http://127.0.0.1:{PORT}/")
            page.wait_for_selector("#meName")
            page.evaluate("()=>{const el=document.querySelector('#meName');el.value='Sam';el.dispatchEvent(new Event('change',{bubbles:true}));}")
            page.wait_for_timeout(400)
            page.wait_for_selector("#messages .msg-row", timeout=10000)
            page.locator(".room-item", has_text="General").first.click()
            page.wait_for_timeout(700)
            check("PC: seeded messages rendered", page.locator("#messages .msg-row").count() >= 5)
            check("PC: photo + audio rendered inline",
                  page.locator("#messages img.thumb").count() >= 1 and page.locator("#messages audio").count() >= 1)
            page.wait_for_timeout(3000)  # let the welcome toast expire (clean gallery shots)
            page.evaluate("()=>document.querySelector('#snackbar')?.classList.remove('show')")
            page.screenshot(path=str(SHOTS / "desktop-chat.png"))

            # ---- phone context (emulated) ----
            mob = browser.new_context(**p.devices["Pixel 7"])
            mpage = mob.new_page()
            mpage.on("pageerror", lambda e: errors.append("mobile: " + str(e)))
            mpage.goto(f"http://127.0.0.1:{PORT}/")
            mpage.wait_for_selector("#meName")
            mpage.evaluate("()=>{const el=document.querySelector('#meName');el.value='Ana';el.dispatchEvent(new Event('change',{bubbles:true}));}")
            mpage.wait_for_timeout(400)
            mpage.wait_for_selector("#messages .msg-row", timeout=10000)
            # phone auto-opens the most-recent room; go Back, then open General (real user flow)
            mpage.click("#backBtn")
            mpage.locator(".room-item", has_text="General").first.click()
            mpage.wait_for_timeout(700)
            check("Phone: same chat synced (photo visible)", mpage.locator("#messages img.thumb").count() >= 1)
            mpage.wait_for_timeout(3000)  # welcome toast expired - clean shot
            mpage.evaluate("()=>document.querySelector('#snackbar')?.classList.remove('show')")
            mpage.wait_for_timeout(600)  # let the snackbar slide-down transition finish
            mpage.screenshot(path=str(SHOTS / "mobile-chat-top.png"))

            # ---- PC sends through the real UI; phone receives ----
            page.fill("#input", "Hello from the PC via UI ✓ synced live")
            page.keyboard.press("Enter")
            mpage.wait_for_selector('#messages .msg-row[data-id] >> text=synced live', timeout=8000)
            check("PC→Phone live text sync via UI", True)

            # ---- phone uploads a photo through attach menu; PC receives ----
            shot2 = make_photo(DEMO / "from-phone.png")
            mpage.click("#attachBtn")
            mpage.click("#photoBtn")
            mpage.set_input_files("#fileInput", str(shot2))
            page.wait_for_selector('#messages img.thumb >> nth=-1', timeout=8000)
            page.wait_for_timeout(1200)
            n_img = page.locator("#messages img.thumb").count()
            check("Phone→PC photo upload via UI", n_img >= 2, f"thumbs={n_img}")
            mpage.screenshot(path=str(SHOTS / "mobile-chat.png"))

            # ---- file manager (PC) ----
            page.click("#filesNavBtn")
            page.wait_for_selector("#fmList .frow", timeout=8000)
            page.wait_for_timeout(500)
            page.screenshot(path=str(SHOTS / "desktop-files.png"))
            check("Files view lists seeded folders/files", page.locator("#fmList .frow").count() >= 2)
            page.locator('#fmList .fname', has_text='Trip 2026').first.click()
            page.wait_for_timeout(600)
            check("Files: folder navigation works", page.locator("#fmList .frow").count() >= 3)

            # ---- connect / QR (PC) ----
            page.click("#connectNavBtn")
            page.wait_for_selector("#urlList .url-row", timeout=8000)
            page.wait_for_function("document.querySelector('#qrImg').naturalWidth>0")
            page.screenshot(path=str(SHOTS / "desktop-connect.png"))
            qr_bytes = page.locator("#qrImg").screenshot()
            decoded = ""
            try:
                import cv2, numpy as np
                arr = cv2.imdecode(np.frombuffer(qr_bytes, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                decoded, _p, _ = cv2.QRCodeDetector().detectAndDecode(arr)
            except Exception as e:
                decoded = f"decode-error: {e}"
            check("QR screenshot decodes to server URL", decoded.startswith("http"), decoded[:60])

            # ---- WebRTC voice call PC -> Phone (both localhost = secure ctx) ----
            page.goto(f"http://127.0.0.1:{PORT}/#room=general")
            # hash-only nav may not reload: return to Chats view explicitly (state may be hidden)
            page.click("#filesNavBtn"); page.click("#connectNavBtn")
            page.evaluate("document.querySelectorAll('#bottombar button')[0]?.click()")
            page.wait_for_selector("#messages .msg-row", timeout=10000)
            page.wait_for_timeout(1500); mpage.wait_for_timeout(1500)  # presence heartbeats
            page.click("#voiceCallBtn")
            try:
                mpage.wait_for_selector("#callOverlay:not(.hidden)", timeout=10000)
                check("Incoming call rings on phone", True)
                mpage.click("#acceptBtn")
                page.wait_for_selector("#callOverlay:not(.hidden)")
                page.wait_for_function("()=>window.__t!==undefined || (typeof C!=='undefined' && C.pc && C.pc.connectionState==='connected')", timeout=15000)
                check("WebRTC voice call connected", True)
                page.wait_for_timeout(800)
                mpage.screenshot(path=str(SHOTS / "mobile-call.png"))
                page.screenshot(path=str(SHOTS / "desktop-call.png"))
                page.click("#hangupBtn")
                mpage.wait_for_selector("#callOverlay", state="hidden", timeout=8000)
                check("Hangup ends call on both sides", True)
            except Exception as e:
                check("WebRTC voice call flow", False, str(e)[:160])
            browser.close()
        bad = [e for e in errors if "favicon" not in e]
        check("no page/console errors in either browser", not bad, "; ".join(bad[:3])[:200])
    finally:
        if not args.keep:
            proc.terminate()
            try: proc.wait(timeout=5)
            except Exception: proc.kill()
    failed = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:", failed)
        return 1
    print("Screenshots:", sorted(p.name for p in SHOTS.glob("*.png")))
    return 0

PORT = 18788
if __name__ == "__main__":
    raise SystemExit(main())
