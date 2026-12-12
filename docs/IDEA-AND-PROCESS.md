# Idea & process — architecture decisions

## The problem

Sending a file from PC to phone (or vice versa) still means cables, cloud
drives with accounts, or messenger apps that compress/mangle everything.
The “switch/LocalSend” class of apps proved the LAN-native answer works:
no internet, no account, instant. TinyHero pushes that to the extreme:
**one Python file you double-click**, printing a URL + QR, because a web page
needs no install on *any* device with a browser — including the phone that
just became the server (Termux).

## Architecture

```
 phone browser ──┐
                 ├── TCP :8787 ──► server.py (stdlib ThreadingHTTPServer)
 PC browser ─────┘                    │
                                      ├─ Store (rooms/messages, tinyhero.json, atomic)
        SSE live ◄────────────────────┤   broadcast(seq, event) → SSE queues + poll log
        poll fallback ◄───────────────┤
        WebRTC audio/video ◄─────────►│   /api/call relay only; media flows peer↔peer
        files ◄──────────────────────►│   streamed PUT/GET + Range ⇄ shared-files/
```

### Why Python stdlib only

Zero install friction is the feature. `ThreadingHTTPServer` + manual routing
covers everything; no pip, no venv, no native deps — identical behaviour on
Windows/macOS/Linux/Termux. Cost: we hand-roll chunked uploads, SSE and QR —
each isolated, tested, and small.

### Why SSE + polling (belt and suspenders)

SSE is one-way server→client, which is all chat sync needs, and it survives
NAT/hotspots trivially. Every broadcast also lands in a seq-numbered event
log (`/api/poll?since=N`), so if an AP kills long-lived connections the
client transparently polls every 2.5 s. Clients send by plain POST — no
WebSocket framing to get wrong on odd proxies.

### Why “list every address” instead of discovery

mDNS/UDP broadcast discovery fails in exactly the environments in the brief
(hotel APs with isolation, VPNs that eat broadcast, hotspot AP-only mode).
Enumerating the host's own addresses (primary-route probe + hostname
resolution), scoring them (`192.168` > `10` > `172.16/12` > CGNAT > APIPA),
and showing a QR per address always gives the user *a* working path —
including `127.0.0.1`, which needs no network at all.

### Data model

- `tinyhero.json`: `{rooms: {id: {name, created, messages[]}}, seq}`.
  Capped at 800 messages/room; written via tmp-file + `os.replace`.
- Files are **not** in the database: `shared-files/` on disk is the truth,
  messages merely reference `{path, name, size, mime}`. The file manager and
  chat therefore can never disagree.
- Presence is ephemeral (heartbeat + 40 s prune), typing ephemeral (5 s).

### Uploads/downloads

Raw-body PUT/POST (not multipart): the client streams the `File`/`Blob`
directly, so progress = `XHR.upload` and the server writes chunks to a temp
file then atomically renames (unique-ified: `name (2).ext`). Both
`Content-Length` and `Transfer-Encoding: chunked` bodies are supported.
Downloads stream with `Range`/`ETag`; HTML/SVG uploads are force-downloaded
with `Content-Security-Policy: sandbox` so a shared web page can't script
in the app origin.

### Calls

WebRTC with the server as a dumb signaling relay (`offer|answer|ice|
decline|hangup`, ≤70 KB payloads). No STUN/TURN: on a LAN, host candidates
connect directly (proven between two browser contexts). Browsers gate
mic/camera behind secure contexts — handled honestly in-app (detection +
guidance) rather than pretending it works everywhere.

### PIN lock

`--pin` stores only `sha256(pin)`; `/api/unlock` sets an `HttpOnly;
SameSite=Strict` cookie with that hash. The HTML shell is served unlocked
(it contains no data); every `/api/*` and `/files/*` route requires auth.
Default off for one-click speed; banner warns on public Wi-Fi.

## API (same-origin JSON unless noted)

| Route | Purpose |
|---|---|
| `GET /`, `/sw.js`, `/manifest.webmanifest`, `/icon.svg` | app shell (gzip), PWA |
| `GET /qr.svg?text=` | server-rendered QR (SVG) for any URL |
| `GET /api/health` | `{ok, version, locked, pin}` (public: lock-screen decision) |
| `GET /api/netinfo` | all URLs + storage |
| `GET /api/state?room=` | rooms + messages + presence bootstrap |
| `GET /api/messages?room=&after=&limit=` | incremental fetch |
| `GET /api/events` | SSE stream (`hello` + live events) |
| `GET /api/poll?since=` | missed events (SSE fallback) |
| `POST /api/rooms` / `delete` / `clear` / `delete-all` (+ REST `DELETE`) | chat CRUD |
| `POST /api/messages`, `/messages/file`, `/messages/delete`, `/messages/react` | messages |
| `POST /api/presence`, `/api/typing` | heartbeat / typing |
| `POST /api/call` | WebRTC signaling relay |
| `PUT\|POST /api/upload?dir=&name=&room=&chat=1` | streaming upload (any size) |
| `GET /files/<path>` (`?dl=1`, `Range`) | download/preview |
| `GET /api/fs?path=`, `POST /api/fs/mkdir\|delete\|rename` | file manager |
| `POST /api/unlock {pin}` | PIN cookie |

Events: `hello, message, message_deleted, reaction, room_created,
room_deleted, room_cleared, all_deleted, typing, presence, files, call`.

## Process notes

Built in layers mirroring the pengudroid kit: QR encoder first (oracle-
verified before any server code depended on it), server core second
(curl-verified), UI last (browser-verified) — each layer exercised before
the next was written on top. Screenshots/promos came last, from a script
(`tools/shoot.py`) that *drives* the app rather than posing it.
