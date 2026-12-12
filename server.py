#!/usr/bin/env python3
"""
TinyHero — one-file, zero-dependency LAN superhero.

Run it, open the printed URL (or scan the QR) on your phone, chat + share
any file with your PC. Works fully offline: no internet, no account, no CDN,
no pip install. Python 3.8+ standard library only (Windows / macOS / Linux /
Android Termux).

Usage:
    python3 server.py [--port 8787] [--pin 1234] [--dir shared-files] [--open]
Env: TINYHERO_PORT, TINYHERO_PIN, TINYHERO_FILES, TINYHERO_STATE

How it stays "smart" on weird networks:
  * binds 0.0.0.0 and auto-skips occupied ports (8787 -> 8788 -> ...)
  * enumerates *every* IPv4 address (Wi-Fi, phone hotspot, USB tether,
    VPN, APIPA 169.254.x.x link-local) and prints all of them — pick the
    one your other device can reach
  * real-time sync via SSE with a polling fallback (some APs kill SSE)
  * downloads support HTTP Range, so video seeking / resume just works

Security model (honest): this is a trusted-LAN tool. Anyone who can reach
the URL can chat and see shared files. On public Wi-Fi use --pin.
"""
import argparse, base64, datetime as _dt, gzip, hashlib, json, mimetypes
import os, queue, re, secrets, socket, socketserver, sys, threading, time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, quote, unquote

VERSION = "1.0.0"
APP = "TinyHero"
HERE = Path(__file__).resolve().parent
MAX_JSON = 1024 * 1024
MAX_MSG = 8000
KEEP_MSGS = 800          # per room, in memory + on disk
EVENT_LOG_MAX = 800

# ---------------------------------------------------------------- QR code
# Minimal QR encoder: byte mode, ECC level M, versions 1-10, fixed mask 0.
# (Any mask yields a valid symbol; decoders try all 8. Fixed mask keeps this
# ~150 lines instead of ~1200.) Algorithm cross-checked against Nayuki's
# qrcodegen (MIT) matrices and by decoding with OpenCV in the test-suite.
_QR_ECC = {1:(10,1), 2:(16,1), 3:(26,1), 4:(18,2), 5:(24,2),
           6:(16,4), 7:(18,4), 8:(22,4), 9:(22,5), 10:(26,5)}
_QR_TOTAL = {1:26, 2:44, 3:70, 4:100, 5:134, 6:172, 7:196, 8:242, 9:292, 10:346}
_QR_ALIGN = {1:[], 2:[6,18], 3:[6,22], 4:[6,26], 5:[6,30], 6:[6,34],
             7:[6,22,38], 8:[6,24,42], 9:[6,26,46], 10:[6,28,50]}
_QR_REM = {1:0, 2:7, 3:7, 4:7, 5:7, 6:7, 7:0, 8:0, 9:0, 10:0}

def _gf_mul(x, y):
    z = 0
    for i in range(7, -1, -1):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        if (y >> i) & 1:
            z ^= x
    return z

def _rs_divisor(deg):
    result = [0] * (deg - 1) + [1]
    root = 1
    for _ in range(deg):
        for j in range(len(result)):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < len(result):
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result

def _rs_remainder(data, div):
    result = [0] * len(div)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i in range(len(div)):
            result[i] ^= _gf_mul(div[i], factor)
    return result

def _qr_format_bits(mask):
    data = (0b00 << 3) | mask                    # ECC M = 00
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ (((rem >> 9) & 1) * 0x537)
    return ((data << 10) | rem) ^ 0x5412

def _qr_run(text):
    raw = text.encode("utf-8")
    chosen = None
    for v in range(1, 11):
        ecc, nblocks = _QR_ECC[v]
        data_cw = _QR_TOTAL[v] - ecc * nblocks
        cap = (data_cw * 8 - (4 + (16 if v == 10 else 8))) // 8
        if len(raw) <= cap:
            chosen = (v, ecc, nblocks, data_cw)
            break
    if not chosen:
        raise ValueError("text too long for QR v10-M byte mode")
    v, ecc, nblocks, data_cw = chosen
    # ---- bit stream ----
    bits = []
    def put(val, n):
        for i in range(n - 1, -1, -1):
            bits.append((val >> i) & 1)
    put(0b0100, 4)
    put(len(raw), 16 if v == 10 else 8)
    for b in raw:
        put(b, 8)
    cap_bits = data_cw * 8
    put(0, min(4, cap_bits - len(bits)))          # terminator
    while len(bits) % 8:
        bits.append(0)
    codewords = []
    for i in range(0, len(bits), 8):
        byte = 0
        for bit in bits[i:i+8]:
            byte = (byte << 1) | bit
        codewords.append(byte)
    for k in range(data_cw - len(codewords)):
        codewords.append(0xEC if k % 2 == 0 else 0x11)
    # ---- blocks + ECC + interleave ----
    short_len = data_cw // nblocks
    n_long = data_cw % nblocks
    block_lens = [short_len] * (nblocks - n_long) + [short_len + 1] * n_long
    div = _rs_divisor(ecc)
    blocks, eccs, pos = [], [], 0
    for blen in block_lens:
        blk = codewords[pos:pos+blen]; pos += blen
        blocks.append(blk); eccs.append(_rs_remainder(blk, div))
    final = []
    for i in range(max(block_lens)):
        for blk in blocks:
            if i < len(blk):
                final.append(blk[i])
    for i in range(ecc):
        for eb in eccs:
            final.append(eb[i])
    bitstream = []
    for b in final:
        for i in range(7, -1, -1):
            bitstream.append((b >> i) & 1)
    bitstream += [0] * _QR_REM[v]
    # ---- matrix ----
    size = v * 4 + 17
    m = [[None] * size for _ in range(size)]
    def setf(x, y, val):
        if 0 <= x < size and 0 <= y < size:
            m[y][x] = val
    for i in range(size):                          # timing
        setf(i, 6, i % 2 == 0); setf(6, i, i % 2 == 0)
    for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):   # finders
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                d = max(abs(dx), abs(dy))
                setf(cx + dx, cy + dy, d != 2 and d != 4)
    cen = _QR_ALIGN[v]                             # alignment
    for a in cen:
        for b in cen:
            if (a == cen[0] and b == cen[0]) or (a == cen[0] and b == cen[-1]) \
               or (a == cen[-1] and b == cen[0]):
                continue
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    setf(a + dx, b + dy, max(abs(dx), abs(dy)) != 1)
    # reserve format + version areas (never overwrite timing row/col 6)
    for i in list(range(6)) + [7, 8]:
        setf(8, i, False); setf(i, 8, False)
    for i in range(8):
        setf(size - 1 - i, 8, False); setf(8, size - 1 - i, False)
    setf(8, size - 8, True)                        # dark module
    if v >= 7:
        for y in range(6):
            for x in range(3):
                setf(size - 11 + x, y, False); setf(y, size - 11 + x, False)
    # place data (mask 0: flip where (x+y) even)
    idx = 0
    right = size - 1
    while right >= 1:
        if right == 6:
            right = 5
        upward = ((right + 1) & 2) == 0
        for vert in range(size):
            for j in range(2):
                x = right - j
                y = size - 1 - vert if upward else vert
                if m[y][x] is None:
                    bit = bitstream[idx] if idx < len(bitstream) else 0
                    idx += 1
                    if (x + y) % 2 == 0:
                        bit ^= 1
                    m[y][x] = bool(bit)
        right -= 2
    # format bits (mask 0)
    fb = _qr_format_bits(0)
    def gbit(bits_, i):
        return bool((bits_ >> i) & 1)
    for i in range(6):
        setf(8, i, gbit(fb, i))
    setf(8, 7, gbit(fb, 6)); setf(8, 8, gbit(fb, 7)); setf(7, 8, gbit(fb, 8))
    for i in range(9, 15):
        setf(14 - i, 8, gbit(fb, i))
    for i in range(8):
        setf(size - 1 - i, 8, gbit(fb, i))
    for i in range(8, 15):
        setf(8, size - 15 + i, gbit(fb, i))
    setf(8, size - 8, True)
    if v >= 7:                                     # version bits
        rem = v
        for _ in range(12):
            rem = (rem << 1) ^ (((rem >> 11) & 1) * 0x1F25)
        vb = (v << 12) | rem
        for i in range(18):
            bit = gbit(vb, i)
            setf(size - 11 + i % 3, i // 3, bit)
            setf(i // 3, size - 11 + i % 3, bit)
    return ["".join("1" if c else "0" for c in row) for row in m]

def qr_svg(text, quiet=4):
    rows = _qr_run(text)
    n = len(rows) + quiet * 2
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
             f'shape-rendering="crispEdges"><rect width="{n}" height="{n}" fill="#fff"/>']
    for y, row in enumerate(rows):
        x = 0
        while x < len(row):
            if row[x] == "1":
                x2 = x
                while x2 < len(row) and row[x2] == "1":
                    x2 += 1
                parts.append(f'<rect x="{x+quiet}" y="{y+quiet}" width="{x2-x}" height="1"/>')
                x = x2
            else:
                x += 1
    parts.append("</svg>")
    return "".join(parts)

def qr_terminal(text):
    rows = _qr_run(text)
    q = 2
    grid = []
    blank = "0" * (len(rows[0]) + q * 2)
    grid += [blank] * q
    grid += ["0" * q + r + "0" * q for r in rows]
    grid += [blank] * q
    if len(grid) % 2:
        grid.append(blank)
    out = []
    for i in range(0, len(grid), 2):
        chars = []
        for a, b in zip(grid[i], grid[i+1]):
            chars.append("██" if a == "1" and b == "1" else
                         "▀ " if a == "1" else
                         "▄ " if b == "1" else "  ")
        out.append("".join(chars))
    return "\n".join(out)

# ---------------------------------------------------------------- helpers
def now_ts():
    return time.time()

def new_id():
    return uuid.uuid4().hex[:16]

def fmt_time(ts):
    return _dt.datetime.fromtimestamp(ts).strftime("%H:%M")

def sanitize_name(name, fallback="file"):
    """Keep a filename safe on every OS; preserve unicode letters."""
    name = (name or "").replace("\\", "/").split("/")[-1]
    name = re.sub(r'[\x00-\x1f\x7f<>:"|?*/]', "_", name).strip().strip(".")
    name = re.sub(r"\s+", " ", name)[:180].strip()
    return name or fallback

def mime_for(name, given=None):
    if given and given not in ("application/octet-stream", ""):
        return given.split(";")[0].strip()
    m, _ = mimetypes.guess_type(name)
    return m or "application/octet-stream"

def kind_for(mime, name=""):
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    return "file"

def human_size(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024

class ApiError(Exception):
    def __init__(self, status, msg):
        super().__init__(msg)
        self.status, self.msg = status, msg

# ---------------------------------------------------------------- store
class Store:
    """Rooms + messages, persisted as one small JSON file (atomic writes)."""
    def __init__(self, state_path, files_root):
        self.state_path = Path(state_path)
        self.files_root = Path(files_root)
        self.files_root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.rooms = {}          # id -> {id,name,created,messages:[...]}
        self.seq = 0
        self.events = []         # {seq,event} ring for polling fallback
        self.subscribers = []    # list of (queue, room_filter)
        self.presence = {}       # clientId -> {name,room,last,typing,typing_at}
        self.pin_hash = None
        self.load()

    # ---------- persistence ----------
    def load(self):
        data = None
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text("utf-8"))
            except Exception:
                data = None
        if data and isinstance(data.get("rooms"), dict) and data["rooms"]:
            self.rooms = data["rooms"]
            self.seq = int(data.get("seq", 0))
        else:
            self.rooms = {"general": self._blank_room("general", "General")}
            self.save()

    @staticmethod
    def _blank_room(rid, name):
        return {"id": rid, "name": name, "created": now_ts(), "messages": []}

    def save(self):
        with self.lock:
            payload = {"rooms": self.rooms, "seq": self.seq, "version": VERSION}
            tmp = self.state_path.with_suffix(".tmp")
            try:
                tmp.write_text(json.dumps(payload, ensure_ascii=False), "utf-8")
                os.replace(tmp, self.state_path)
            except OSError:
                pass

    # ---------- events (SSE live + polling log) ----------
    def broadcast(self, event):
        with self.lock:
            self.seq += 1
            rec = {"seq": self.seq, "event": event}
            self.events.append(rec)
            if len(self.events) > EVENT_LOG_MAX:
                self.events = self.events[-EVENT_LOG_MAX:]
            subs = list(self.subscribers)
        for q, _room in subs:
            try:
                q.put_nowait(rec)
            except queue.Full:
                pass

    def events_since(self, since):
        with self.lock:
            return [r for r in self.events if r["seq"] > since]

    # ---------- rooms / messages ----------
    def room_list(self):
        with self.lock:
            out = []
            for r in self.rooms.values():
                last = r["messages"][-1] if r["messages"] else None
                out.append({
                    "id": r["id"], "name": r["name"], "created": r["created"],
                    "count": len(r["messages"]),
                    "lastTs": last["ts"] if last else 0,
                    "lastText": (last.get("text") or
                                 ("📎 " + last["file"]["name"] if last.get("file") else ""))[:90] if last else "",
                })
            out.sort(key=lambda x: (-x["lastTs"], x["created"]))
            return out

    def get_room(self, rid):
        room = self.rooms.get(rid or "")
        if not room:
            raise ApiError(404, "Chat not found")
        return room

    def create_room(self, name):
        name = (name or "").strip()[:60] or "Chat"
        rid = re.sub(r"[^a-zA-Z0-9_-]", "-", name.lower()).strip("-") or new_id()
        with self.lock:
            base, n = rid, 2
            while rid in self.rooms:
                rid = f"{base}-{n}"; n += 1
            self.rooms[rid] = self._blank_room(rid, name)
            self.save()
            event = {"type": "room_created", "room": self.rooms[rid]["id"],
                     "data": {"id": rid, "name": name}}
        self.broadcast(event)
        return self.rooms[rid]

    def delete_room(self, rid):
        with self.lock:
            if rid not in self.rooms:
                raise ApiError(404, "Chat not found")
            del self.rooms[rid]
            if not self.rooms:
                self.rooms["general"] = self._blank_room("general", "General")
            self.save()
        self.broadcast({"type": "room_deleted", "room": rid, "data": {"id": rid}})

    def delete_all_rooms(self):
        with self.lock:
            self.rooms = {"general": self._blank_room("general", "General")}
            self.save()
        self.broadcast({"type": "all_deleted", "room": "", "data": {}})

    def clear_room(self, rid):
        with self.lock:
            room = self.get_room(rid)
            room["messages"] = []
            self.save()
        self.broadcast({"type": "room_cleared", "room": rid, "data": {"id": rid}})

    def add_message(self, room_id, user_id, user_name, text="", file=None, kind="text"):
        with self.lock:
            room = self.get_room(room_id)
            msg = {"id": new_id(), "room": room_id, "userId": user_id or "",
                   "userName": (user_name or "Guest").strip()[:40] or "Guest",
                   "text": (text or "")[:MAX_MSG], "kind": kind,
                   "file": file, "ts": now_ts(), "reactions": {}}
            room["messages"].append(msg)
            room["messages"] = room["messages"][-KEEP_MSGS:]
            self.save()
        self.broadcast({"type": "message", "room": room_id, "data": msg})
        return msg

    def room_messages(self, rid, after_ts=0, limit=300):
        with self.lock:
            msgs = self.get_room(rid)["messages"]
            if after_ts:
                msgs = [m for m in msgs if m["ts"] > after_ts]
            return msgs[-limit:]

    def find_message(self, mid):
        with self.lock:
            for room in self.rooms.values():
                for m in room["messages"]:
                    if m["id"] == mid:
                        return room, m
        return None, None

    def delete_message(self, mid):
        with self.lock:
            room, msg = self.find_message(mid)
            if not msg:
                raise ApiError(404, "Message not found")
            room["messages"] = [m for m in room["messages"] if m["id"] != mid]
            self.save()
            rid = room["id"]
        self.broadcast({"type": "message_deleted", "room": rid, "data": {"id": mid}})

    def react_message(self, mid, emoji, user_id):
        emoji = (emoji or "").strip()[:8]
        if not emoji:
            raise ApiError(400, "Missing emoji")
        with self.lock:
            room, msg = self.find_message(mid)
            if not msg:
                raise ApiError(404, "Message not found")
            users = msg.setdefault("reactions", {}).setdefault(emoji, [])
            if user_id in users:
                users.remove(user_id)
                if not users:
                    del msg["reactions"][emoji]
            else:
                users.append(user_id)
            self.save()
            data = {"id": mid, "reactions": msg["reactions"]}
            rid = room["id"]
        self.broadcast({"type": "reaction", "room": rid, "data": data})

    # ---------- presence ----------
    def heartbeat(self, client_id, name, room_id):
        if not client_id:
            return self.presence_list(room_id)
        changed = False
        with self.lock:
            cur = self.presence.get(client_id)
            sig = (name, room_id)
            if not cur or (cur.get("name"), cur.get("room")) != sig:
                changed = True
            self.presence[client_id] = {
                "id": client_id, "name": (name or "Guest")[:40], "room": room_id or "",
                "last": now_ts(), "typing": bool(cur and cur.get("typing")
                and now_ts() - cur.get("typing_at", 0) < 5)}
            if cur and cur.get("typing") and not self.presence[client_id]["typing"]:
                changed = True
        if changed:
            self.broadcast_presence(room_id)
        return self.presence_list(room_id)

    def set_typing(self, client_id, name, room_id, typing):
        if not client_id:
            return
        with self.lock:
            cur = self.presence.get(client_id, {})
            cur.update({"id": client_id, "name": (name or "Guest")[:40],
                        "room": room_id or "", "last": now_ts(),
                        "typing": bool(typing), "typing_at": now_ts()})
            self.presence[client_id] = cur
        self.broadcast({"type": "typing", "room": room_id or "",
                        "data": {"userId": client_id, "name": cur["name"],
                                 "typing": bool(typing)}})

    def presence_list(self, room_id=""):
        cutoff = now_ts() - 40
        with self.lock:
            dead = [cid for cid, p in self.presence.items() if p["last"] < cutoff]
            for cid in dead:
                del self.presence[cid]
            people = [dict(p) for p in self.presence.values()
                      if not room_id or p.get("room") == room_id]
            for p in people:
                if p.get("typing") and now_ts() - p.get("typing_at", 0) > 5:
                    p["typing"] = False
            return people

    def broadcast_presence(self, room_id=""):
        self.broadcast({"type": "presence", "room": room_id,
                        "data": {"people": self.presence_list(room_id),
                                 "all": self.presence_list("")}})

    # ---------- filesystem (shared-files/) ----------
    def safe_join(self, rel=""):
        rel = (rel or "").replace("\\", "/")
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if any(p == ".." for p in parts):
            raise ApiError(403, "Invalid path")
        root = self.files_root.resolve()
        target = (root / Path(*parts)).resolve() if parts else root
        if target != root and root not in target.parents:
            raise ApiError(403, "Invalid path")
        return target, "/".join(parts)

    def unique_target(self, target: Path):
        if not target.exists():
            return target
        stem, suffix, parent = target.stem, target.suffix, target.parent
        for n in range(2, 10000):
            cand = parent / f"{stem} ({n}){suffix}"
            if not cand.exists():
                return cand
        return parent / f"{stem}-{new_id()}{suffix}"

    def list_dir(self, rel=""):
        target, rel_norm = self.safe_join(rel)
        if not target.exists():
            target.mkdir(parents=True, exist_ok=True)
        if not target.is_dir():
            raise ApiError(400, "Not a folder")
        entries = []
        for child in target.iterdir():
            try:
                st = child.stat()
            except OSError:
                continue
            entries.append({
                "name": child.name, "path": (rel_norm + "/" + child.name).strip("/"),
                "type": "dir" if child.is_dir() else "file",
                "size": 0 if child.is_dir() else st.st_size,
                "mtime": st.st_mtime,
                "mime": mime_for(child.name) if child.is_file() else "",
            })
        entries.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
        return {"path": rel_norm, "entries": entries}

    def storage_usage(self):
        # Cached 30 s: walking a whole-phone root on every /api/state call froze the chat UI.
        now = time.time()
        cached = getattr(self, "_usage_cache", None)
        if cached is not None and now - getattr(self, "_usage_at", 0) < 30:
            return dict(cached)
        total, count = 0, 0
        for _root, _dirs, files in os.walk(self.files_root):
            for f in files:
                try:
                    total += (_path_join(_root, f)).stat().st_size
                    count += 1
                except OSError:
                    pass
        result = {"bytes": total, "files": count}
        self._usage_cache, self._usage_at = result, now
        return dict(result)

def _path_join(root, name):
    return Path(root) / name

# ---------------------------------------------------------------- network
def _ip_score(ip):
    if ip.startswith("192.168."):
        return 100
    if ip.startswith("10."):
        return 95
    if ip.startswith("172."):
        try:
            if 16 <= int(ip.split(".")[1]) <= 31:
                return 90
        except Exception:
            pass
        return 30
    if ip.startswith("100."):
        return 60        # CGNAT / Tailscale-style
    if ip.startswith("169.254."):
        return 40        # link-local: hotspot/USB with no DHCP — still usable
    return 10

def _ip_kind(ip):
    if ip.startswith("169.254."):
        return "link-local (hotspot / cable)"
    if ip.startswith("100."):
        return "overlay / VPN"
    if _ip_score(ip) >= 90:
        return "local network"
    return "network address"

def list_ipv4():
    ips = []
    try:                                   # primary route (no packet sent)
        for target in ("8.8.8.8", "1.1.1.1", "192.168.1.1"):
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                s.connect((target, 80))
                ip = s.getsockname()[0]
                if ip and ip != "0.0.0.0" and ip not in ips:
                    ips.append(ip)
            except OSError:
                pass
            finally:
                s.close()
    except Exception:
        pass
    try:                                   # hostname addresses
        host = socket.gethostname()
        for _fam, _t, _p, _c, sockaddr in socket.getaddrinfo(host, None):
            ip = sockaddr[0]
            if ":" not in ip and ip not in ips and ip != "127.0.0.1":
                ips.append(ip)
    except Exception:
        pass
    ips.sort(key=_ip_score, reverse=True)
    return ips

def lan_urls(port):
    urls = [{"label": "This device", "kind": "localhost — always works, no network needed",
             "url": f"http://127.0.0.1:{port}/", "local": True}]
    for ip in list_ipv4():
        urls.append({"label": ip, "kind": _ip_kind(ip),
                     "url": f"http://{ip}:{port}/", "local": False})
    return urls

# ---------------------------------------------------------------- web shell
ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 192 192">
<rect width="192" height="192" rx="44" fill="#6750a4"/>
<path d="M104 22 52 108h34l-14 62 66-92h-36l22-56z" fill="#fff"/>
</svg>"""

MANIFEST = {
    "name": "TinyHero — offline LAN chat & files", "short_name": "TinyHero",
    "start_url": "/", "scope": "/", "display": "standalone",
    "background_color": "#141218", "theme_color": "#6750a4",
    "description": "Chat and share files between your devices. Fully offline.",
    "icons": [{"src": "/icon.svg", "sizes": "any", "type": "image/svg+xml",
               "purpose": "any"}],
}

SW_JS = """
const CACHE = 'tinyhero-v1';
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.add('/')).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(
    ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (u.pathname.startsWith('/api/') || u.pathname.startsWith('/files/')) return;
  if (e.request.mode === 'navigate') {
    e.respondWith(fetch(e.request).then(r => {
      const copy = r.clone();
      caches.open(CACHE).then(c => c.put('/', copy));
      return r;
    }).catch(() => caches.match('/')));
  }
});
""".strip()

INDEX_GZ = None  # filled after INDEX_HTML is defined (bottom of file)

# ---------------------------------------------------------------- HTTP app
class HeroServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, store):
        self.store = store
        super().__init__(addr, Handler)

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (BrokenPipeError, ConnectionResetError)):
            return  # a phone closing SSE mid-stream is normal, not a crash
        super().handle_error(request, client_address)

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"TinyHero/{VERSION}"

    # ---------- plumbing ----------
    def setup(self):
        super().setup()
        try:
            self.request.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def log_message(self, fmt, *args):
        if os.environ.get("TINYHERO_VERBOSE"):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % args))

    @property
    def store(self):
        return self.server.store

    def authed(self):
        pin = self.store.pin_hash
        if not pin:
            return True
        if self.headers.get("X-TinyHero-Pin") == pin:
            return True
        cookie = self.headers.get("Cookie") or ""
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith("th_auth=") and part[8:] == pin:
                return True
        return False

    def require_auth(self):
        if not self.authed():
            raise ApiError(401, "Locked — enter the server PIN")

    def send_bytes(self, status, body, ctype="text/html; charset=utf-8", extra=None, head_only=False):
        if isinstance(body, str):
            body = body.encode("utf-8")
        headers = {"Content-Type": ctype, "Content-Length": str(len(body)),
                   "X-Content-Type-Options": "nosniff",
                   "Referrer-Policy": "no-referrer",
                   "Content-Security-Policy": "default-src 'none'; sandbox"}
        if extra:
            headers.update(extra)
        self.send_response(status)
        for k, val in headers.items():
            self.send_header(k, val)
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, exc):
        status = getattr(exc, "status", 500)
        msg = getattr(exc, "msg", None) or str(exc)
        try:
            self.send_json(status, {"error": msg})
        except (BrokenPipeError, ConnectionResetError):
            pass

    def read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_JSON:
            raise ApiError(413, "Request too large")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            raise ApiError(400, "Invalid JSON")

    def stream_body_to(self, out):
        """Stream an upload body (Content-Length or chunked) to file `out`."""
        total = 0
        if (self.headers.get("Transfer-Encoding") or "").lower() == "chunked":
            while True:
                line = self.rfile.readline(65536).strip()
                if not line:
                    continue
                try:
                    size = int(line.split(b";")[0], 16)
                except ValueError:
                    raise ApiError(400, "Bad chunked encoding")
                if size == 0:
                    while True:                    # trailing headers
                        t = self.rfile.readline(65536)
                        if t in (b"\r\n", b"\n", b""):
                            break
                    break
                remaining = size
                while remaining:
                    chunk = self.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise ApiError(400, "Upload interrupted")
                    out.write(chunk); total += len(chunk); remaining -= len(chunk)
                self.rfile.read(2)                 # CRLF after chunk
            return total
        remaining = int(self.headers.get("Content-Length") or 0)
        while remaining:
            chunk = self.rfile.read(min(1024 * 1024, remaining))
            if not chunk:
                raise ApiError(400, "Upload interrupted")
            out.write(chunk); total += len(chunk); remaining -= len(chunk)
        return total

    # ---------- GET ----------
    def do_GET(self):
        try:
            self.route_get(head_only=False)
        except ApiError as e:
            self.send_error_json(e)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:                     # noqa: BLE001
            sys.stderr.write(f"TinyHero error: {e!r}\n")
            self.send_error_json(e)

    def do_HEAD(self):
        try:
            self.route_get(head_only=True)
        except ApiError as e:
            self.send_error_json(e)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def route_get(self, head_only=False):
        parsed = urlparse(self.path)
        p = parsed.path
        q = parse_qs(parsed.query)
        store = self.store
        port = self.server.server_address[1]

        if p in ("/", "/index.html"):
            accept = self.headers.get("Accept-Encoding") or ""
            if INDEX_GZ and "gzip" in accept and not head_only:
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Encoding", "gzip")
                self.send_header("Content-Length", str(len(INDEX_GZ)))
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Content-Security-Policy",
                                 "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                                 "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                                 "media-src 'self' blob:; connect-src 'self'; "
                                 "worker-src 'self' blob:; manifest-src 'self'; "
                                 "frame-ancestors 'none'; base-uri 'self'")
                self.end_headers()
                self.wfile.write(INDEX_GZ)
            else:
                extra = {"Cache-Control": "no-cache",
                         "Content-Security-Policy":
                         "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                         "media-src 'self' blob:; connect-src 'self'; "
                         "worker-src 'self' blob:; manifest-src 'self'; "
                         "frame-ancestors 'none'; base-uri 'self'"}
                self.send_bytes(200, INDEX_HTML, extra=extra, head_only=head_only)
            return

        if p == "/manifest.webmanifest":
            self.send_json(200, MANIFEST); return
        if p == "/sw.js":
            self.send_bytes(200, SW_JS, "text/javascript; charset=utf-8",
                            {"Cache-Control": "no-cache"}); return
        if p == "/icon.svg":
            self.send_bytes(200, ICON_SVG, "image/svg+xml",
                            {"Cache-Control": "public, max-age=86400"}); return
        if p == "/qr.svg":
            self.require_auth()
            text = (q.get("text") or [""])[0][:400]
            if not text:
                raise ApiError(400, "Missing ?text=")
            svg = qr_svg(text)
            self.send_bytes(200, svg, "image/svg+xml",
                            {"Cache-Control": "private, max-age=300"}); return
        if p == "/api/health":
            self.send_json(200, {"ok": True, "version": VERSION, "app": APP,
                                 "locked": bool(store.pin_hash and not self.authed()), "pin": bool(store.pin_hash)})
            return

        self.require_auth()

        if p == "/api/netinfo":
            self.send_json(200, {"version": VERSION, "pin": bool(store.pin_hash), "urls": lan_urls(port),
                                 "storage": store.storage_usage()}); return
        if p == "/api/state":
            room_id = (q.get("room") or [""])[0]
            rooms = store.room_list()
            if not room_id and rooms:
                room_id = rooms[0]["id"]
            messages = store.room_messages(room_id) if room_id else []
            self.send_json(200, {"version": VERSION, "rooms": rooms,
                                 "room": room_id, "messages": messages,
                                 "presence": store.presence_list(""),
                                 "storage": store.storage_usage()}); return
        if p == "/api/messages":
            room_id = (q.get("room") or [""])[0]
            after = float((q.get("after") or ["0"])[0] or 0)
            limit = min(int((q.get("limit") or ["300"])[0] or 300), 1000)
            self.send_json(200, {"messages": store.room_messages(room_id, after, limit)}); return
        if p == "/api/presence":
            room_id = (q.get("room") or [""])[0]
            self.send_json(200, {"people": store.presence_list(room_id)}); return
        if p == "/api/poll":
            since = int((q.get("since") or ["0"])[0] or 0)
            self.send_json(200, {"seq": store.seq, "events": store.events_since(since)}); return
        if p == "/api/events":
            if head_only:
                raise ApiError(400, "Bad request")
            self.handle_sse((q.get("room") or [""])[0],
                            (q.get("clientId") or [""])[0],
                            (q.get("name") or [""])[0]); return
        if p == "/api/fs":
            rel = (q.get("path") or [""])[0]
            listing = store.list_dir(rel)
            listing["storage"] = store.storage_usage()
            self.send_json(200, listing); return
        if p.startswith("/files/"):
            self.serve_file(unquote(p[len("/files/"):]), q, head_only); return
        raise ApiError(404, "Not found")

    def handle_sse(self, room_id, client_id, name):
        self.close_connection = True
        q = queue.Queue(maxsize=2000)
        self.store.subscribers.append((q, room_id))
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if client_id:
                self.store.heartbeat(client_id, unquote(name or "Guest"), room_id)
            hello = {"seq": self.store.seq,
                     "event": {"type": "hello", "room": room_id,
                               "data": {"people": self.store.presence_list(room_id)}}}
            self.wfile.write(("data: " + json.dumps(hello) + "\n\n").encode())
            self.wfile.flush()
            while True:
                try:
                    rec = q.get(timeout=20)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n"); self.wfile.flush()
                    continue
                self.wfile.write(("data: " + json.dumps(rec) + "\n\n").encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            try:
                self.store.subscribers.remove((q, room_id))
            except ValueError:
                pass

    def serve_file(self, rel, q, head_only=False):
        target, _rel = self.store.safe_join(rel)
        if not target.is_file():
            raise ApiError(404, "File not found")
        st = target.stat()
        size = st.st_size
        name = target.name
        mime = mime_for(name)
        download = (q.get("dl") or [""])[0] == "1" or mime in (
            "text/html", "application/xhtml+xml", "image/svg+xml")
        etag = f'"{size:x}-{int(st.st_mtime):x}"'
        start, end, status = 0, size - 1, 200
        range_h = self.headers.get("Range") or ""
        if range_h.startswith("bytes=") and size:
            try:
                spec = range_h[6:].split(",")[0].strip()
                a, _, b = spec.partition("-")
                if a == "":
                    start = max(0, size - int(b))
                else:
                    start = int(a)
                    end = int(b) if b else size - 1
                end = min(end, size - 1)
                if start > end:
                    raise ValueError
                status = 206
            except (ValueError, IndexError):
                raise ApiError(416, "Invalid range")
        length = end - start + 1
        disp = f"{'attachment' if download else 'inline'}; filename*=UTF-8''{quote(name)}"
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", etag)
        self.send_header("Last-Modified", self.date_time_string(st.st_mtime))
        self.send_header("Content-Disposition", disp)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'none'; sandbox")
        self.send_header("Cache-Control", "private, max-age=60")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if head_only:
            return
        with open(target, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(1024 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    # ---------- POST ----------
    def do_POST(self):
        try:
            self.route_post()
        except ApiError as e:
            self.send_error_json(e)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:                     # noqa: BLE001
            sys.stderr.write(f"TinyHero error: {e!r}\n")
            self.send_error_json(e)

    def route_post(self):
        parsed = urlparse(self.path)
        p = parsed.path
        q = parse_qs(parsed.query)
        store = self.store

        if p == "/api/unlock":
            body = self.read_json()
            pin = str(body.get("pin") or "")
            if not store.pin_hash:
                self.send_json(200, {"ok": True}); return
            digest = hashlib.sha256(pin.encode()).hexdigest()
            if digest != store.pin_hash:
                raise ApiError(401, "Wrong PIN")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie",
                             f"th_auth={digest}; Path=/; HttpOnly; SameSite=Strict; Max-Age=2592000")
            body_out = b'{"ok": true}'
            self.send_header("Content-Length", str(len(body_out)))
            self.end_headers(); self.wfile.write(body_out); return

        self.require_auth()

        if p == "/api/upload":
            self.handle_upload(q); return

        body = self.read_json()

        if p == "/api/rooms":
            room = store.create_room(str(body.get("name") or "Chat"))
            self.send_json(201, {"id": room["id"], "name": room["name"]}); return
        if p == "/api/rooms/delete":
            store.delete_room(str(body.get("id") or "")); self.send_json(200, {"ok": True}); return
        if p == "/api/rooms/clear":
            store.clear_room(str(body.get("id") or "")); self.send_json(200, {"ok": True}); return
        if p == "/api/rooms/delete-all":
            store.delete_all_rooms(); self.send_json(200, {"ok": True}); return
        if p == "/api/messages":
            text = str(body.get("text") or "")
            if not text.strip():
                raise ApiError(400, "Empty message")
            msg = store.add_message(str(body.get("room") or ""),
                                    str(body.get("userId") or ""),
                                    str(body.get("userName") or "Guest"),
                                    text=text)
            self.send_json(201, msg); return
        if p == "/api/messages/file":
            room_id = str(body.get("room") or "")
            fpath, frel = store.safe_join(str(body.get("path") or ""))
            if not fpath.is_file():
                raise ApiError(404, "File not found")
            st = fpath.stat()
            meta = {"path": frel, "name": fpath.name, "size": st.st_size,
                    "mime": mime_for(fpath.name)}
            msg = store.add_message(room_id, str(body.get("userId") or ""),
                                    str(body.get("userName") or "Guest"),
                                    text=str(body.get("text") or "")[:500],
                                    file=meta, kind=kind_for(meta["mime"], fpath.name))
            self.send_json(201, msg); return
        if p == "/api/messages/delete":
            store.delete_message(str(body.get("id") or "")); self.send_json(200, {"ok": True}); return
        if p == "/api/messages/react":
            store.react_message(str(body.get("id") or ""), str(body.get("emoji") or ""),
                                str(body.get("userId") or ""))
            self.send_json(200, {"ok": True}); return
        if p == "/api/typing":
            store.set_typing(str(body.get("userId") or ""), str(body.get("userName") or ""),
                             str(body.get("room") or ""), bool(body.get("typing")))
            self.send_json(200, {"ok": True}); return
        if p == "/api/presence":
            people = store.heartbeat(str(body.get("clientId") or ""),
                                     str(body.get("name") or "Guest"),
                                     str(body.get("room") or ""))
            self.send_json(200, {"people": people}); return
        if p == "/api/call":
            payload = body.get("payload")
            if len(json.dumps(payload or "")) > 70000:
                raise ApiError(413, "Signal too large")
            store.broadcast({"type": "call", "room": str(body.get("room") or ""),
                             "data": {"fromId": str(body.get("fromId") or ""),
                                      "fromName": str(body.get("fromName") or ""),
                                      "toId": str(body.get("toId") or ""),
                                      "kind": str(body.get("kind") or ""),
                                      "callKind": str(body.get("callKind") or "video"),
                                      "payload": payload}})
            self.send_json(200, {"ok": True}); return
        if p == "/api/fs/mkdir":
            parent, rel = store.safe_join(str(body.get("path") or ""))
            name = sanitize_name(str(body.get("name") or ""), "New folder")
            target = parent / name
            if target.exists():
                raise ApiError(409, "Already exists")
            target.mkdir(parents=True)
            store.broadcast({"type": "files", "room": "", "data": {}})
            self.send_json(201, {"path": (rel + "/" + name).strip("/")}); return
        if p == "/api/fs/delete":
            target, _ = store.safe_join(str(body.get("path") or ""))
            if target == store.files_root.resolve():
                raise ApiError(400, "Cannot delete the root folder")
            if not target.exists():
                raise ApiError(404, "Not found")
            if target.is_dir():
                import shutil; shutil.rmtree(target)
            else:
                target.unlink()
            store.broadcast({"type": "files", "room": "", "data": {}})
            self.send_json(200, {"ok": True}); return
        if p == "/api/fs/rename":
            target, rel = store.safe_join(str(body.get("path") or ""))
            if not target.exists():
                raise ApiError(404, "Not found")
            new_name = sanitize_name(str(body.get("name") or ""), target.name)
            dest = store.unique_target(target.parent / new_name) \
                if (target.parent / new_name).exists() and (target.parent / new_name) != target \
                else target.parent / new_name
            target.rename(dest)
            store.broadcast({"type": "files", "room": "", "data": {}})
            self.send_json(200, {"ok": True, "path": str(dest.relative_to(store.files_root.resolve())).replace(os.sep, "/")}); return
        raise ApiError(404, "Not found")

    def handle_upload(self, q):
        store = self.store
        dir_rel = (q.get("dir") or [""])[0]
        name = sanitize_name(unquote((q.get("name") or ["file"])[0]))
        room_id = (q.get("room") or [""])[0]
        in_chat = (q.get("chat") or ["0"])[0] == "1"
        given_mime = unquote((q.get("mime") or [""])[0])
        parent, rel = store.safe_join(dir_rel)
        if parent.exists() and not parent.is_dir():
            raise ApiError(400, "Not a folder")
        parent.mkdir(parents=True, exist_ok=True)
        tmp = parent / f".upload-{new_id()}.part"
        try:
            with open(tmp, "wb") as out:
                size = self.stream_body_to(out)
        except Exception:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        final = store.unique_target(parent / name)
        os.replace(tmp, final)
        final_rel = (rel + "/" + final.name).strip("/")
        mime = mime_for(final.name, given_mime)
        meta = {"path": final_rel, "name": final.name, "size": size, "mime": mime}
        result = {"ok": True, **meta}
        if in_chat and room_id:
            msg = store.add_message(room_id,
                                    unquote((q.get("userId") or [""])[0]),
                                    unquote((q.get("userName") or ["Guest"])[0]),
                                    text=unquote((q.get("text") or [""])[0]),
                                    file=meta, kind=kind_for(mime, final.name))
            result["message"] = msg
        store.broadcast({"type": "files", "room": room_id or "", "data": meta})
        self.send_json(201, result)

    # ---------- DELETE / PUT ----------
    def do_PUT(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/upload":
            try:
                self.require_auth()
                self.handle_upload(parse_qs(parsed.query))
            except ApiError as e:
                self.send_error_json(e)
            except (BrokenPipeError, ConnectionResetError):
                pass
        else:
            self.send_error_json(ApiError(404, "Not found"))

    def do_DELETE(self):
        try:
            self.require_auth()
            p = urlparse(self.path).path
            q = parse_qs(urlparse(self.path).query)
            store = self.store
            if p == "/api/rooms":
                store.delete_all_rooms()
            elif p.startswith("/api/rooms/"):
                store.delete_room(unquote(p[len("/api/rooms/"):]))
            elif p.startswith("/api/messages/"):
                store.delete_message(unquote(p[len("/api/messages/"):]))
            elif p == "/api/fs":
                target, _ = store.safe_join((q.get("path") or [""])[0])
                if target == store.files_root.resolve():
                    raise ApiError(400, "Cannot delete the root folder")
                if target.is_dir():
                    import shutil; shutil.rmtree(target)
                elif target.exists():
                    target.unlink()
                else:
                    raise ApiError(404, "Not found")
                store.broadcast({"type": "files", "room": "", "data": {}})
            else:
                raise ApiError(404, "Not found")
            self.send_json(200, {"ok": True})
        except ApiError as e:
            self.send_error_json(e)
        except (BrokenPipeError, ConnectionResetError):
            pass

# ---------------------------------------------------------------- main
def build_store(files_dir=None, state_path=None, pin=None):
    files_root = Path(files_dir or os.environ.get("TINYHERO_FILES") or (HERE / "shared-files"))
    state = Path(state_path or os.environ.get("TINYHERO_STATE") or (HERE / "tinyhero.json"))
    store = Store(state, files_root)
    pin = pin if pin is not None else os.environ.get("TINYHERO_PIN") or ""
    store.pin_hash = hashlib.sha256(pin.encode()).hexdigest() if pin else None
    return store

def make_server(store, host="0.0.0.0", port=8787):
    return HeroServer((host, int(port)), store)

def pick_server(store, host, port):
    tried = []
    for h in dict.fromkeys([host, "0.0.0.0", "127.0.0.1"]):
        if not h:
            continue
        for p in range(int(port), int(port) + 30):
            try:
                return HeroServer((h, p), store)
            except OSError as e:
                tried.append(f"{h}:{p} ({e.strerror or e})")
                if getattr(e, "errno", None) not in (98, 48, 10048):
                    break          # permission etc.: try next host, not next port
    raise OSError("Could not bind any port. Tried: " + "; ".join(tried[:6]))

def print_banner(server, store, no_qr=False):
    host, port = server.server_address[0], server.server_address[1]
    urls = lan_urls(port)
    remote = next((u for u in urls if not u["local"]), urls[0])
    print("=" * 62)
    print(f"  {APP} v{VERSION} — superhero LAN chat & files (fully offline)")
    print("=" * 62)
    print("  Open this on your phone / other device (same Wi-Fi or hotspot):")
    for u in urls:
        print(f"    {u['url']:<42} {u['kind']}")
    print(f"  Files folder : {store.files_root}")
    print(f"  Chats saved  : {store.state_path}")
    if store.pin_hash:
        print("  PIN lock     : ON — devices must enter the PIN once")
    else:
        print("  PIN lock     : off — anyone on this network can open it.")
        print("                 Re-run with --pin 1234 to lock it (public Wi-Fi!)")
    if not no_qr and not remote["local"]:
        print("\n  Scan with your phone camera:")
        try:
            print(qr_terminal(remote["url"]))
        except Exception:
            pass
        print(f"  {remote['url']}")
    print("\n  Press Ctrl+C to stop.\n")
    sys.stdout.flush()

def main(argv=None):
    ap = argparse.ArgumentParser(description="TinyHero — one-file offline LAN chat & file server")
    ap.add_argument("--port", type=int, default=int(os.environ.get("TINYHERO_PORT") or 8787))
    ap.add_argument("--host", default=os.environ.get("TINYHERO_HOST") or "0.0.0.0")
    ap.add_argument("--dir", default=None, help="shared files folder (default: ./shared-files)")
    ap.add_argument("--state", default=None, help="chats database file (default: ./tinyhero.json)")
    ap.add_argument("--pin", default=None, help="optional PIN lock for public Wi-Fi")
    ap.add_argument("--open", action="store_true", help="open the UI in the default browser")
    ap.add_argument("--no-qr", action="store_true", help="skip the terminal QR code")
    args = ap.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Windows consoles
    except Exception:
        pass
    store = build_store(args.dir, args.state, args.pin)
    try:
        server = pick_server(store, args.host, args.port)
    except OSError as e:
        print(f"Small setback: {e}", file=sys.stderr)
        print("Tip: close apps using the port, or run: python server.py --port 9000 --host 127.0.0.1",
              file=sys.stderr)
        return 2
    print_banner(server, store, no_qr=args.no_qr)
    if args.open:
        threading.Timer(0.6, lambda: __import__("webbrowser").open(
            f"http://127.0.0.1:{server.server_address[1]}/")).start()
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nSmall hero, big nap. Bye!")
    finally:
        server.shutdown(); server.server_close()
    return 0

INDEX_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#6750a4">
<meta name="description" content="TinyHero — chat and share any file between your devices. Fully offline, one file, no account.">
<title>TinyHero — offline LAN chat &amp; files</title>
<link rel="icon" href="/icon.svg">
<link rel="manifest" href="/manifest.webmanifest">
<style>
/* Material 3 semantic tokens (web). Reference → semantic roles, no literals in components. */
:root{
  --surface:#fef7ff; --surface-container:#f3edf7; --surface-container-high:#ece6f0;
  --on-surface:#1d1b20; --on-surface-var:#49454f; --outline:#79747e; --outline-var:#cac4d0;
  --primary:#6750a4; --on-primary:#ffffff; --primary-container:#eaddff; --on-primary-container:#22005d;
  --error:#b3261e; --on-error:#ffffff; --error-container:#f9dedc; --on-error-container:#93000a;
  --ok:#146c2e; --wallpaper:#e9e4f5; --bubble-other:#ffffff; --bubble-mine:#eaddff;
  --shadow:0 1px 2px rgba(29,27,32,.08),0 4px 16px rgba(29,27,32,.06);
  --radius-chip:10px;
  color-scheme:light;
}
@media (prefers-color-scheme:dark){
  :root{--surface:#141218; --surface-container:#211f26; --surface-container-high:#2b2930;
    --on-surface:#e6e0e9; --on-surface-var:#cac4d0; --outline:#938f99; --outline-var:#49454f;
    --primary:#d0bcff; --on-primary:#381e72; --primary-container:#4f378b; --on-primary-container:#eaddff;
    --error:#ffb4ab; --on-error:#690005; --error-container:#93000a; --on-error-container:#ffdad6;
    --ok:#7dd79a; --wallpaper:#191420; --bubble-other:#26232b; --bubble-mine:#4f378b; color-scheme:dark;}
}
body[data-theme="dark"]{--surface:#141218; --surface-container:#211f26; --surface-container-high:#2b2930;
  --on-surface:#e6e0e9; --on-surface-var:#cac4d0; --outline:#938f99; --outline-var:#49454f;
  --primary:#d0bcff; --on-primary:#381e72; --primary-container:#4f378b; --on-primary-container:#eaddff;
  --error:#ffb4ab; --on-error:#690005; --error-container:#93000a; --on-error-container:#ffdad6;
  --ok:#7dd79a; --wallpaper:#191420; --bubble-other:#26232b; --bubble-mine:#4f378b; color-scheme:dark;}
body[data-theme="light"]{--surface:#fef7ff; --surface-container:#f3edf7; --surface-container-high:#ece6f0;
  --on-surface:#1d1b20; --on-surface-var:#49454f; --outline:#79747e; --outline-var:#cac4d0;
  --primary:#6750a4; --on-primary:#ffffff; --primary-container:#eaddff; --on-primary-container:#22005d;
  --error:#b3261e; --error-container:#f9dedc; --on-error-container:#93000a;
  --ok:#146c2e; --wallpaper:#e9e4f5; --bubble-other:#ffffff; --bubble-mine:#eaddff; color-scheme:light;}
*{box-sizing:border-box}
html,body{height:100%;overflow:hidden}
body{margin:0;font:16px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans",sans-serif;
  background:var(--surface);color:var(--on-surface);-webkit-tap-highlight-color:transparent;overflow:hidden}
button{font:inherit;color:inherit;background:none;border:0;cursor:pointer}
input,textarea,select{font:inherit;color:inherit}
:focus-visible{outline:2px solid var(--primary);outline-offset:2px;border-radius:8px}
svg.ic{width:24px;height:24px;flex:none;stroke:currentColor;fill:none;stroke-width:2;stroke-linecap:round;stroke-linejoin:round}
svg.ic.sm{width:18px;height:18px}
.hidden{display:none!important}
.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
/* ---------- buttons (M3) ---------- */
.icon-btn{width:48px;height:48px;border-radius:50%;display:inline-flex;align-items:center;justify-content:center;color:var(--on-surface-var);position:relative}
.icon-btn:hover{background:var(--surface-container)}
.icon-btn:active{background:var(--surface-container-high)}
.icon-btn:disabled{opacity:.38;cursor:default;background:none}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;min-height:44px;padding:0 20px;
  border-radius:22px;font-weight:600;font-size:15px}
.btn.filled{background:var(--primary);color:var(--on-primary)}
.btn.filled:hover{filter:brightness(1.07)}
.btn.tonal{background:var(--primary-container);color:var(--on-primary-container)}
.btn.outlined{border:1px solid var(--outline-var);color:var(--primary);background:transparent}
.btn.danger{background:var(--error-container);color:var(--on-error-container)}
.btn:active{transform:scale(.98)}
.text-field{width:100%;background:var(--surface-container);border:0;border-bottom:1px solid var(--outline);
  border-radius:12px 12px 4px 4px;padding:13px 14px;font-size:16px}
.text-field:focus{outline:none;border-bottom:2px solid var(--primary)}
/* ---------- app frame ---------- */
#app{display:flex;height:100dvh}
#sidebar{width:336px;flex:none;background:var(--surface);border-right:1px solid var(--outline-var);
  display:flex;flex-direction:column;min-height:0;z-index:5}
.brand{display:flex;align-items:center;gap:10px;padding:14px 16px 8px}
.brand .logo{width:40px;height:40px;border-radius:12px;background:var(--primary);display:flex;align-items:center;justify-content:center;color:var(--on-primary)}
.brand .logo svg{width:24px;height:24px;fill:currentColor}
.brand h1{font-size:20px;margin:0;letter-spacing:.1px}
.brand .sub{font-size:12px;color:var(--on-surface-var);display:flex;align-items:center;gap:5px}
.dot{width:9px;height:9px;border-radius:50%;background:var(--ok);flex:none}
.dot.off{background:var(--error)}
.side-search{padding:6px 12px}
#roomList{flex:1;overflow-y:auto;padding:4px 6px;min-height:0}
.room-item{display:flex;gap:12px;width:100%;text-align:left;padding:10px 12px;border-radius:16px;align-items:center}
.room-item:hover{background:var(--surface-container)}
.room-item.active{background:var(--primary-container);color:var(--on-primary-container)}
.avatar{width:48px;height:48px;border-radius:50%;flex:none;display:flex;align-items:center;justify-content:center;
  color:#fff;font-weight:700;font-size:18px;background:var(--primary)}
.room-item .rmeta{flex:1;min-width:0}
.room-item .rname{display:block;font-weight:600;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.room-item .rlast{display:block;font-size:13px;color:var(--on-surface-var);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.room-item.active .rlast{color:inherit;opacity:.75}
.room-item .rtime{font-size:12px;color:var(--on-surface-var);text-align:right;flex:none}
.badge{background:var(--primary);color:var(--on-primary);border-radius:999px;min-width:22px;height:22px;
  display:inline-flex;align-items:center;justify-content:center;font-size:12px;font-weight:700;padding:0 6px}
.side-actions{display:flex;gap:8px;padding:10px 12px 4px}
.side-actions .btn{flex:1;padding:0 10px;font-size:14px}
.side-nav{padding:4px 12px 2px;display:flex;flex-direction:column}
.nav-row{display:flex;align-items:center;gap:14px;width:100%;text-align:left;padding:0 12px;min-height:48px;border-radius:14px;font-weight:500}
.nav-row:hover{background:var(--surface-container)}
.nav-row.active{background:var(--primary-container);color:var(--on-primary-container)}
.me-card{display:flex;align-items:center;gap:10px;margin:8px 12px calc(10px + env(safe-area-inset-bottom));
  padding:10px 12px;background:var(--surface-container);border-radius:18px}
.me-card .avatar{width:40px;height:40px;font-size:16px}
.me-card input{flex:1;min-width:0;background:none;border:0;font-weight:600;font-size:15px;padding:4px 2px}
.me-card input:focus{outline:none;border-bottom:2px solid var(--primary)}
.me-card .who{font-size:11px;color:var(--on-surface-var)}
/* ---------- main / chat ---------- */
#main{flex:1;min-width:0;display:flex;flex-direction:column;background:
  radial-gradient(circle at 1px 1px, rgba(103,80,164,.13) 1px, transparent 0) 0 0/22px 22px,
  linear-gradient(180deg,var(--wallpaper),var(--surface-container))}
#chatView{display:flex;flex-direction:column;height:100%;min-height:0}
header.appbar{display:flex;align-items:center;gap:4px;padding:6px 10px 6px calc(10px + env(safe-area-inset-left));
  background:var(--surface);border-bottom:1px solid var(--outline-var);min-height:64px;z-index:6}
.appbar .title-wrap{flex:1;min-width:0;padding-left:6px}
.appbar .room-title{font-weight:700;font-size:17px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.appbar .presence-line{font-size:13px;color:var(--on-surface-var);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.appbar .avatar{width:42px;height:42px;font-size:16px}
.mobile-only{display:none}
#searchBar{display:flex;align-items:center;gap:8px;padding:8px 14px;background:var(--surface-container)}
#searchBar input{flex:1;background:var(--surface);border:1px solid var(--outline-var);border-radius:999px;padding:9px 16px}
#messages{flex:1;overflow-y:auto;padding:14px 16px 8px;min-height:0;scroll-behavior:smooth}
.day-div{display:flex;justify-content:center;margin:16px 0 10px}
.day-div span{background:var(--surface-container-high);color:var(--on-surface-var);font-size:12px;font-weight:600;
  padding:4px 12px;border-radius:999px}
.msg-row{display:flex;margin:2px 0}
.msg-row.mine{justify-content:flex-end}
.bub{max-width:min(74%,620px);background:var(--bubble-other);border-radius:18px 18px 18px 6px;
  padding:8px 12px 6px;box-shadow:var(--shadow);position:relative;word-wrap:break-word}
.msg-row.mine .bub{background:var(--bubble-mine);border-radius:18px 18px 6px 18px;color:inherit}
.bub .sender{font-weight:700;font-size:13px;margin-bottom:1px}
.bub .txt{white-space:pre-wrap;overflow-wrap:anywhere}
.bub .txt a{color:var(--primary);text-decoration:underline;overflow-wrap:anywhere}
.bub .meta{display:flex;align-items:center;justify-content:flex-end;gap:4px;font-size:12px;color:var(--on-surface-var);margin-top:3px}
.msg-row.mine .meta .ticks{color:var(--primary);font-weight:700}
.bub .actions{position:absolute;top:-14px;display:none;gap:2px;background:var(--surface);
  border:1px solid var(--outline-var);border-radius:999px;padding:2px;box-shadow:var(--shadow);z-index:2}
.msg-row .bub:not(.mine-x) .actions{left:-6px}
.msg-row.mine .actions{right:-6px}
.msg-row:hover .actions,.msg-row:focus-within .actions{display:flex}
@media (hover:none){.msg-row .actions{display:none}.msg-row.acts-on .actions{display:flex}}
.bub .actions button{width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:16px}
.bub .actions button:hover{background:var(--surface-container)}
.reactions{display:flex;gap:6px;flex-wrap:wrap;margin-top:5px}
.react-chip{background:var(--surface-container-high);border-radius:999px;padding:2px 9px;font-size:13px;
  display:inline-flex;gap:4px;align-items:center;min-height:28px}
.react-chip.on{background:var(--primary-container);color:var(--on-primary-container);font-weight:700}
.bub img.thumb{display:block;max-width:340px;width:100%;height:auto;border-radius:12px;cursor:zoom-in;background:var(--surface-container)}
.bub video{display:block;width:min(360px,62vw);max-width:100%;border-radius:12px}
.bub audio{display:block;width:min(320px,60vw);max-width:100%}
.bub video{background:#000;max-height:300px}
.filecard{display:flex;align-items:center;gap:12px;text-decoration:none;color:inherit;min-width:min(300px,62vw)}
.filecard .fic{width:46px;height:46px;border-radius:13px;background:var(--primary-container);color:var(--on-primary-container);
  display:flex;align-items:center;justify-content:center;flex:none}
.filecard .fname{font-weight:600;overflow-wrap:anywhere}
.filecard .fsize{font-size:12px;color:var(--on-surface-var)}
.empty-chat{max-width:440px;margin:9vh auto 0;text-align:center;background:var(--surface);
  border-radius:24px;padding:28px 24px;box-shadow:var(--shadow)}
.empty-chat h2{margin:10px 0 6px;font-size:20px}
.empty-chat p{color:var(--on-surface-var);margin:0 0 16px}
#secureBanner{display:flex;gap:8px;align-items:center;margin:0 12px 8px;padding:9px 12px;background:var(--primary-container);color:var(--on-primary-container);border-radius:14px;font-size:13px;line-height:1.35}
#secureBanner .btn{min-height:36px;padding:0 14px;font-size:13px;flex:none}
#typingBar{min-height:22px;padding:0 18px;font-size:13px;color:var(--on-surface-var);display:flex;align-items:center;gap:7px}
.typing-dots{display:inline-flex;gap:3px}
.typing-dots i{width:6px;height:6px;border-radius:50%;background:var(--on-surface-var);animation:tblink 1.2s infinite}
.typing-dots i:nth-child(2){animation-delay:.15s}.typing-dots i:nth-child(3){animation-delay:.3s}
@keyframes tblink{0%,60%,100%{opacity:.3;transform:translateY(0)}30%{opacity:1;transform:translateY(-2px)}}
#jumpBtn{position:absolute;right:22px;bottom:118px;z-index:7;box-shadow:var(--shadow)}
#chatView{position:relative}
#dropHint{position:absolute;inset:10px;border:2.5px dashed var(--primary);border-radius:24px;z-index:30;
  background:color-mix(in srgb,var(--primary-container) 55%,transparent);display:flex;align-items:center;justify-content:center}
#dropHint .card{background:var(--surface);border-radius:20px;padding:22px 34px;text-align:center;font-weight:700;box-shadow:var(--shadow)}
#uploadTray{display:flex;flex-direction:column;gap:6px;padding:0 14px}
.up-row{display:flex;align-items:center;gap:10px;background:var(--surface);border:1px solid var(--outline-var);
  border-radius:14px;padding:8px 12px;font-size:13px;box-shadow:var(--shadow)}
.up-row .uname{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.up-row progress{width:130px;height:8px;accent-color:var(--primary)}
.up-row.err{border-color:var(--error);color:var(--on-error-container)}
/* composer */
#composer{display:flex;align-items:flex-end;gap:4px;padding:8px 12px calc(10px + env(safe-area-inset-bottom));
  background:transparent}
#composer .box{flex:1;display:flex;align-items:flex-end;background:var(--surface);border-radius:26px;
  border:1px solid var(--outline-var);box-shadow:var(--shadow);padding:2px 6px;min-height:52px}
#input{flex:1;border:0;background:none;resize:none;padding:13px 6px;max-height:130px;font-size:16px;line-height:1.35}
#input:focus{outline:none}
#sendBtn{background:var(--primary);color:var(--on-primary);width:52px;height:52px;border-radius:50%;
  display:flex;align-items:center;justify-content:center;flex:none;box-shadow:var(--shadow)}
#sendBtn:active{transform:scale(.94)}
.popover{position:absolute;z-index:40;background:var(--surface);border:1px solid var(--outline-var);
  border-radius:18px;box-shadow:0 8px 30px rgba(0,0,0,.18);padding:6px;min-width:210px}
.popover button{display:flex;align-items:center;gap:12px;width:100%;text-align:left;padding:11px 12px;border-radius:12px;min-height:44px}
.popover button:hover{background:var(--surface-container)}
.popover button.danger{color:var(--error)}
#emojiPanel{position:absolute;right:14px;bottom:86px;z-index:40;background:var(--surface);
  border:1px solid var(--outline-var);border-radius:20px;box-shadow:0 8px 30px rgba(0,0,0,.18);
  padding:12px;display:grid;grid-template-columns:repeat(8,44px);gap:2px;max-width:94vw}
#emojiPanel button{font-size:23px;width:44px;height:44px;border-radius:12px}
#emojiPanel button:hover{background:var(--surface-container)}
#recBar{display:flex;align-items:center;gap:12px;margin:0 14px 10px;padding:8px 10px 8px 16px;
  background:var(--error-container);color:var(--on-error-container);border-radius:999px}
#recBar .recdot{width:12px;height:12px;border-radius:50%;background:var(--error);animation:tblink 1s infinite}
#recBar .rectime{font-variant-numeric:tabular-nums;font-weight:700;flex:1}
/* ---------- files & connect views ---------- */
.sub-view{display:none;flex-direction:column;height:100%;min-height:0}
.sub-view.on{display:flex}
.page-head{display:flex;align-items:center;gap:6px;padding:6px 12px;background:var(--surface);
  border-bottom:1px solid var(--outline-var);min-height:64px;flex-wrap:wrap}
.page-head h2{margin:0;font-size:19px;flex:1;min-width:120px}
.page-head select{background:var(--surface-container);border:1px solid var(--outline-var);border-radius:10px;padding:9px}
.page-scroll{flex:1;overflow-y:auto;padding:14px;min-height:0}
#crumbs{display:flex;flex-wrap:wrap;gap:2px;align-items:center;margin-bottom:8px}
#crumbs button{padding:8px 12px;border-radius:999px;font-weight:600;color:var(--primary);min-height:40px}
#crumbs button:hover{background:var(--surface-container)}
#crumbs .sep{color:var(--on-surface-var)}
#storageBar{display:flex;align-items:center;gap:10px;font-size:13px;color:var(--on-surface-var);margin-bottom:10px}
#storageBar .bar{display:none}
#storageBar .bar i{display:block;height:100%;background:var(--primary);min-width:2px}
#fmList.rows{display:flex;flex-direction:column;gap:2px}
.frow{display:flex;align-items:center;gap:12px;padding:8px 10px;border-radius:16px}
.frow:hover{background:var(--surface-container)}
.frow .fic{width:46px;height:46px;border-radius:13px;background:var(--primary-container);color:var(--on-primary-container);
  display:flex;align-items:center;justify-content:center;flex:none}
.frow .fic.dir{background:var(--surface-container-high);color:var(--primary)}
.frow .fname{flex:1;min-width:0;text-align:left;padding:0}
.frow .fname b{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;font-weight:600}
.frow .fname span{font-size:12px;color:var(--on-surface-var)}
.frow .fact{display:flex;gap:0}
#fmList.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(158px,1fr));gap:10px}
#fmList.grid .frow{flex-direction:column;align-items:stretch;background:var(--surface);border:1px solid var(--outline-var);padding:14px 12px 8px;text-align:center}
#fmList.grid .fic{margin:0 auto}
#fmList.grid .fname{text-align:center}
#fmList.grid .fname b{white-space:normal;overflow-wrap:anywhere}
#fmList.grid .fact{justify-content:center}
.fm-empty{text-align:center;color:var(--on-surface-var);padding:56px 20px}
.fm-empty .big{font-size:44px;margin-bottom:8px}
.card{background:var(--surface);border:1px solid var(--outline-var);border-radius:20px;padding:18px;margin-bottom:14px}
.card h3{margin:0 0 8px;font-size:16px}
.card p{margin:6px 0;color:var(--on-surface-var)}
.card.warn{border-color:var(--error)}
.qr-wrap{display:flex;gap:18px;align-items:center;flex-wrap:wrap}
#qrImg{width:210px;height:210px;background:#fff;border-radius:16px;border:1px solid var(--outline-var);image-rendering:pixelated}
.qr-url{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:14px;overflow-wrap:anywhere;background:#fff;color:#111;border-radius:10px;padding:8px 12px;border:1px solid var(--outline-var)}
.url-row{display:flex;align-items:center;gap:10px;padding:10px 12px;border-radius:14px;width:100%;text-align:left}
.url-row:hover{background:var(--surface-container)}
.url-row.selected{background:var(--primary-container)}
.url-row .u{flex:1;min-width:0}
.url-row .u b{display:block;overflow-wrap:anywhere;font-family:ui-monospace,Menlo,monospace;font-size:14px}
.url-row .u span{font-size:12px;color:var(--on-surface-var)}
.kv{display:flex;justify-content:space-between;gap:16px;padding:7px 0;border-bottom:1px solid var(--outline-var);font-size:14px}
.kv:last-child{border-bottom:0}
.kv span:first-child{color:var(--on-surface-var)}
.tips{margin:6px 0 0;padding-left:20px;color:var(--on-surface-var)}
.tips li{margin:6px 0}
.tips b{color:var(--on-surface)}
code{background:var(--surface-container-high);padding:1px 6px;border-radius:6px;font-size:.92em}
/* ---------- bottom nav (mobile M3 navigation bar) ---------- */
#bottombar{display:none;position:fixed;left:0;right:0;bottom:0;z-index:50;background:var(--surface-container);
  padding:6px 8px calc(6px + env(safe-area-inset-bottom));border-top:1px solid var(--outline-var)}
#bottombar nav{display:flex}
#bottombar button{flex:1;display:flex;flex-direction:column;align-items:center;gap:2px;font-size:12px;
  font-weight:600;color:var(--on-surface-var);padding:2px 0 1px;min-height:52px}
#bottombar button .ind{border-radius:999px;padding:3px 16px;display:flex}
#bottombar button.active{color:var(--on-surface)}
#bottombar button.active .ind{background:var(--primary-container);color:var(--on-primary-container)}
/* ---------- dialogs, snackbar, lock, call ---------- */
dialog{border:0;border-radius:28px;padding:24px;background:var(--surface);color:var(--on-surface);
  box-shadow:0 12px 40px rgba(0,0,0,.3);max-width:min(92vw,480px);width:420px}
dialog::backdrop{background:rgba(20,16,30,.45)}
dialog h2{margin:0 0 8px;font-size:21px}
dialog p{color:var(--on-surface-var);margin:4px 0 14px}
dialog .rowbtns{display:flex;justify-content:flex-end;gap:8px;margin-top:18px;flex-wrap:wrap}
#lightbox{width:auto;max-width:94vw;padding:12px;text-align:center}
#lightbox img{max-width:90vw;max-height:78vh;border-radius:14px}
#snackbar{position:fixed;left:50%;transform:translate(-50%,240%);visibility:hidden;pointer-events:none;transition:transform .25s ease,visibility 0s linear .25s;bottom:18px;z-index:120;
  background:#322f35;color:#f5eff7;padding:12px 18px;border-radius:12px;box-shadow:0 8px 30px rgba(0,0,0,.35);
  max-width:min(92vw,520px);text-align:center;transition:transform .25s ease;font-size:14px}
#snackbar.show{transform:translate(-50%,0);visibility:visible;pointer-events:auto;transition:transform .25s ease}
#lockOverlay{position:fixed;inset:0;z-index:200;background:var(--wallpaper);display:flex;align-items:center;justify-content:center;padding:20px}
#lockOverlay .card{width:min(100%,380px);text-align:center;margin:0}
#lockOverlay input{text-align:center;font-size:22px;letter-spacing:6px;margin:12px 0}
#callOverlay{position:fixed;inset:0;z-index:150;background:#100d16;color:#f5eff7;display:flex;flex-direction:column}
#callOverlay .stage{flex:1;position:relative;min-height:0;background:#1d1a24}
#remoteVideo{position:absolute;inset:0;width:100%;height:100%;object-fit:contain;background:#000}
#localVideo{position:absolute;right:14px;bottom:14px;width:132px;height:176px;object-fit:cover;border-radius:16px;
  border:2px solid rgba(255,255,255,.35);background:#000;transform:scaleX(-1)}
#localVideo.no-video{display:none}
#callStatus{text-align:center;padding:12px;font-weight:700}
#callStatusBar{text-align:center;color:#c8c2d4;font-size:13px;padding:4px 8px 0}
#callWho{text-align:center;color:#c8c2d4;font-size:14px;padding-bottom:2px}
.call-btns{display:flex;justify-content:center;gap:14px;padding:10px 10px calc(14px + env(safe-area-inset-bottom))}
.cbtn{width:58px;height:58px;border-radius:50%;background:#322f35;color:#fff;display:flex;align-items:center;justify-content:center;flex-direction:column}
.cbtn small{font-size:9px}
.cbtn.off{background:#f9dedc;color:#93000a}
.cbtn.end{background:var(--error);color:#fff;width:68px}
.cbtn.accept{background:#146c2e;color:#fff;width:68px}
.avatar-ring{width:110px;height:110px;border-radius:50%;margin:12vh auto 8px;background:var(--primary-container);
  color:var(--on-primary-container);display:flex;align-items:center;justify-content:center;font-size:44px;font-weight:700}
/* ---------- responsive: adaptive list-detail ---------- */
@media (max-width:899px){
  .mobile-only{display:inline-flex}
  #app{display:block;position:relative}
  #sidebar{position:absolute;inset:0;width:auto;border-right:0;padding-bottom:74px}
  #main{position:absolute;inset:0;z-index:20;display:none}
  #app.chat-open #main{display:flex;animation:slideIn .22s ease}
  @keyframes slideIn{from{transform:translateX(26px);opacity:.35}to{transform:none;opacity:1}}
  #bottombar{display:block}
  .side-nav{display:none}
  .bub{max-width:85%}
  #snackbar{bottom:86px}
  #app.chat-open ~ #bottombar{display:none}
  #jumpBtn{bottom:128px}
}
@media (prefers-reduced-motion:reduce){
  *,*::before,*::after{animation-duration:.01ms!important;transition-duration:.01ms!important;scroll-behavior:auto!important}
}
</style>
</head>
<body>
<a class="sr-only" href="#messages">Skip to messages</a>
<div id="app">
  <!-- ================= SIDEBAR ================= -->
  <aside id="sidebar" aria-label="Chats">
    <div class="brand">
      <span class="logo" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M13 2 4.5 13.5H11L9.5 22 19 9.5h-6.5z"/></svg></span>
      <div>
        <h1>TinyHero</h1>
        <div class="sub"><span class="dot" id="serverDot"></span><span id="netLabel">connecting…</span></div>
      </div>
      <span style="flex:1"></span>
      <button class="icon-btn" id="themeBtn" aria-label="Switch theme" title="Theme">
        <svg class="ic" viewBox="0 0 24 24"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>
      </button>
    </div>
    <div class="side-search">
      <input class="text-field" id="roomSearch" type="search" placeholder="Search chats" aria-label="Search chats">
    </div>
    <nav id="roomList" aria-label="Chat list"></nav>
    <div class="side-actions">
      <button class="btn filled" id="newRoomBtn">
        <svg class="ic sm" viewBox="0 0 24 24"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
        New chat</button>
      <button class="btn tonal" id="deleteAllBtn" style="flex:.7">
        <svg class="ic sm" viewBox="0 0 24 24"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>
        Delete all</button>
    </div>
    <div class="side-nav">
      <button class="nav-row" id="filesNavBtn">
        <svg class="ic" viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>Files</button>
      <button class="nav-row" id="connectNavBtn">
        <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3zM21 14v.01M14 21v.01M18 18h3v3h-3z"/></svg>Connect · QR code</button>
    </div>
    <div class="me-card">
      <span class="avatar" id="meAvatar">?</span>
      <span style="flex:1;min-width:0">
        <span class="who">YOUR NAME</span>
        <input id="meName" aria-label="Your name" maxlength="40" autocomplete="off">
      </span>
      <span class="who" id="meOnline"></span>
    </div>
  </aside>

  <!-- ================= MAIN ================= -->
  <main id="main">
    <!-- CHAT VIEW -->
    <section id="chatView" aria-label="Chat">
      <header class="appbar">
        <button class="icon-btn mobile-only" id="backBtn" aria-label="Back to chat list">
          <svg class="ic" viewBox="0 0 24 24"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg>
        </button>
        <span class="avatar" id="roomAvatar">G</span>
        <div class="title-wrap">
          <div class="room-title" id="roomTitle">General</div>
          <div class="presence-line" id="presenceLine">…</div>
        </div>
        <button class="icon-btn" id="chatSearchBtn" aria-label="Search in this chat" title="Search in chat">
          <svg class="ic" viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        </button>
        <button class="icon-btn" id="voiceCallBtn" aria-label="Voice call" title="Voice call">
          <svg class="ic" viewBox="0 0 24 24"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.79 19.79 0 0 1 2.12 4.18 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/></svg>
        </button>
        <button class="icon-btn" id="videoCallBtn" aria-label="Video call" title="Video call">
          <svg class="ic" viewBox="0 0 24 24"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg>
        </button>
        <button class="icon-btn" id="roomMenuBtn" aria-label="Chat options" title="Chat options">
          <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="5" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><circle cx="12" cy="19" r="1.6" fill="currentColor" stroke="none"/></svg>
        </button>
      </header>
      <div id="searchBar" class="hidden">
        <svg class="ic sm" viewBox="0 0 24 24"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>
        <input id="msgSearch" type="search" placeholder="Search messages…" aria-label="Search messages">
        <span id="searchCount" style="font-size:13px;color:var(--on-surface-var)"></span>
        <button class="icon-btn" id="searchClose" aria-label="Close search">
          <svg class="ic" viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
        </button>
      </div>
      <div id="messages" tabindex="0" aria-label="Messages"></div>
      <div id="typingBar" aria-live="polite"></div>
      <div id="secureBanner" class="hidden" role="status">
        <span style="flex:1">🎙️ This address can't use mic/camera (browser secure-context rule). Allow it in 2 taps — steps in Connect.</span>
        <button class="btn filled" id="secureConnectBtn">How to allow</button>
        <button class="btn tonal" id="secureDismissBtn">Dismiss</button>
      </div>
      <button class="btn tonal hidden" id="jumpBtn">↓ Latest</button>
      <div id="uploadTray"></div>
      <div id="dropHint" class="hidden"><div class="card">Drop files here to send<br><span style="font-weight:400;color:var(--on-surface-var)">into this chat</span></div></div>
      <div id="recBar" class="hidden">
        <span class="recdot"></span><span class="rectime" id="recTime">0:00</span>
        <span style="font-size:13px">Recording voice…</span>
        <button class="icon-btn" id="recCancel" aria-label="Cancel recording">
          <svg class="ic" viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg></button>
        <button class="icon-btn" id="recSend" aria-label="Send voice message" style="background:var(--primary);color:var(--on-primary)">
          <svg class="ic" viewBox="0 0 24 24"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg></button>
      </div>
      <form id="composer" autocomplete="off">
        <div style="position:relative">
          <button type="button" class="icon-btn" id="attachBtn" aria-label="Attach">
            <svg class="ic" viewBox="0 0 24 24"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>
          </button>
          <div class="popover hidden" id="attachMenu" style="left:0;bottom:56px">
            <button type="button" id="photoBtn">
              <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>Photo or video</button>
            <button type="button" id="cameraBtn">
              <svg class="ic" viewBox="0 0 24 24"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>Camera</button>
            <button type="button" id="anyFileBtn">
              <svg class="ic" viewBox="0 0 24 24"><path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/></svg>Any file</button>
            <button type="button" id="folderBtn">
              <svg class="ic" viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>Whole folder</button>
          </div>
        </div>
        <div class="box">
          <textarea id="input" rows="1" placeholder="Message…" aria-label="Type a message"></textarea>
          <button type="button" class="icon-btn" id="emojiBtn" aria-label="Emoji">
            <svg class="ic" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><line x1="9" y1="9" x2="9.01" y2="9"/><line x1="15" y1="9" x2="15.01" y2="9"/></svg>
          </button>
        </div>
        <button type="submit" id="sendBtn" aria-label="Send message or record voice">
          <svg class="ic" id="sendIconMic" viewBox="0 0 24 24"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg>
          <svg class="ic hidden" id="sendIconSend" viewBox="0 0 24 24"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
        </button>
      </form>
      <div id="emojiPanel" class="hidden" role="group" aria-label="Emoji picker"></div>
      <div class="popover hidden" id="roomMenu" style="right:12px;top:64px">
        <button type="button" id="clearRoomBtn">Clear messages in this chat</button>
        <button type="button" id="deleteRoomBtn" class="danger">Delete this chat</button>
      </div>
    </section>

    <!-- FILES VIEW -->
    <section id="filesView" class="sub-view" aria-label="Files">
      <header class="page-head">
        <button class="icon-btn mobile-only" data-goto="chats" aria-label="Back">
          <svg class="ic" viewBox="0 0 24 24"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg></button>
        <h2>Files</h2>
        <select id="sortSel" aria-label="Sort files">
          <option value="name">Sorted: name</option>
          <option value="date-desc">Newest first</option>
          <option value="date-asc">Oldest first</option>
          <option value="size-desc">Largest first</option>
          <option value="size-asc">Smallest first</option>
        </select>
        <button class="icon-btn" id="viewModeBtn" aria-label="Toggle grid or list view" title="Grid / list">
          <svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/></svg>
        </button>
        <button class="icon-btn" id="newFolderBtn" aria-label="New folder" title="New folder">
          <svg class="ic" viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/><line x1="12" y1="10" x2="12" y2="16"/><line x1="9" y1="13" x2="15" y2="13"/></svg>
        </button>
        <button class="btn filled" id="fmUploadBtn">Upload</button>
      </header>
      <div class="page-scroll">
        <div id="crumbs"></div>
        <div id="storageBar"><span id="storageText">…</span><span class="bar"><i id="storageFill"></i></span></div>
        <input class="text-field" id="fmSearch" type="search" placeholder="Search files in this folder…" aria-label="Search files" style="margin-bottom:10px">
        <div id="fmList" class="rows"></div>
        <div class="fm-empty hidden" id="fmEmpty">
          <div class="big">🗂️</div>
          <b>Nothing here yet</b>
          <p>Upload files from this device, or send them in chat —<br>they will show up here for every device.</p>
          <button class="btn filled" id="fmEmptyUpload">Upload a file</button>
        </div>
        <p style="color:var(--on-surface-var);font-size:13px;text-align:center;margin-top:18px">
          Everything uploaded here lives in the server's <code>shared-files</code> folder on the computer (or phone) running TinyHero.</p>
      </div>
    </section>

    <!-- CONNECT VIEW -->
    <section id="connectView" class="sub-view" aria-label="Connect">
      <header class="page-head">
        <button class="icon-btn mobile-only" data-goto="chats" aria-label="Back">
          <svg class="ic" viewBox="0 0 24 24"><line x1="19" y1="12" x2="5" y2="12"/><polyline points="12 19 5 12 12 5"/></svg></button>
        <h2>Connect a device</h2>
        <button class="btn tonal" id="refreshNetBtn">Refresh addresses</button>
      </header>
      <div class="page-scroll">
        <div class="card">
          <h3>📱 Point your other device's camera here</h3>
          <div class="qr-wrap">
            <img id="qrImg" alt="QR code for the TinyHero address" width="210" height="210">
            <div style="flex:1;min-width:230px">
              <div class="qr-url" id="qrUrlText">…</div>
              <p>Works with any phone camera. No app to install — it opens in the browser.</p>
              <div style="display:flex;gap:8px;flex-wrap:wrap">
                <button class="btn filled" id="copyUrlBtn">Copy address</button>
                <a class="btn outlined" id="downloadQrBtn" href="#" download="tinyhero-qr.svg" style="text-decoration:none">Download QR</a>
              </div>
            </div>
          </div>
          <h3 style="margin-top:20px">Or pick an address</h3>
          <div id="urlList"></div>
        </div>
        <div class="card">
          <h3>How to connect (in order of magic)</h3>
          <ul class="tips">
            <li><b>Same Wi-Fi:</b> put both devices on the same router, scan the QR. Done.</li>
            <li><b>Phone hotspot:</b> turn on the phone's hotspot, join it from the PC (or run TinyHero on the phone in Termux and join from the PC). The <code>192.168.43.x</code> / <code>172.20.10.x</code> address above is the one.</li>
            <li><b>USB tethering / cable:</b> enable USB tethering on the phone; the PC gets a <code>192.168.42.x</code> address. No Wi-Fi needed at all.</li>
            <li><b>VPN on:</b> TinyHero lists <i>every</i> network address — pick the Wi-Fi/hotspot one, not the VPN tunnel one. If the VPN blocks LAN access (common), switch it off or use split-tunnelling for this device.</li>
            <li><b>Public / hotel Wi-Fi:</b> client isolation often blocks device-to-device traffic. Use a phone hotspot instead, and run with <code>--pin</code> so strangers can't peek.</li>
            <li><b>No network at all:</b> open <code>127.0.0.1</code> on the same device — always works.</li>
            <li><b>Windows firewall?</b> Allow Python / TinyHero through the firewall prompt the first time (Private networks).</li>
          </ul>
        </div>
        <div class="card">
          <h3>Server</h3>
          <div id="srvInfo"></div>
        </div>
        <div class="card" id="callHelpCard">
          <h3>🎙️ Voice notes &amp; calls need a “secure” address</h3>
          <p>Browsers only allow microphone/camera on <code>https://</code> pages or on <code>http://127.0.0.1</code>.
          So voice recording and calls work instantly on the PC itself, and on phones when you open TinyHero via
          <code>127.0.0.1</code> (e.g. TinyHero running in Termux on that same phone).</p>
          <p>To use them phone↔PC over Wi-Fi, do this once in Chrome on the phone:
          open <code>chrome://flags</code> → search <b>“Insecure origins treated as secure”</b> →
          add this server's address (e.g. <code>http://192.168.43.1:8787</code>) → Relaunch. Everything stays local; nothing goes to the internet.</p>
        </div>
        <div class="card warn">
          <h3>⚠️ Danger zone</h3>
          <p id="dangerStats">…</p>
          <button class="btn danger" id="deleteAllBtn2">Delete all chats</button>
        </div>
      </div>
    </section>
  </main>
</div>

<!-- mobile bottom navigation -->
<div id="bottombar"><nav aria-label="Main">
  <button data-view="chats" class="active"><span class="ind"><svg class="ic" viewBox="0 0 24 24"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/></svg></span>Chats</button>
  <button data-view="files"><span class="ind"><svg class="ic" viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg></span>Files</button>
  <button data-view="connect"><span class="ind"><svg class="ic" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><path d="M14 14h3v3h-3zM21 18h-3M18 21h3"/></svg></span>Connect</button>
</nav></div>

<!-- hidden file inputs -->
<input type="file" id="fileInput" multiple hidden>
<input type="file" id="camInput" accept="image/*,video/*" capture="environment" hidden>
<input type="file" id="folderInput" webkitdirectory directory multiple hidden>
<input type="file" id="fmFileInput" multiple hidden>
<input type="file" id="fmFolderInput" webkitdirectory directory multiple hidden>

<!-- generic dialogs -->
<dialog id="promptDialog" aria-labelledby="promptTitle">
  <h2 id="promptTitle">Title</h2>
  <p id="promptText"></p>
  <input class="text-field" id="promptInput" maxlength="120">
  <div class="rowbtns">
    <button class="btn tonal" id="promptCancel" value="cancel">Cancel</button>
    <button class="btn filled" id="promptOk">OK</button>
  </div>
</dialog>
<dialog id="confirmDialog" aria-labelledby="confirmTitle">
  <h2 id="confirmTitle">Are you sure?</h2>
  <p id="confirmText"></p>
  <div class="rowbtns">
    <button class="btn tonal" id="confirmCancel">Cancel</button>
    <button class="btn danger" id="confirmOk">Delete</button>
  </div>
</dialog>
<dialog id="nameDialog" aria-labelledby="nameTitle">
  <h2 id="nameTitle">👋 Who are you?</h2>
  <p>Pick a name other devices will see. Saved on this device only — change it anytime in the sidebar.</p>
  <input class="text-field" id="nameInput" maxlength="40" placeholder="e.g. Captain Fox">
  <div class="rowbtns"><button class="btn filled" id="nameSave">Start chatting</button></div>
</dialog>
<dialog id="lightbox">
  <img id="lightImg" alt="Full-screen image">
  <div class="rowbtns" style="justify-content:center">
    <a class="btn tonal" id="lightDownload" href="#" style="text-decoration:none">Download</a>
    <button class="btn filled" id="lightClose">Close</button>
  </div>
</dialog>

<!-- call overlay -->
<div id="callOverlay" class="hidden" role="dialog" aria-label="Call">
  <div class="stage">
    <video id="remoteVideo" autoplay playsinline></video>
    <div id="remoteAvatar" class="hidden" style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center;background:#1d1a24">
      <div class="avatar-ring" id="remoteInitial">?</div>
      <div id="callWhoBig" style="font-size:20px;font-weight:700"></div>
      <div id="callStatus" style="color:#c8c2d4">Calling…</div>
    </div>
    <video id="localVideo" autoplay playsinline muted class="no-video"></video>
  </div>
  <div id="callStatusBar" aria-live="polite"></div>
  <div class="call-btns" id="incomingBtns" style="display:none">
    <button class="cbtn" id="declineBtn" aria-label="Decline"><svg class="ic" viewBox="0 0 24 24"><line x1="23" y1="4" x2="1" y2="20"/><path d="M10.68 13.31a16 16 0 0 0 3.41 2.6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7 2 2 0 0 1 1.72 2v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.42 19.42 0 0 1-3.33-2.67m-2.67-3.34a19.79 19.79 0 0 1-3.07-8.63A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91"/></svg><small>Decline</small></button>
    <button class="cbtn accept" id="acceptBtn" aria-label="Accept"><svg class="ic" viewBox="0 0 24 24"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.79 19.79 0 0 1 2.12 4.18 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/></svg><small>Accept</small></button>
  </div>
  <div class="call-btns" id="activeBtns" style="display:none">
    <button class="cbtn" id="muteBtn" aria-label="Mute microphone"><svg class="ic" viewBox="0 0 24 24"><path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/><path d="M19 10v2a7 7 0 0 1-14 0v-2"/><line x1="12" y1="19" x2="12" y2="23"/><line x1="8" y1="23" x2="16" y2="23"/></svg><small>Mute</small></button>
    <button class="cbtn" id="camBtn" aria-label="Toggle camera"><svg class="ic" viewBox="0 0 24 24"><polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/></svg><small>Camera</small></button>
    <button class="cbtn end" id="hangupBtn" aria-label="Hang up"><svg class="ic" viewBox="0 0 24 24" style="transform:rotate(135deg)"><path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6A19.79 19.79 0 0 1 2.12 4.18 2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72c.13.96.36 1.9.7 2.81a2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45c.91.34 1.85.57 2.81.7A2 2 0 0 1 22 16.92z"/></svg><small>End</small></button>
  </div>
</div>

<!-- PIN lock -->
<div id="lockOverlay" class="hidden">
  <div class="card">
    <div style="font-size:42px">🔒</div>
    <h2 style="margin:6px 0 4px">TinyHero is locked</h2>
    <p style="color:var(--on-surface-var);margin:0">Enter the server PIN to join this chat.</p>
    <input class="text-field" id="pinInput" type="password" inputmode="numeric" autocomplete="off" placeholder="PIN" aria-label="PIN">
    <p id="lockErr" style="color:var(--error);min-height:20px;margin:4px 0"></p>
    <button class="btn filled" id="unlockBtn" style="width:100%">Unlock</button>
  </div>
</div>

<div id="snackbar" role="status"></div>
<script>
"use strict";
const $=s=>document.querySelector(s), $$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const PALETTE=["#6750a4","#0b7285","#1b7a43","#b3261e","#9a6206","#0f5e8c","#8338ec","#c2255c","#1971c2","#2b8a3e"];
function colorFor(name){let h=0;for(const c of String(name||"?"))h=(h*31+c.charCodeAt(0))>>>0;return PALETTE[h%PALETTE.length];}
function initialFor(name){const t=String(name||"?").trim();return [...t][0]?.toUpperCase()||"?";}
const fmtSize=n=>{n=+n||0;if(n<1024)return n+" B";const u=["KB","MB","GB","TB"];let v=n/1024,i=0;while(v>=1024&&i<3){v/=1024;i++;}return v.toFixed(1)+" "+u[i];};
const pad2=n=>String(n).padStart(2,"0");
function fmtClock(ts){const d=new Date(ts*1000);return pad2(d.getHours())+":"+pad2(d.getMinutes());}
function fmtDay(ts){const d=new Date(ts*1000),now=new Date();
  const same=(a,b)=>a.getFullYear()===b.getFullYear()&&a.getMonth()===b.getMonth()&&a.getDate()===b.getDate();
  if(same(d,now))return "Today";
  const y=new Date(now);y.setDate(now.getDate()-1);if(same(d,y))return "Yesterday";
  return d.toLocaleDateString(undefined,{day:"numeric",month:"long",year:d.getFullYear()!==now.getFullYear()?"numeric":undefined});}
function fmtWhen(ts){const d=new Date(ts*1000),now=new Date();
  if(d.toDateString()===now.toDateString())return fmtClock(ts);
  const y=new Date(now);y.setDate(now.getDate()-1);
  if(d.toDateString()===y.toDateString())return "Yesterday";
  return pad2(d.getDate())+"."+pad2(d.getMonth()+1)+"."+d.getFullYear();}
let snackTimer=null;
function toast(msg,ms=3200,actionLabel=null,actionFn=null){const s=$("#snackbar");s.innerHTML="";
  const span=document.createElement("span");span.textContent=msg;s.appendChild(span);
  if(actionLabel&&actionFn){const b=document.createElement("button");b.textContent=actionLabel;
    b.style.cssText="background:transparent;border:0;color:#d0bcff;font-weight:700;margin-left:14px;cursor:pointer;font:inherit";
    b.onclick=()=>{s.classList.remove("show");actionFn();};s.appendChild(b);}
  s.classList.add("show");
  clearTimeout(snackTimer);snackTimer=setTimeout(()=>s.classList.remove("show"),ms);}
/* dialogs: promise helpers */
function promptText({title,text="",label="",initial="",ok="OK"}){return new Promise(res=>{
  const d=$("#promptDialog");$("#promptTitle").textContent=title;$("#promptText").textContent=text;
  $("#promptText").style.display=text?"":"none";$("#promptOk").textContent=ok;
  const inp=$("#promptInput");inp.value=initial;inp.placeholder=label;
  const done=v=>{cleanup();d.close();res(v);};
  const onOk=()=>done(inp.value.trim()), onCancel=()=>done(null);
  const onKey=e=>{if(e.key==="Enter"){e.preventDefault();onOk();}};
  function cleanup(){$("#promptOk").onclick=null;$("#promptCancel").onclick=null;inp.removeEventListener("keydown",onKey);
    d.removeEventListener("cancel",onCancel);}
  $("#promptOk").onclick=onOk;$("#promptCancel").onclick=onCancel;
  d.addEventListener("cancel",onCancel);inp.addEventListener("keydown",onKey);
  d.showModal();setTimeout(()=>{inp.focus();inp.select();},30);});}
function confirmAction({title,text="",ok="Delete",cancel="Cancel",danger=true}){return new Promise(res=>{
  const d=$("#confirmDialog");$("#confirmTitle").textContent=title;$("#confirmText").textContent=text;
  const okB=$("#confirmOk");okB.textContent=ok;okB.className="btn "+(danger?"danger":"filled");
  $("#confirmCancel").textContent=cancel;
  const done=v=>{okB.onclick=null;$("#confirmCancel").onclick=null;d.removeEventListener("cancel",onCancel);d.close();res(v);};
  const onCancel=()=>{okB.onclick=null;$("#confirmCancel").onclick=null;res(false);};
  okB.onclick=()=>done(true);$("#confirmCancel").onclick=()=>done(false);
  d.addEventListener("cancel",onCancel);d.showModal();});}
/* ---------- identity ---------- */
let meId=localStorage.getItem("th_me_id");
if(!meId){meId="u-"+Math.random().toString(36).slice(2,10);localStorage.setItem("th_me_id",meId);}
let meName=localStorage.getItem("th_me_name")||"";
function setMyName(n){meName=(n||"").trim().slice(0,40)||meName;if(meName)localStorage.setItem("th_me_name",meName);
  $("#meName").value=meName;const av=$("#meAvatar");av.textContent=initialFor(meName);av.style.background=colorFor(meName);
  heartbeat();}
/* ---------- app state ---------- */
const S={rooms:new Map(), roomId:localStorage.getItem("th_room")||"", msgs:new Map(), unread:new Map(),
  people:[], typing:new Map(), lastSeq:0, view:"chats", net:null, serverVersion:"", storage:null,
  fs:{path:"",entries:[],storage:null}, selUrl:""};
function myMsgs(room){if(!S.msgs.has(room))S.msgs.set(room,new Map());return S.msgs.get(room);}
async function api(path,opts={}){const r=await fetch(path,{credentials:"same-origin",...opts,
  headers:{"Content-Type":"application/json",...(opts.headers||{})}});
  if(r.status===401){showLock();throw new Error("locked");}
  const data=await r.json().catch(()=>({}));
  if(!r.ok)throw new Error(data.error||("HTTP "+r.status));
  return data;}
const postJSON=(path,body)=>api(path,{method:"POST",body:JSON.stringify(body||{})});
function showLock(){$("#lockOverlay").classList.remove("hidden");setTimeout(()=>$("#pinInput").focus(),40);}
function hideLock(){$("#lockOverlay").classList.add("hidden");$("#lockErr").textContent="";$("#pinInput").value="";}
async function unlock(){const pin=$("#pinInput").value;
  try{await postJSON("/api/unlock",{pin});hideLock();await init(true);toast("Unlocked 🔓");}
  catch(e){$("#lockErr").textContent="Wrong PIN — try again.";}}
/* ---------- rooms ---------- */
function renderRooms(){const q=($("#roomSearch").value||"").toLowerCase();
  const list=$("#roomList");list.innerHTML="";
  const rooms=[...S.rooms.values()].sort((a,b)=>(b.lastTs||0)-(a.lastTs||0)||a.created-b.created)
    .filter(r=>!q||r.name.toLowerCase().includes(q));
  if(!rooms.length){list.innerHTML='<p style="padding:16px;color:var(--on-surface-var);text-align:center">No chats found.<br>Tap “New chat” to start one.</p>';return;}
  for(const r of rooms){const b=document.createElement("button");b.className="room-item"+(r.id===S.roomId&&S.view==="chats"?" active":"");
    b.setAttribute("aria-label","Open chat "+r.name);
    const un=S.unread.get(r.id)||0;
    b.innerHTML=`<span class="avatar" style="background:${colorFor(r.name)}">${esc(initialFor(r.name))}</span>
      <span class="rmeta"><span class="rname">${esc(r.name)}</span><br><span class="rlast">${esc(r.lastText||"No messages yet")}</span></span>
      <span><span class="rtime">${r.lastTs?fmtWhen(r.lastTs):""}</span>${un?`<br><span class="badge">${un>99?"99+":un}</span>`:""}</span>`;
    b.onclick=()=>selectRoom(r.id,{focus:true});list.appendChild(b);}}
async function loadState(keepRoom=true){const data=await api("/api/state"+(S.roomId?"?room="+encodeURIComponent(S.roomId):""));
  S.serverVersion=data.version;S.storage=data.storage;
  S.rooms=new Map(data.rooms.map(r=>[r.id,r]));
  if(data.room&&(!keepRoom||!S.msgs.has(data.room)||S.msgs.get(data.room).size===0)){
    myMsgs(data.room);for(const m of data.messages||[])myMsgs(data.room).set(m.id,m);}
  S.people=data.presence||[];renderRooms();updateNetLabel();return data;}
async function selectRoom(id,{focus=false}={}){if(!S.rooms.has(id))return;
  S.roomId=id;localStorage.setItem("th_room",id);history.replaceState(null,"","#room="+encodeURIComponent(id));
  S.unread.delete(id);
  if(!S.msgs.has(id)||S.msgs.get(id).size===0){
    const data=await api("/api/messages?room="+encodeURIComponent(id)+"&limit=400").catch(()=>({messages:[]}));
    const mp=myMsgs(id);mp.clear();for(const m of data.messages||[])mp.set(m.id,m);}
  const room=S.rooms.get(id);
  $("#roomTitle").textContent=room.name;
  const av=$("#roomAvatar");av.textContent=initialFor(room.name);av.style.background=colorFor(room.name);
  renderMessages(true);renderRooms();renderPresence();heartbeat();stopTypingSend();
  $("#app").classList.add("chat-open");
  if(window.innerWidth<900)setView("chats",{keepChat:true});
  if(focus)setTimeout(()=>$("#input").focus({preventScroll:true}),350);}
/* ---------- messages ---------- */
function linkifyInto(el,text){const parts=String(text).split(/(https?:\/\/[^\s<]+|www\.[^\s<]+)/g);
  for(const part of parts){if(!part)continue;
    if(/^https?:\/\//.test(part)||/^www\./.test(part)){const a=document.createElement("a");
      a.href=part.startsWith("www.")?"http://"+part:part;a.target="_blank";a.rel="noopener noreferrer";a.textContent=part;el.appendChild(a);}
    else{const lines=part.split("\n");lines.forEach((ln,i)=>{if(i)el.appendChild(document.createElement("br"));el.appendChild(document.createTextNode(ln));});}}}
function fileIcon(name,mime=""){const n=(name||"").toLowerCase(),m=mime||"";
  const wrap=(inner)=>`<svg class="ic" viewBox="0 0 24 24">${inner}</svg>`;
  if(m.startsWith("image/")||/\.(png|jpe?g|gif|webp|avif|bmp)$/.test(n))return wrap('<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/>');
  if(m.startsWith("video/")||/\.(mp4|webm|mov|mkv)$/.test(n))return wrap('<polygon points="23 7 16 12 23 17 23 7"/><rect x="1" y="5" width="15" height="14" rx="2"/>');
  if(m.startsWith("audio/")||/\.(mp3|wav|ogg|m4a|opus|flac)$/.test(n))return wrap('<path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/>');
  if(/\.(zip|tar|gz|7z|rar)$/.test(n))return wrap('<polyline points="21 8 21 21 3 21 3 8"/><rect x="1" y="3" width="22" height="5" rx="1"/><line x1="10" y1="12" x2="14" y2="12"/>');
  return wrap('<path d="M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><polyline points="13 2 13 9 20 9"/>');}
const REACTIONS=["❤️","👍","😂","😮","😢","🙏","🔥","👏"];
function bubbleEl(msg){const mine=msg.userId===meId;
  const row=document.createElement("div");row.className="msg-row"+(mine?" mine":"");row.dataset.id=msg.id;row.dataset.day=fmtDay(msg.ts);
  const bub=document.createElement("div");bub.className="bub";
  const acts=document.createElement("div");acts.className="actions";
  const reactBtn=document.createElement("button");reactBtn.textContent="😊";reactBtn.title="React";reactBtn.setAttribute("aria-label","React to message");
  reactBtn.onclick=()=>reactPicker(msg,row,reactBtn);
  const delBtn=document.createElement("button");delBtn.innerHTML='<svg class="ic sm" viewBox="0 0 24 24"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>';
  delBtn.title="Delete message";delBtn.setAttribute("aria-label","Delete message");
  delBtn.onclick=async()=>{if(await confirmAction({title:"Delete this message?",text:"This removes it for everyone in this chat.",ok:"Delete"})){
    await api("/api/messages/delete",{method:"POST",body:JSON.stringify({id:msg.id})}).catch(e=>toast(e.message));}};
  acts.append(reactBtn,delBtn);bub.appendChild(acts);
  if(!mine){const s=document.createElement("div");s.className="sender";s.textContent=msg.userName||"Guest";s.style.color=colorFor(msg.userName);bub.appendChild(s);}
  if(msg.file){const f=msg.file,url="/files/"+f.path.split("/").map(encodeURIComponent).join("/"),kind=msg.kind||"file";
    if(kind==="image"){const img=document.createElement("img");img.className="thumb";img.loading="lazy";img.alt=f.name;img.src=url;
      img.onclick=()=>openLightbox(url,f.name);bub.appendChild(img);}
    else if(kind==="video"){const v=document.createElement("video");v.controls=true;v.preload="metadata";v.playsInline=true;v.src=url;bub.appendChild(v);}
    else if(kind==="audio"){const a=document.createElement("audio");a.controls=true;a.setAttribute("aria-label","Audio message");a.src=url;a.preload="metadata";bub.appendChild(a);}
    else{const a=document.createElement("a");a.className="filecard";a.href=url+"?dl=1";a.download=f.name;
      a.innerHTML=`<span class="fic">${fileIcon(f.name,f.mime)}</span><span><span class="fname">${esc(f.name)}</span><br><span class="fsize">${esc(fmtSize(f.size))} · tap to download</span></span>`;
      bub.appendChild(a);}}
  if(msg.text){const t=document.createElement("div");t.className="txt";if(msg.file)t.style.marginTop="6px";linkifyInto(t,msg.text);bub.appendChild(t);}
  const reacts=msg.reactions||{};
  if(Object.keys(reacts).length){const rd=document.createElement("div");rd.className="reactions";
    for(const [em,users] of Object.entries(reacts)){const c=document.createElement("button");
      c.className="react-chip"+((users||[]).includes(meId)?" on":"");c.textContent=em+" "+(users||[]).length;
      c.title="Reacted by "+(users||[]).length+" people";c.onclick=()=>toggleReact(msg,em);rd.appendChild(c);}
    bub.appendChild(rd);}
  bub.addEventListener("click",e=>{if(e.target.closest("a,button,video,audio,img,input,textarea"))return;
    $$("#messages .msg-row.acts-on").forEach(r=>{if(r!==row)r.classList.remove("acts-on");});
    row.classList.toggle("acts-on");});
  const meta=document.createElement("div");meta.className="meta";
  meta.innerHTML=`<span>${fmtClock(msg.ts)}</span>`+(mine?'<span class="ticks" title="Sent">✓✓</span>':"");
  bub.appendChild(meta);row.appendChild(bub);return row;}
function reactPicker(msg,anchorRow,btn){closePops();
  const p=document.createElement("div");p.className="popover pop";p.style.position="absolute";p.style.zIndex=41;
  p.innerHTML=REACTIONS.map(e=>`<button type="button" style="width:44px;min-height:44px;font-size:21px;justify-content:center;padding:0" data-e="${e}">${e}</button>`).join("");
  p.style.display="flex";p.style.gap="2px";p.style.padding="6px";
  const bub=anchorRow.querySelector(".bub");bub.style.overflow="visible";anchorRow.style.position="relative";
  anchorRow.appendChild(p);const r=btn.getBoundingClientRect(),ar=anchorRow.getBoundingClientRect();
  p.style.top="-54px";p.style.left=(msg.userId===meId?Math.max(0,r.left-ar.left-170):Math.max(0,r.left-ar.left))+"px";
  p.querySelectorAll("button").forEach(b=>b.onclick=()=>{toggleReact(msg,b.dataset.e);closePops();});
  setTimeout(()=>document.addEventListener("pointerdown",popOutside),0);}
async function toggleReact(msg,emoji){try{await postJSON("/api/messages/react",{id:msg.id,emoji,userId:meId});}
  catch(e){toast(e.message);}}
function closePops(){$$(".pop,.popover:not(#attachMenu):not(#roomMenu)").forEach(e=>e.remove());
  $("#attachMenu").classList.add("hidden");$("#roomMenu").classList.add("hidden");$("#emojiPanel").classList.add("hidden");}
function popOutside(e){if(!e.target.closest(".pop")){closePops();document.removeEventListener("pointerdown",popOutside);}}
function openLightbox(url,name){$("#lightImg").src=url;$("#lightDownload").href=url+"?dl=1";$("#lightDownload").download=name;$("#lightbox").showModal();}
function appendMessage(msg){const box=$("#messages");box.querySelector(".empty-chat")?.remove();const day=fmtDay(msg.ts);
  const lastDay=box.querySelector(".msg-row")?[...box.querySelectorAll("[data-day]")].at(-1)?.dataset.day:null;
  if(lastDay!==day){const d=document.createElement("div");d.className="day-div";d.dataset.day="";d.innerHTML="<span>"+esc(day)+"</span>";
    d.querySelector("span").dataset.day=day;box.appendChild(d);box.lastDay=day;}
  box.appendChild(bubbleEl(msg));applyMsgSearch();}
function renderMessages(scroll=true){const box=$("#messages");box.innerHTML="";
  const msgs=[...myMsgs(S.roomId).values()].sort((a,b)=>a.ts-b.ts);
  if(!msgs.length){const room=S.rooms.get(S.roomId);
    box.innerHTML=`<div class="empty-chat"><div style="font-size:40px">🦸</div>
      <h2>${room?esc(room.name):"Chat"} is quiet… for now</h2>
      <p>Say hello, send a photo or any file. Open this same address on your phone (Connect → QR) and both devices sync live — even with no internet.</p>
      <button class="btn filled" id="emptyConnectBtn">Show QR code</button></div>`;
    const b=$("#emptyConnectBtn");if(b)b.onclick=()=>setView("connect");box.lastDay=null;return;}
  let lastDay="";
  for(const m of msgs){const day=fmtDay(m.ts);
    if(day!==lastDay){const d=document.createElement("div");d.className="day-div";d.innerHTML="<span>"+esc(day)+"</span>";box.appendChild(d);lastDay=day;}
    box.appendChild(bubbleEl(m));}
  box.lastDay=lastDay;applyMsgSearch();
  if(scroll)scrollBottom(false);}
function refreshBubble(msg){const row=$('#messages .msg-row[data-id="'+CSS.escape(msg.id)+'"]');
  if(row)row.replaceWith(bubbleEl(msg));}
function scrollBottom(smooth=true){const box=$("#messages");box.scrollTo({top:box.scrollHeight,behavior:smooth?"smooth":"auto"});}
function nearBottom(){const b=$("#messages");return b.scrollHeight-b.scrollTop-b.clientHeight<180;}
/* ---------- presence & typing ---------- */
function renderPresence(){const others=S.people.filter(p=>p.id!==meId);
  const inRoom=others.filter(p=>p.room===S.roomId);
  const t=[...S.typing.values()].filter(t=>t.room===S.roomId&&t.userId!==meId).map(t=>t.name);
  let line=$("#presenceLine");
  if(t.length)line.textContent=t.join(", ")+(t.length>1?" are":" is")+" typing…";
  else if(inRoom.length)line.textContent=inRoom.length+" online here · "+inRoom.map(p=>p.name).join(", ");
  else if(others.length)line.textContent=others.length+" online in other chats";
  else line.textContent="Only you here — share the QR (Connect) to invite a device";
  $("#meOnline").textContent=S.people.length?S.people.length+" online":"";
  renderTyping();}
function renderTyping(){const t=[...S.typing.values()].filter(x=>x.room===S.roomId&&x.userId!==meId);
  const bar=$("#typingBar");
  if(!t.length){bar.innerHTML="";return;}
  bar.innerHTML=`<span class="typing-dots"><i></i><i></i><i></i></span> <span>${esc(t.map(x=>x.name).join(", "))} typing…</span>`;}
let typingTimer=null,typingOn=false;
async function sendTyping(on){if(on===typingOn)return;typingOn=on;
  postJSON("/api/typing",{room:S.roomId,userId:meId,userName:meName,typing:on}).catch(()=>{});}
function stopTypingSend(){sendTyping(false);clearTimeout(typingTimer);}
function heartbeat(){if(!meName)return;
  postJSON("/api/presence",{clientId:meId,name:meName,room:S.roomId})
    .then(d=>{S.people=d.people||S.people;renderPresence();}).catch(()=>{});}
setInterval(()=>{if(meName&&$("#lockOverlay").classList.contains("hidden"))heartbeat();},10000);
/* ---------- realtime: SSE + polling fallback ---------- */
let es=null,sseOpen=false,pollTimer=null;
function applyEvent(rec){const seq=rec.seq||0;if(seq&&seq<=S.lastSeq&&rec.event?.type!=="hello")return;
  if(seq)S.lastSeq=Math.max(S.lastSeq,seq);
  const ev=rec.event||rec;const type=ev.type,data=ev.data||{};
  switch(type){
    case "hello":S.people=data.people||S.people;renderPresence();break;
    case "message":{const m=data;const mp=myMsgs(m.room);const isNew=!mp.has(m.id);mp.set(m.id,m);
      const room=S.rooms.get(m.room);
      if(room){room.lastTs=m.ts;room.count=(room.count||0)+1;
        room.lastText=(m.text||(m.file?"📎 "+m.file.name:"")).slice(0,90);}
      if(m.room===S.roomId&&S.view==="chats"){const stick=nearBottom()||m.userId===meId;
        if(isNew){appendMessage(m);if(stick)scrollBottom();}renderRooms();}
      else{if(isNew&&m.userId!==meId)S.unread.set(m.room,(S.unread.get(m.room)||0)+1);renderRooms();}
      break;}
    case "message_deleted":{for(const mp of S.msgs.values())mp.delete(data.id);
      const row=$('#messages .msg-row[data-id="'+CSS.escape(data.id)+'"]');if(row)row.remove();break;}
    case "reaction":{for(const mp of S.msgs.values()){const m=mp.get(data.id);if(m){m.reactions=data.reactions;refreshBubble(m);break;}}break;}
    case "room_created":loadState().then(()=>{renderRooms();if(S.roomId)renderPresence();}).catch(()=>{});break;
    case "room_deleted":{S.rooms.delete(data.id);S.msgs.delete(data.id);S.unread.delete(data.id);
      if(S.roomId===data.id){const nxt=[...S.rooms.values()][0];if(nxt)selectRoom(nxt.id);else renderMessages();}
      else renderRooms();break;}
    case "all_deleted":S.msgs.clear();S.unread.clear();loadState(false).then(()=>selectRoom([...S.rooms.keys()][0]||"general")).catch(()=>{});break;
    case "room_cleared":S.msgs.get(data.id)?.clear();if(S.roomId===data.id)renderMessages();renderRooms();break;
    case "typing":{if(data.typing){S.typing.set(data.userId,{userId:data.userId,name:data.name,room:ev.room});
      setTimeout(()=>{S.typing.delete(data.userId);renderPresence();},4500);}
      else S.typing.delete(data.userId);renderPresence();break;}
    case "presence":S.people=data.all||data.people||S.people;renderPresence();break;
    case "files":{S.storage=null;if(S.view==="files")loadFs(S.fs.path).catch(()=>{});updateNetLabel();break;}
    case "call":handleCallSignal(data,ev.room);break;
  }}
function startPolling(){if(pollTimer)return;
  pollTimer=setInterval(async()=>{if(sseOpen)return;
    try{const d=await api("/api/poll?since="+S.lastSeq);for(const rec of d.events||[])applyEvent(rec);}
    catch(e){}},2500);}
function connectEvents(){if(es)es.close();
  const url="/api/events?room="+encodeURIComponent(S.roomId)+"&clientId="+encodeURIComponent(meId)+"&name="+encodeURIComponent(meName||"Guest");
  es=new EventSource(url);
  es.onopen=()=>{sseOpen=true;updateNetLabel();};
  es.onmessage=e=>{sseOpen=true;try{applyEvent(JSON.parse(e.data));}catch(err){}};
  es.onerror=()=>{sseOpen=false;updateNetLabel();startPolling();};}
/* ---------- composer ---------- */
const EMOJIS=["😀","😂","😍","🥰","😎","🤩","😭","😡","👍","👎","👏","🙏","🔥","❤️","💯","🎉","🦸","🚀","⚡","💪","🌟","🍕","☕","🎵","📱","💻","📎","✅","👀","🤔","😴","🥳","😇","🫡","🐱","🐶","🌈","✨","💬","🛡️","🏠","✈️","🎂","⚽","🚗","📸","🎥","🔔"];
function buildEmoji(){$("#emojiPanel").innerHTML=EMOJIS.map(e=>`<button type="button" data-e="${e}" aria-label="Insert ${e}">${e}</button>`).join("");
  $$("#emojiPanel button").forEach(b=>b.onclick=()=>{const ta=$("#input");ta.focus();
    ta.setRangeText(b.dataset.e,ta.selectionStart,ta.selectionEnd,"end");ta.dispatchEvent(new Event("input"));});}
function autosize(){const ta=$("#input");ta.style.height="auto";ta.style.height=Math.min(ta.scrollHeight,130)+"px";
  const has=ta.value.trim().length>0;$("#sendIconMic").classList.toggle("hidden",has);$("#sendIconSend").classList.toggle("hidden",!has);}
async function sendText(){const ta=$("#input");const text=ta.value.trim();if(!text)return;
  ta.value="";autosize();stopTypingSend();
  try{const m=await postJSON("/api/messages",{room:S.roomId,userId:meId,userName:meName,text});
    myMsgs(S.roomId).set(m.id,m);if(!$('#messages .msg-row[data-id="'+CSS.escape(m.id)+'"]')){appendMessage(m);scrollBottom();}}
  catch(e){if(e.message!=="locked")toast("Could not send: "+e.message);ta.value=text;autosize();}}
function updateNetLabel(){const d=$("#serverDot");if(!sseOpen&&es?.readyState!==1)d.classList.add("off");else d.classList.remove("off");
  $("#netLabel").textContent=(sseOpen?"live · offline LAN":"reconnecting…")+(S.serverVersion?" · v"+S.serverVersion:"");}
/* ---------- uploads (streaming, progress, cancel, retry) ---------- */
let upQueue=[],upActive=0;
function enqueueUpload(file,opts={}){upQueue.push({file,...opts});pumpUploads();}
function pumpUploads(){while(upActive<2&&upQueue.length){upActive++;const job=upQueue.shift();
  uploadOne(job).finally(()=>{upActive--;pumpUploads();});}}
function uploadOne(job){return new Promise(resolve=>{
  const file=job.file,params=new URLSearchParams();
  if(job.dir)params.set("dir",job.dir);
  params.set("name",job.name||file.name);
  if(job.chat){params.set("chat","1");params.set("room",S.roomId);
    params.set("userId",meId);params.set("userName",meName||"Guest");if(job.text)params.set("text",job.text);}
  if(file.type)params.set("mime",file.type);
  const row=document.createElement("div");row.className="up-row";
  row.innerHTML=`<span class="uname">${esc(job.name||file.name)}</span>
    <progress max="100" value="0"></progress><span class="pct">0%</span>`;
  const cancel=document.createElement("button");cancel.className="icon-btn";cancel.style.cssText="width:36px;height:36px";
  cancel.innerHTML='<svg class="ic sm" viewBox="0 0 24 24"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>';
  cancel.setAttribute("aria-label","Cancel upload");row.appendChild(cancel);
  $("#uploadTray").appendChild(row);
  const xhr=new XMLHttpRequest();let done=false;
  cancel.onclick=()=>{if(!done){done=true;xhr.abort();row.remove();toast("Upload cancelled");resolve();}};
  xhr.upload.onprogress=e=>{if(e.lengthComputable){const p=Math.round(e.loaded/e.total*100);
    row.querySelector("progress").value=p;row.querySelector(".pct").textContent=p+"%";}};
  xhr.onload=()=>{if(done)return;done=true;
    let data={};try{data=JSON.parse(xhr.responseText||"{}");}catch(e){}
    if(xhr.status>=200&&xhr.status<300){row.remove();
      if(data.message){const m=data.message;const isNew=!myMsgs(m.room).has(m.id);
        myMsgs(m.room).set(m.id,m);
        if(m.room===S.roomId&&isNew){appendMessage(m);scrollBottom();}}
      if(job.after)job.after(data);toast("Uploaded "+(job.name||file.name)+" ✓");}
    else{row.classList.add("err");cancel.remove();
      row.querySelector(".pct").innerHTML=`<button class="btn tonal" style="min-height:32px;padding:0 12px">Retry</button>`;
      row.querySelector(".pct button").onclick=()=>{row.remove();enqueueUpload(file,job);};
      toast("Upload failed");}
    resolve();};
  xhr.onerror=()=>{if(done)return;done=true;row.classList.add("err");cancel.remove();
    row.querySelector(".pct").textContent="failed — was the server reachable?";resolve();};
  xhr.open("POST","/api/upload?"+params.toString());xhr.send(file);});}
function uploadFiles(files,{chat=false,baseDir=""}={}){[...files].forEach(f=>{
  const rel=(f.webkitRelativePath||f.name).split("/");const dirParts=rel.slice(0,-1);
  const dir=[baseDir,...dirParts].filter(Boolean).join("/");
  enqueueUpload(f,{chat,dir,name:rel[rel.length-1]||f.name,
    after:chat?null:()=>{if(S.view==="files")loadFs(S.fs.path).catch(()=>{});}});});}
/* ---------- voice recording ---------- */
let rec={mr:null,chunks:[],stream:null,timer:null,start:0,discard:false};
function canMedia(){return !!(navigator.mediaDevices&&navigator.mediaDevices.getUserMedia&&window.isSecureContext);}
function showMediaHelp(msg){toast(msg||"🎙️ Mic/camera blocked by the browser. Use the 127.0.0.1 address, the Android app, or Chrome's “Insecure origins” flag — steps in Connect.",7000,"How to allow",()=>setView("connect"));}
async function micPermissionDenied(){try{if(!navigator.permissions)return false;
  const st=await navigator.permissions.query({name:"microphone"});return st.state==="denied";}catch(e){return false;}}
async function getUserMediaRetry(constraints){let lastErr=null;
  for(let i=0;i<3;i++){try{return await navigator.mediaDevices.getUserMedia(constraints);}
    catch(e){lastErr=e;
      if(!["NotAllowedError","SecurityError"].includes(e.name))throw e;
      if(await micPermissionDenied())throw e;
      await new Promise(r=>setTimeout(r,900));}}
  throw lastErr;}
async function startRec(){if(rec.mr)return;
  if(!canMedia()){showMediaHelp();return;}
  let stream;try{stream=await getUserMediaRetry({audio:true});}
  catch(e){toast("Microphone unavailable: "+(e.name||e.message));showMediaHelp();return;}
  const mime=["audio/webm;codecs=opus","audio/webm","audio/mp4","audio/ogg;codecs=opus",""]
    .find(m=>{try{return !m||MediaRecorder.isTypeSupported(m);}catch(e){return !m;}})||"";
  rec.stream=stream;rec.chunks=[];rec.discard=false;rec.start=Date.now();
  rec.mr=new MediaRecorder(stream,mime?{mimeType:mime}:undefined);
  rec.mr.ondataavailable=e=>{if(e.data.size)rec.chunks.push(e.data);};
  rec.mr.onstop=()=>{clearInterval(rec.timer);stream.getTracks().forEach(t=>t.stop());
    $("#recBar").classList.add("hidden");$("#composer").classList.remove("hidden");
    const was=rec.discard;rec.mr=null;rec.stream=null;
    if(was||!rec.chunks.length)return;
    const blob=new Blob(rec.chunks,{type:rec.mrMime||mime||"audio/webm"});
    const ext=(blob.type.includes("mp4")?"m4a":blob.type.includes("ogg")?"ogg":"webm");
    const now=new Date();const name="voice-"+now.toISOString().replace(/[:.]/g,"-").slice(0,19)+"."+ext;
    enqueueUpload(new File([blob],name,{type:blob.type}),{chat:true});};
  rec.mrMime=mime;rec.mr.start(250);
  $("#recBar").classList.remove("hidden");$("#composer").classList.add("hidden");
  rec.timer=setInterval(()=>{const s=Math.floor((Date.now()-rec.start)/1000);
    $("#recTime").textContent=Math.floor(s/60)+":"+pad2(s%60);},250);}
function stopRec(sendIt){if(!rec.mr)return;rec.discard=!sendIt;try{rec.mr.stop();}catch(e){}}
/* ---------- file manager ---------- */
let fmMode=localStorage.getItem("th_fm_mode")||"rows";
function fileCat(name,mime=""){const n=(name||"").toLowerCase();
  if(mime.startsWith("image/")||/\.(png|jpe?g|gif|webp|avif|bmp|svg)$/.test(n))return "image";
  if(mime.startsWith("video/")||/\.(mp4|webm|mov|mkv)$/.test(n))return "video";
  if(mime.startsWith("audio/")||/\.(mp3|wav|ogg|m4a|opus|flac)$/.test(n))return "audio";
  if(/\.(zip|tar|gz|7z|rar)$/.test(n))return "archive";
  if(/\.(pdf|doc|docx|txt|md|csv|xls|xlsx|ppt|pptx)$/.test(n))return "doc";return "file";}
async function loadFs(path=""){const d=await api("/api/fs?path="+encodeURIComponent(path));
  S.fs={path:d.path,entries:d.entries||[],storage:d.storage};renderFs();}
function renderCrumbs(){const c=$("#crumbs");c.innerHTML="";
  const mk=(label,to)=>{const b=document.createElement("button");b.textContent=label;b.onclick=()=>loadFs(to).catch(e=>toast(e.message));return b;};
  c.appendChild(mk("🏠 Home",""));
  if(S.fs.path){const parts=S.fs.path.split("/");let acc="";
    for(const p of parts){acc=acc?acc+"/"+p:p;const s=document.createElement("span");s.className="sep";s.textContent="›";c.appendChild(s);
      c.appendChild(mk(p,acc));}}
  const st=S.fs.storage;if(st){$("#storageText").textContent=fmtSize(st.bytes)+" · "+st.files+" file"+(st.files===1?"":"s")+" shared";
    $("#storageFill").style.width=Math.min(100,Math.max(2,st.bytes/(1024*1024*20)*100))+"%";}}
function sortEntries(list){const m=$("#sortSel").value;const a=[...list];
  const dirsFirst=(x,y)=>(x.type==="dir"?0:1)-(y.type==="dir"?0:1);
  if(m==="name")a.sort((x,y)=>dirsFirst(x,y)||x.name.localeCompare(y.name));
  else if(m==="date-desc")a.sort((x,y)=>dirsFirst(x,y)||y.mtime-x.mtime);
  else if(m==="date-asc")a.sort((x,y)=>dirsFirst(x,y)||x.mtime-y.mtime);
  else if(m==="size-desc")a.sort((x,y)=>dirsFirst(x,y)||y.size-x.size);
  else if(m==="size-asc")a.sort((x,y)=>dirsFirst(x,y)||x.size-y.size);
  return a;}
function fmIconBtn(title,svg,fn){const b=document.createElement("button");b.className="icon-btn";b.title=title;b.setAttribute("aria-label",title);
  b.innerHTML=svg;b.style.cssText="width:42px;height:42px";b.onclick=e=>{e.stopPropagation();fn();};return b;}
const SVG_OPEN='<svg class="ic sm" viewBox="0 0 24 24"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/></svg>';
const SVG_DL='<svg class="ic sm" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>';
const SVG_SEND='<svg class="ic sm" viewBox="0 0 24 24"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>';
const SVG_EDIT='<svg class="ic sm" viewBox="0 0 24 24"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.5 2.5a2.12 2.12 0 0 1 3 3L12 15l-4 1 1-4z"/></svg>';
const SVG_TRASH='<svg class="ic sm" viewBox="0 0 24 24"><polyline points="3 6 5 6 21 6"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/></svg>';
function renderFs(){renderCrumbs();
  const listEl=$("#fmList");listEl.className=fmMode;listEl.innerHTML="";
  const q=($("#fmSearch").value||"").toLowerCase();
  let entries=sortEntries(S.fs.entries).filter(e=>!q||e.name.toLowerCase().includes(q));
  $("#fmEmpty").classList.toggle("hidden",entries.length>0||!!q);
  for(const e of entries){const row=document.createElement("div");row.className="frow";
    const url="/files/"+e.path.split("/").map(encodeURIComponent).join("/");
    const fic=document.createElement("span");fic.className="fic"+(e.type==="dir"?" dir":"");
    fic.innerHTML=e.type==="dir"?'<svg class="ic" viewBox="0 0 24 24"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>':fileIcon(e.name,e.mime);
    const nameB=document.createElement("button");nameB.className="fname";
    nameB.innerHTML=`<b>${esc(e.name)}</b><span>${e.type==="dir"?"Folder":esc(fmtSize(e.size))+" · "+esc(fmtWhen(e.mtime))}</span>`;
    const open=()=>{if(e.type==="dir")loadFs(e.path).catch(err=>toast(err.message));
      else if(fileCat(e.name,e.mime)==="image")openLightbox(url,e.name);
      else window.open(url,"_blank","noopener");};
    nameB.onclick=open;fic.onclick=open;fic.style.cursor="pointer";
    const acts=document.createElement("span");acts.className="fact";
    if(e.type!=="dir"){
      acts.appendChild(fmIconBtn("Send to current chat (“"+(S.rooms.get(S.roomId)?.name||"chat")+"”)",SVG_SEND,async()=>{
        try{await postJSON("/api/messages/file",{room:S.roomId,path:e.path,userId:meId,userName:meName});
          setView("chats",{keepChat:true});toast("Sent to chat ✓");}catch(err){toast(err.message);}}));
      acts.appendChild(fmIconBtn("Preview / open",SVG_OPEN,open));}
    acts.appendChild(fmIconBtn(e.type==="dir"?"Download folder as… (open it first)":"Download",SVG_DL,()=>{
      if(e.type==="dir"){loadFs(e.path).catch(()=>{});toast("Folder opened — download files inside it");}
      else{const a=document.createElement("a");a.href=url+"?dl=1";a.download=e.name;a.click();}}));
    acts.appendChild(fmIconBtn("Rename",SVG_EDIT,async()=>{
      const n=await promptText({title:"Rename",initial:e.name,ok:"Rename"});if(n==null||n===e.name)return;
      try{await postJSON("/api/fs/rename",{path:e.path,name:n});loadFs(S.fs.path).catch(()=>{});}catch(err){toast(err.message);}}));
    acts.appendChild(fmIconBtn("Delete",SVG_TRASH,async()=>{
      if(!await confirmAction({title:"Delete "+e.name+"?",text:e.type==="dir"?"The whole folder and everything inside it will be removed from the shared folder.":"This removes the file from the shared folder for everyone.",ok:"Delete"}))return;
      try{await api("/api/fs/delete",{method:"POST",body:JSON.stringify({path:e.path})});loadFs(S.fs.path).catch(()=>{});toast("Deleted");}catch(err){toast(err.message);}}));
    row.append(fic,nameB,acts);listEl.appendChild(row);}}
/* ---------- connect view ---------- */
async function copyText(t){try{await navigator.clipboard.writeText(t);}
  catch(e){const ta=document.createElement("textarea");ta.value=t;document.body.appendChild(ta);ta.select();
    try{document.execCommand("copy");}catch(_){} ta.remove();}
  toast("Copied ✓");}
async function loadNet(){try{const d=await api("/api/netinfo");S.net=d;S.serverVersion=d.version;
  const list=$("#urlList");list.innerHTML="";
  const exists=S.net.urls.some(u=>u.url===S.selUrl);
  if(!exists)S.selUrl=(S.net.urls.find(u=>!u.local)||S.net.urls[0]||{}).url||"";
  for(const u of S.net.urls){const row=document.createElement("div");row.className="url-row"+(u.url===S.selUrl?" selected":"");
    row.setAttribute("role","button");row.tabIndex=0;
    row.innerHTML=`<span class="u"><b>${esc(u.url)}</b><span>${esc(u.label)} · ${esc(u.kind)}</span></span>`;
    const cp=document.createElement("button");cp.className="btn tonal";cp.style.cssText="min-height:38px;padding:0 14px";cp.textContent="Copy";
    cp.onclick=ev=>{ev.stopPropagation();copyText(u.url);};
    row.onclick=()=>renderQr(u.url);
    row.onkeydown=ev=>{if(ev.key==="Enter")renderQr(u.url);};
    row.appendChild(cp);list.appendChild(row);}
  renderQr(S.selUrl);
  const st=d.storage||{bytes:0,files:0};const nMsgs=[...S.msgs.values()].reduce((a,m)=>a+m.size,0);
  $("#srvInfo").innerHTML=[
    ["TinyHero version","v"+d.version+(S.serverVersion?"":"")],
    ["Chats on this server",String(S.rooms.size)],
    ["Messages loaded here",String(nMsgs)],
    ["Shared files",fmtSize(st.bytes)+" · "+st.files+" files"],
    ["You opened this page via",location.origin+"/"],
    ["PIN lock",d.pin?"ON — devices enter the PIN once":"off"],
  ].map(([k,v])=>`<div class="kv"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join("");
  $("#dangerStats").textContent=S.rooms.size+" chat(s) · "+nMsgs+" loaded message(s) here. Deleting all chats resets TinyHero to one empty “General” chat. Files in shared-files are not touched.";
  }catch(e){if(e.message!=="locked")toast("Could not load addresses: "+e.message);}}
function renderQr(url){if(!url)return;S.selUrl=url;
  const src="/qr.svg?text="+encodeURIComponent(url);
  $("#qrImg").src=src;$("#qrUrlText").textContent=url;
  const dl=$("#downloadQrBtn");dl.href=src;
  $$("#urlList .url-row").forEach(r=>r.classList.toggle("selected",r.querySelector("b")?.textContent===url));}
/* ---------- calls (WebRTC, signaling via TinyHero, LAN direct) ---------- */
const C={pc:null,stream:null,peerId:"",peerName:"",mode:"video",pending:null,iceQ:[],timer:null,startAt:0,connected:false};
function pickPeer(){const others=S.people.filter(p=>p.id!==meId);
  return others.find(p=>p.room===S.roomId)||others[0]||null;}
function sendSignal(kind,payload,toId){return postJSON("/api/call",{room:S.roomId,fromId:meId,fromName:meName,
  toId:toId||C.peerId,kind,callKind:C.mode||"video",payload:payload||null}).catch(()=>{});}
function setCallStatus(t){$("#callStatus").textContent=t;$("#callStatusBar").textContent=t;}
function showCall(state){$("#callOverlay").classList.remove("hidden");
  const inc=state==="incoming";$("#incomingBtns").style.display=inc?"flex":"none";
  $("#activeBtns").style.display=inc?"none":"flex";
  $("#remoteAvatar").classList.remove("hidden");$("#remoteVideo").classList.remove("hidden");
  $("#callWhoBig").textContent=C.peerName||"Someone";
  const ri=$("#remoteInitial");ri.textContent=initialFor(C.peerName);ri.style.background=colorFor(C.peerName);ri.style.color="#fff";}
function startCallTimer(){clearInterval(C.timer);C.connected=true;
  C.timer=setInterval(()=>{const s=Math.floor((Date.now()-C.startAt)/1000);
    setCallStatus("Connected · "+Math.floor(s/60)+":"+pad2(s%60));},500);}
async function getMedia(kind){return getUserMediaRetry({audio:true,
  video:kind==="video"?{facingMode:"user",width:{ideal:1280},height:{ideal:720}}:false});}
function setupPC(){const pc=new RTCPeerConnection({iceServers:[]});C.pc=pc;C.iceQ=[];
  pc.onicecandidate=e=>{if(e.candidate)sendSignal("ice",(e.candidate.toJSON?e.candidate.toJSON():e.candidate),C.peerId);};
  pc.ontrack=e=>{const v=$("#remoteVideo");v.srcObject=e.streams[0];
    if(e.track.kind==="video"){$("#remoteAvatar").classList.add("hidden");v.classList.remove("hidden");}};
  pc.onconnectionstatechange=()=>{if(pc.connectionState==="connected"&&!C.connected){C.startAt=Date.now();startCallTimer();}
    if(["failed","closed","disconnected"].includes(pc.connectionState)&&C.connected&&pc.connectionState!=="disconnected")
      endCall("Connection lost",false);};
  return pc;}
function attachLocal(stream,kind){C.stream=stream;const lv=$("#localVideo");lv.srcObject=stream;
  lv.classList.toggle("no-video",kind!=="video"||!stream.getVideoTracks().length);}
async function flushIce(){const q=C.iceQ.splice(0);for(const c of q){try{await C.pc.addIceCandidate(c);}catch(e){}}}
async function startCall(kind){if(C.pc||C.pending)return;
  if(!canMedia()){showMediaHelp();return;}
  const peer=pickPeer();if(!peer){toast("No one else is online yet — open TinyHero on a second device, then call it.");return;}
  C.mode=kind;C.peerId=peer.id;C.peerName=peer.name;
  let stream;try{stream=await getMedia(kind);}
  catch(e){toast("Camera/mic: "+(e.name||e.message));showMediaHelp();return;}
  const pc=setupPC();stream.getTracks().forEach(t=>pc.addTrack(t,stream));attachLocal(stream,kind);
  showCall("active");setCallStatus("Calling "+peer.name+"…");
  try{const offer=await pc.createOffer();await pc.setLocalDescription(offer);
    await sendSignal("offer",pc.localDescription.toJSON(),peer.id);}
  catch(e){endCall("Could not start call",false);}}
function handleCallSignal(data){const{fromId,toId,kind,payload}=data||{};
  if(fromId===meId)return;if(toId&&toId!==meId)return;
  if(kind==="offer"){if(C.pc||C.pending){sendSignal("decline",null,fromId);return;}
    C.pending={fromId,fromName:data.fromName||"Someone",callKind:data.callKind||"video",offer:payload};
    C.peerId=fromId;C.peerName=C.pending.fromName;C.mode=C.pending.callKind;
    showCall("incoming");setCallStatus("Incoming "+C.mode+" call from "+C.peerName+"…");
    if(navigator.vibrate)navigator.vibrate([220,120,220,120,220]);return;}
  if(kind==="answer"){if(C.pc){C.pc.setRemoteDescription(payload).then(flushIce).catch(()=>toast("Call answer failed"));}}
  else if(kind==="ice"){if(C.pc&&C.pc.remoteDescription)C.pc.addIceCandidate(payload).catch(()=>{});
    else C.iceQ.push(payload);}
  else if(kind==="decline")endCall("Call declined",false);
  else if(kind==="hangup")endCall("Call ended",false);}
async function acceptCall(){if(!C.pending)return;
  if(!canMedia()){showMediaHelp();return;}
  const p=C.pending;C.pending=null;C.mode=p.callKind;
  let stream;try{stream=await getMedia(p.callKind);}
  catch(e){toast("Camera/mic: "+(e.name||e.message));sendSignal("decline",null,p.fromId);endCall(null,false);return;}
  const pc=setupPC();stream.getTracks().forEach(t=>pc.addTrack(t,stream));attachLocal(stream,p.callKind);
  showCall("active");setCallStatus("Connecting…");
  try{await pc.setRemoteDescription(p.offer);await flushIce();
    const ans=await pc.createAnswer();await pc.setLocalDescription(ans);
    await sendSignal("answer",pc.localDescription.toJSON(),p.fromId);}
  catch(e){endCall("Could not answer",false);}}
function endCall(msg,notify=true){const hadPeer=C.peerId;
  if(notify&&hadPeer)sendSignal("hangup",null,hadPeer);
  clearInterval(C.timer);C.timer=null;C.connected=false;
  if(C.stream)C.stream.getTracks().forEach(t=>t.stop());
  if(C.pc){try{C.pc.close();}catch(e){}}
  C.pc=null;C.stream=null;C.pending=null;C.iceQ=[];C.peerId="";C.peerName="";
  $("#remoteVideo").srcObject=null;$("#localVideo").srcObject=null;
  $("#callOverlay").classList.add("hidden");
  $("#incomingBtns").style.display="none";$("#activeBtns").style.display="none";
  $("#muteBtn").classList.remove("off");$("#camBtn").classList.remove("off");
  if(msg)toast(msg);}
/* ---------- views ---------- */
function setView(v,{keepChat=false}={}){S.view=v;
  $("#chatView").classList.toggle("hidden",v!=="chats");
  $("#filesView").classList.toggle("on",v==="files");
  $("#connectView").classList.toggle("on",v==="connect");
  $$("#bottombar button").forEach(b=>b.classList.toggle("active",b.dataset.view===v));
  $("#filesNavBtn")?.classList.toggle("active",v==="files");
  $("#connectNavBtn")?.classList.toggle("active",v==="connect");
  $$("#roomList .room-item").forEach(()=>{});
  renderRooms();
  if(v==="files")loadFs(S.fs.path).catch(e=>toast(e.message));
  if(v==="connect")loadNet();
  if(v==="chats"){if(keepChat)$("#app").classList.add("chat-open");else if(window.innerWidth<900)$("#app").classList.remove("chat-open");
    if(keepChat)scrollBottom(false);}
  else if(window.innerWidth<900)$("#app").classList.add("chat-open");}
/* ---------- wiring ---------- */
function wire(){
  const ta=$("#input");
  ta.addEventListener("input",()=>{autosize();
    if(ta.value.trim()){sendTyping(true);clearTimeout(typingTimer);typingTimer=setTimeout(()=>sendTyping(false),2600);}
    else stopTypingSend();});
  ta.addEventListener("keydown",e=>{if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();
    if(ta.value.trim())sendText();}});
  $("#composer").addEventListener("submit",e=>{e.preventDefault();
    if(ta.value.trim())sendText();else startRec();});
  $("#emojiBtn").onclick=e=>{e.stopPropagation();const p=$("#emojiPanel");
    p.classList.toggle("hidden");if(!p.classList.contains("hidden"))$("#attachMenu").classList.add("hidden");};
  $("#attachBtn").onclick=e=>{e.stopPropagation();const m=$("#attachMenu");
    m.classList.toggle("hidden");if(!m.classList.contains("hidden"))$("#emojiPanel").classList.add("hidden");};
  $("#photoBtn").onclick=()=>{$("#fileInput").accept="image/*,video/*";$("#fileInput").click();$("#attachMenu").classList.add("hidden");};
  $("#cameraBtn").onclick=()=>{$("#camInput").click();$("#attachMenu").classList.add("hidden");};
  $("#anyFileBtn").onclick=()=>{$("#fileInput").accept="";$("#fileInput").click();$("#attachMenu").classList.add("hidden");};
  $("#folderBtn").onclick=()=>{$("#folderInput").click();$("#attachMenu").classList.add("hidden");};
  $("#fileInput").onchange=e=>{uploadFiles(e.target.files,{chat:true});e.target.value="";};
  $("#camInput").onchange=e=>{uploadFiles(e.target.files,{chat:true});e.target.value="";};
  $("#folderInput").onchange=e=>{uploadFiles(e.target.files,{chat:true});e.target.value="";};
  $("#fmFileInput").onchange=e=>{uploadFiles(e.target.files,{chat:false,baseDir:S.fs.path});e.target.value="";};
  $("#fmFolderInput").onchange=e=>{uploadFiles(e.target.files,{chat:false,baseDir:S.fs.path});e.target.value="";};
  $("#recSend").onclick=()=>stopRec(true);
  $("#recCancel").onclick=()=>stopRec(false);
  document.addEventListener("pointerdown",e=>{
    if(!e.target.closest("#attachMenu")&&!e.target.closest("#attachBtn"))$("#attachMenu").classList.add("hidden");
    if(!e.target.closest("#roomMenu")&&!e.target.closest("#roomMenuBtn"))$("#roomMenu").classList.add("hidden");
    if(!e.target.closest("#emojiPanel")&&!e.target.closest("#emojiBtn"))$("#emojiPanel").classList.add("hidden");});
  $("#roomMenuBtn").onclick=e=>{e.stopPropagation();$("#roomMenu").classList.toggle("hidden");};
  $("#roomSearch").addEventListener("input",renderRooms);
  $("#backBtn").onclick=()=>{setView("chats");};
  $$("[data-goto]").forEach(b=>b.onclick=()=>setView(b.dataset.goto));
  $$("#bottombar button").forEach(b=>b.onclick=()=>setView(b.dataset.view));
  $("#filesNavBtn").onclick=()=>setView("files");
  $("#connectNavBtn").onclick=()=>setView("connect");
  $("#newRoomBtn").onclick=async()=>{
    const n=await promptText({title:"New chat",text:"Everyone who opens TinyHero will see this chat in the list.",label:"Chat name, e.g. Family",ok:"Create chat"});
    if(!n)return;try{const r=await postJSON("/api/rooms",{name:n});
      await loadState();await selectRoom(r.id,{focus:true});toast("Chat created ✓");}catch(e){toast(e.message);}};
  const deleteAll=async()=>{if(!await confirmAction({title:"Delete ALL chats?",
      text:"Every chat and message on this server will be gone. Shared files stay. This cannot be undone.",ok:"Delete all chats"}))return;
    try{await postJSON("/api/rooms/delete-all",{});S.msgs.clear();S.unread.clear();
      await loadState(false);const first=[...S.rooms.keys()][0];if(first)await selectRoom(first);
      toast("All chats deleted");}catch(e){toast(e.message);}};
  $("#deleteAllBtn").onclick=deleteAll;$("#deleteAllBtn2").onclick=deleteAll;
  $("#clearRoomBtn").onclick=async()=>{$("#roomMenu").classList.add("hidden");
    if(!await confirmAction({title:"Clear this chat?",text:"All messages in “"+(S.rooms.get(S.roomId)?.name||"")+"” will be deleted for everyone.",ok:"Clear messages"}))return;
    try{await postJSON("/api/rooms/clear",{id:S.roomId});}catch(e){toast(e.message);}};
  $("#deleteRoomBtn").onclick=async()=>{$("#roomMenu").classList.add("hidden");
    if(!await confirmAction({title:"Delete this chat?",text:"“"+(S.rooms.get(S.roomId)?.name||"")+"” and all its messages will be gone for everyone.",ok:"Delete chat"}))return;
    try{await postJSON("/api/rooms/delete",{id:S.roomId});}catch(e){toast(e.message);}};
  $("#chatSearchBtn").onclick=()=>{const b=$("#searchBar");b.classList.toggle("hidden");
    if(!b.classList.contains("hidden"))$("#msgSearch").focus();else{$("#msgSearch").value="";applyMsgSearch();}};
  $("#searchClose").onclick=()=>{$("#searchBar").classList.add("hidden");$("#msgSearch").value="";applyMsgSearch();};
  $("#msgSearch").addEventListener("input",applyMsgSearch);
  $("#messages").addEventListener("scroll",()=>{$("#jumpBtn").classList.toggle("hidden",nearBottom());});
  $("#jumpBtn").onclick=()=>scrollBottom();
  $("#meName").addEventListener("change",e=>{const v=e.target.value.trim();if(v)setMyName(v);else e.target.value=meName;});
  $("#voiceCallBtn").onclick=()=>startCall("audio");
  $("#videoCallBtn").onclick=()=>startCall("video");
  $("#acceptBtn").onclick=acceptCall;
  $("#declineBtn").onclick=()=>{if(C.pending)sendSignal("decline",null,C.pending.fromId);endCall("Declined",false);};
  $("#hangupBtn").onclick=()=>endCall(null,true);
  $("#muteBtn").onclick=e=>{const t=C.stream?.getAudioTracks()[0];if(t){t.enabled=!t.enabled;e.currentTarget.classList.toggle("off",!t.enabled);}};
  $("#camBtn").onclick=e=>{if(C.mode!=="video"){toast("Start a video call to turn the camera on");return;}
    const t=C.stream?.getVideoTracks()[0];if(t){t.enabled=!t.enabled;e.currentTarget.classList.toggle("off",!t.enabled);
      $("#localVideo").classList.toggle("no-video",!t.enabled);}};
  $("#fmUploadBtn").onclick=()=>$("#fmFileInput").click();
  $("#fmEmptyUpload").onclick=()=>$("#fmFileInput").click();
  $("#newFolderBtn").onclick=async()=>{const n=await promptText({title:"New folder",label:"Folder name",ok:"Create folder"});
    if(!n)return;try{await postJSON("/api/fs/mkdir",{path:S.fs.path,name:n});loadFs(S.fs.path).catch(()=>{});
      toast("Folder created ✓");}catch(e){toast(e.message);}};
  $("#viewModeBtn").onclick=()=>{fmMode=fmMode==="rows"?"grid":"rows";localStorage.setItem("th_fm_mode",fmMode);renderFs();};
  $("#sortSel").onchange=renderFs;
  $("#fmSearch").addEventListener("input",renderFs);
  $("#copyUrlBtn").onclick=()=>copyText(S.selUrl||location.origin+"/");
  $("#refreshNetBtn").onclick=()=>loadNet();
  $("#unlockBtn").onclick=unlock;
  $("#pinInput").addEventListener("keydown",e=>{if(e.key==="Enter")unlock();});
  $("#themeBtn").onclick=()=>{const cur=document.body.dataset.theme||(matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light");
    const nxt=cur==="dark"?"light":"dark";document.body.dataset.theme=nxt;localStorage.setItem("th_theme",nxt);
    toast(nxt==="dark"?"Dark theme 🌙":"Light theme ☀️");};
  $("#lightClose").onclick=()=>$("#lightbox").close();
  /* drag & drop + paste */
  let dragDepth=0;
  window.addEventListener("dragenter",e=>{if(e.dataTransfer?.types?.includes("Files")){dragDepth++;$("#dropHint").classList.remove("hidden");}});
  window.addEventListener("dragleave",()=>{if(--dragDepth<=0){dragDepth=0;$("#dropHint").classList.add("hidden");}});
  window.addEventListener("dragover",e=>e.preventDefault());
  window.addEventListener("drop",e=>{e.preventDefault();dragDepth=0;$("#dropHint").classList.add("hidden");
    const files=[...e.dataTransfer.files];if(!files.length)return;
    if(S.view==="files")uploadFiles(files,{chat:false,baseDir:S.fs.path});
    else{setView("chats",{keepChat:true});uploadFiles(files,{chat:true});}});
  document.addEventListener("paste",e=>{const files=[...e.clipboardData.files]||[];
    if(files.length&&S.view!=="files"){e.preventDefault();uploadFiles(files,{chat:true});}}); 
}
function applyMsgSearch(){const q=($("#msgSearch")?.value||"").trim().toLowerCase();
  let n=0;$$("#messages .msg-row").forEach(r=>{const show=!q||r.textContent.toLowerCase().includes(q);
    r.style.display=show?"":"none";if(show&&q)n++;});
  const c=$("#searchCount");if(c)c.textContent=q?(n+" found"):"";}
/* ---------- init ---------- */
function applyStoredTheme(){const t=localStorage.getItem("th_theme");if(t)document.body.dataset.theme=t;}
async function init(retry=false){
  applyStoredTheme();
  let health;try{health=await (await fetch("/api/health")).json();}
  catch(e){$("#netLabel").textContent="server unreachable — is TinyHero running?";$("#serverDot").classList.add("off");return;}
  if(health.locked){showLock();return;}
  hideLock();
  const hashRoom=(location.hash.match(/room=([^&]+)/)||[])[1];
  if(hashRoom)S.roomId=decodeURIComponent(hashRoom);
  if(meName)setMyName(meName);else{$("#meName").value="";}
  const data=await loadState();
  if(!S.rooms.has(S.roomId))S.roomId=data.room||[...S.rooms.keys()][0];
  if(S.roomId)await selectRoom(S.roomId);
  connectEvents();startPolling();heartbeat();renderPresence();updateNetLabel();
  if(!meName){const words=["Captain","Doctor","Agent","Professor","Knight","Wonder"];
    const animals=["Fox","Panda","Tiger","Owl","Wolf","Falcon","Lynx"];
    const sug=words[Math.floor(Math.random()*words.length)]+" "+animals[Math.floor(Math.random()*animals.length)]+"-"+Math.floor(10+Math.random()*89);
    setMyName(sug);
    toast("Welcome to TinyHero! You're "+meName+" here — tap your name (bottom-left) anytime to change it.",2600,"Change name",()=>{
      if(window.innerWidth<900)$("#app").classList.remove("chat-open");
      const el=$("#meName");el.focus();el.select();});
    connectEvents();}
  if(location.hash.includes("view=files"))setView("files");
  if(!window.isSecureContext){const b=$("#secureBanner");
    if(b){b.classList.remove("hidden");
      $("#secureConnectBtn").onclick=()=>setView("connect");
      $("#secureDismissBtn").onclick=()=>b.classList.add("hidden");}}
  if("serviceWorker" in navigator&&window.isSecureContext)
    navigator.serviceWorker.register("/sw.js").catch(()=>{});
}
buildEmoji();wire();
init().catch(e=>{if(e.message!=="locked"){$("#netLabel").textContent="error: "+e.message;console.error(e);}});
</script>
</body>
</html>
"""
INDEX_GZ = gzip.compress(INDEX_HTML.encode("utf-8"), compresslevel=9)

if __name__ == "__main__":
    raise SystemExit(main())



