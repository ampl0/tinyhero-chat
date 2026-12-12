"""TinyHero integration tests — stdlib only. Run: python3 -m unittest discover -s tests -v"""
import hashlib, http.client, json, sys, tempfile, threading, time, unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402


class Client:
    def __init__(self, port):
        self.port = port

    def req(self, method, path, body=None, headers=None, raw=False):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        data = None
        hdrs = dict(headers or {})
        if body is not None and not raw:
            data = json.dumps(body).encode()
            hdrs.setdefault("Content-Type", "application/json")
        elif body is not None:
            data = body
        conn.request(method, path, body=data, headers=hdrs)
        r = conn.getresponse()
        payload = r.read()
        out_headers = {k.lower(): v for k, v in r.getheaders()}
        conn.close()
        return r.status, out_headers, payload

    def json(self, method, path, body=None, headers=None):
        status, _h, payload = self.req(method, path, body, headers)
        return status, json.loads(payload.decode() or "{}")


class SSEClient:
    """One live SSE subscriber collecting decoded events."""
    def __init__(self, port, room="general", client_id="u-sse", name="SSE User"):
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        self.conn.request("GET", f"/api/events?room={room}&clientId={client_id}&name={name}")
        self.resp = self.conn.getresponse()
        self.events = []
        self.lock = threading.Lock()
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self):
        try:
            while True:
                line = self.resp.readline()
                if not line:
                    break
                line = line.strip()
                if line.startswith(b"data:"):
                    with self.lock:
                        self.events.append(json.loads(line[5:].decode()))
        except Exception:
            pass

    def wait_for(self, pred, timeout=5):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                for rec in self.events:
                    if pred(rec.get("event") or {}):
                        return rec
            time.sleep(0.05)
        return None

    def close(self):
        try:
            self.resp.close(); self.conn.close()
        except Exception:
            pass


class TinyHeroTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = server.build_store(str(self.root / "files"), str(self.root / "state.json"), pin="")
        self.httpd = server.make_server(self.store, "127.0.0.1", 0)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.c = Client(self.port)

    def tearDown(self):
        self.httpd.shutdown(); self.httpd.server_close()
        self.tmp.cleanup()

    # ---------- pages / assets ----------
    def test_index_manifest_sw_icon(self):
        st, _h, body = self.c.req("GET", "/")
        self.assertEqual(st, 200)
        html = body.decode()
        for marker in ("TinyHero", "New chat", "Connect", "Files", "/qr.svg", "voice"):
            self.assertIn(marker, html)
        st, _h, body = self.c.req("GET", "/manifest.webmanifest")
        self.assertEqual(st, 200)
        self.assertIn("TinyHero", json.loads(body)["name"])
        st, _h, body = self.c.req("GET", "/sw.js")
        self.assertEqual(st, 200); self.assertIn("tinyhero", body.decode())
        st, _h, body = self.c.req("GET", "/icon.svg")
        self.assertEqual(st, 200); self.assertIn("<svg", body.decode())

    def test_health_and_state_shape(self):
        st, data = self.c.json("GET", "/api/health")
        self.assertEqual((st, data["ok"], data["locked"]), (200, True, False))
        st, data = self.c.json("GET", "/api/state")
        self.assertEqual(st, 200)
        self.assertEqual(data["rooms"][0]["id"], "general")

    # ---------- QR ----------
    def test_qr_golden_vector_v1(self):
        expected = """111111100110101111111
100000101100101000001
101110100000101011101
101110100011001011101
101110101100101011101
100000100100101000001
111111101010101111111
000000000011100000000
101010100101000010010
101001000110001100010
100010111110110111111
101100011110000010010
101100111000111110100
000000001111010000110
111111100011000110111
100000100111100100001
101110101111001010100
101110100001001110110
101110101010101010101
100000100011000010010
111111101101101100111""".splitlines()
        self.assertEqual(server._qr_run("HELLO WORLD"), expected)

    def test_qr_sizes_by_capacity(self):
        for text, version in [("a" * 14, 1), ("a" * 15, 2), ("a" * 62, 4),
                              ("a" * 122, 7), ("a" * 180, 9), ("a" * 213, 10)]:
            rows = server._qr_run(text)
            self.assertEqual(len(rows), 4 * version + 17, text[:10])
            self.assertTrue(all(len(r) == len(rows) for r in rows))
        with self.assertRaises(ValueError):
            server._qr_run("a" * 214)

    def test_qr_endpoint_and_opencv_decode(self):
        st, _h, body = self.c.req("GET", "/qr.svg?text=" + "http%3A%2F%2F127.0.0.1%3A8787%2F")
        self.assertEqual(st, 200); self.assertIn("<svg", body.decode())
        try:
            import cv2, numpy as np
        except ImportError:
            self.skipTest("opencv not available in this environment")
        text = "http://192.168.43.1:8787/"
        rows = server._qr_run(text); q, s = 4, 8
        img = np.ones(((len(rows) + 2 * q) * s,) * 2, dtype=np.uint8) * 255
        for y, row in enumerate(rows):
            for x, ch in enumerate(row):
                if ch == "1":
                    img[(y + q) * s:(y + q + 1) * s, (x + q) * s:(x + q + 1) * s] = 0
        decoded, _pts, _ = cv2.QRCodeDetector().detectAndDecode(img)
        self.assertEqual(decoded, text)

    # ---------- rooms & messages ----------
    def test_room_create_message_persistence(self):
        st, room = self.c.json("POST", "/api/rooms", {"name": "Family"})
        self.assertEqual(st, 201)
        st, msg = self.c.json("POST", "/api/messages",
                              {"room": "family", "userId": "u1", "userName": "Ana", "text": "hi <b>there</b>"})
        self.assertEqual(st, 201)
        st, data = self.c.json("GET", "/api/messages?room=family")
        self.assertEqual(data["messages"][0]["text"], "hi <b>there</b>")
        # reload from disk
        store2 = server.Store(self.root / "state.json", self.root / "files")
        self.assertIn("family", store2.rooms)
        self.assertEqual(store2.rooms["family"]["messages"][0]["id"], msg["id"])

    def test_empty_message_rejected_and_unknown_room(self):
        st, _ = self.c.json("POST", "/api/messages",
                            {"room": "general", "userId": "u1", "userName": "A", "text": "  "})
        self.assertEqual(st, 400)
        st, _ = self.c.json("GET", "/api/messages?room=nope")
        self.assertEqual(st, 404)

    def test_delete_room_clear_and_delete_all(self):
        self.c.json("POST", "/api/rooms", {"name": "Temp Room"})
        self.c.json("POST", "/api/messages", {"room": "temp-room", "userId": "u", "userName": "A", "text": "x"})
        st, _ = self.c.json("POST", "/api/rooms/clear", {"id": "temp-room"})
        self.assertEqual(st, 200)
        _st, data = self.c.json("GET", "/api/messages?room=temp-room")
        self.assertEqual(data["messages"], [])
        self.c.json("POST", "/api/rooms/delete", {"id": "temp-room"})
        st, _ = self.c.json("GET", "/api/messages?room=temp-room")
        self.assertEqual(st, 404)
        self.c.json("POST", "/api/rooms", {"name": "Again"})
        st, _ = self.c.json("DELETE", "/api/rooms")
        self.assertEqual(st, 200)
        _st, data = self.c.json("GET", "/api/state")
        self.assertEqual([r["id"] for r in data["rooms"]], ["general"])

    def test_delete_message_and_reactions(self):
        _st, msg = self.c.json("POST", "/api/messages",
                               {"room": "general", "userId": "u1", "userName": "A", "text": "react to me"})
        self.c.json("POST", "/api/messages/react", {"id": msg["id"], "emoji": "❤️", "userId": "u2"})
        _st, data = self.c.json("GET", "/api/messages?room=general")
        self.assertEqual(data["messages"][0]["reactions"], {"❤️": ["u2"]})
        self.c.json("POST", "/api/messages/react", {"id": msg["id"], "emoji": "❤️", "userId": "u2"})  # toggle off
        _st, data = self.c.json("GET", "/api/messages?room=general")
        self.assertEqual(data["messages"][0]["reactions"], {})
        self.c.json("POST", "/api/messages/delete", {"id": msg["id"]})
        _st, data = self.c.json("GET", "/api/messages?room=general")
        self.assertEqual(data["messages"], [])

    # ---------- realtime ----------
    def test_sse_two_subscribers_get_message(self):
        a, b = SSEClient(self.port, client_id="a1", name="A"), SSEClient(self.port, client_id="b1", name="B")
        try:
            self.assertIsNotNone(a.wait_for(lambda e: e.get("type") == "hello"))
            self.c.json("POST", "/api/messages",
                        {"room": "general", "userId": "a1", "userName": "A", "text": "live sync!"})
            for client in (a, b):
                rec = client.wait_for(lambda e: e.get("type") == "message"
                                      and (e.get("data") or {}).get("text") == "live sync!")
                self.assertIsNotNone(rec, "subscriber missed live message")
        finally:
            a.close(); b.close()

    def test_poll_fallback_and_typing_presence_call(self):
        self.c.json("POST", "/api/presence", {"clientId": "u9", "name": "Zed", "room": "general"})
        st, data = self.c.json("GET", "/api/presence?room=general")
        self.assertTrue(any(p["name"] == "Zed" for p in data["people"]))
        self.c.json("POST", "/api/messages", {"room": "general", "userId": "u9", "userName": "Zed", "text": "poll me"})
        st, data = self.c.json("GET", "/api/poll?since=0")
        types = [r["event"]["type"] for r in data["events"]]
        self.assertIn("message", types)
        since = data["seq"]
        self.c.json("POST", "/api/typing", {"userId": "u9", "userName": "Zed", "room": "general", "typing": True})
        st, data2 = self.c.json("GET", f"/api/poll?since={since}")
        self.assertTrue(any(r["event"]["type"] == "typing" for r in data2["events"]))
        offer = {"type": "offer", "sdp": "v=0 fake-sdp"}
        st, _ = self.c.json("POST", "/api/call", {"room": "general", "fromId": "u9", "fromName": "Zed",
                                                  "toId": "u1", "kind": "offer", "callKind": "video", "payload": offer})
        self.assertEqual(st, 200)
        st, data3 = self.c.json("GET", f"/api/poll?since={since}")
        calls = [r["event"] for r in data3["events"] if r["event"]["type"] == "call"]
        self.assertTrue(calls and calls[0]["data"]["payload"] == offer and calls[0]["data"]["callKind"] == "video")

    # ---------- files ----------
    def test_upload_download_roundtrip_and_collision(self):
        blob = bytes(range(256)) * 40
        sha = hashlib.sha256(blob).hexdigest()
        # PUT with raw body via req()
        st, _h, body = self.c.req("PUT", "/api/upload?name=blob.bin&room=general&chat=1&userId=u1&userName=Ana",
                                  blob, raw=True)
        self.assertEqual(st, 201)
        up = json.loads(body)
        self.assertEqual(up["name"], "blob.bin")
        self.assertEqual(up["message"]["kind"], "file")
        st, _h, got = self.c.req("GET", "/files/" + up["path"])
        self.assertEqual(hashlib.sha256(got).hexdigest(), sha)
        st, _h, body2 = self.c.req("PUT", "/api/upload?name=blob.bin", b"second", raw=True)
        up2 = json.loads(body2)
        self.assertEqual(up2["name"], "blob (2).bin")  # never silently overwrite

    def test_chunked_upload_and_range(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        def gen():
            yield b"chunk-one-"
            yield b"chunk-two-"
            yield b"chunk-three"
        conn.request("POST", "/api/upload?name=chunked.txt", body=gen(), encode_chunked=True)
        r = conn.getresponse(); self.assertEqual(r.status, 201); r.read(); conn.close()
        st, _h, body = self.c.req("GET", "/files/chunked.txt", headers={"Range": "bytes=6-10"})
        self.assertEqual(st, 206)
        self.assertEqual(body, b"one-c")
        st, _h, body = self.c.req("GET", "/files/chunked.txt", headers={"Range": "bytes=-5"})
        self.assertEqual(body, b"three")

    def test_fs_manager_ops_and_send_to_chat(self):
        self.c.req("PUT", "/api/upload?dir=Docs&name=note.txt", b"hello fs", raw=True)
        st, data = self.c.json("POST", "/api/fs/mkdir", {"path": "Docs", "name": "Sub"})
        self.assertEqual(st, 201)
        st, data = self.c.json("GET", "/api/fs?path=Docs")
        names = [e["name"] for e in data["entries"]]
        self.assertEqual(names, ["Sub", "note.txt"])  # dirs first
        st, _ = self.c.json("POST", "/api/fs/rename", {"path": "Docs/note.txt", "name": "renamed.txt"})
        self.assertEqual(st, 200)
        st, msg = self.c.json("POST", "/api/messages/file",
                              {"room": "general", "path": "Docs/renamed.txt", "userId": "u1", "userName": "Ana"})
        self.assertEqual(st, 201); self.assertEqual(msg["kind"], "file")
        self.c.json("POST", "/api/fs/delete", {"path": "Docs/renamed.txt"})
        _st, data = self.c.json("GET", "/api/fs?path=Docs")
        self.assertEqual([e["name"] for e in data["entries"]], ["Sub"])

    def test_path_traversal_blocked_everywhere(self):
        for path in ["/api/fs?path=../..", "/files/../state.json", "/files/%2e%2e/state.json"]:
            st, _h, _b = self.c.req("GET", path)
            self.assertIn(st, (400, 403), path)
        st, _h, _b = self.c.req("PUT", "/api/upload?dir=../evil&name=x.txt", b"x", raw=True)
        self.assertEqual(st, 403)
        self.assertFalse((self.root / "evil").exists())

    def test_html_upload_is_forced_download(self):
        self.c.req("PUT", "/api/upload?name=evil.html", b"<script>alert(1)</script>", raw=True)
        st, hdrs, _b = self.c.req("GET", "/files/evil.html")
        self.assertEqual(st, 200)
        self.assertTrue(hdrs["content-disposition"].startswith("attachment"))
        self.assertIn("sandbox", hdrs["content-security-policy"])

    # ---------- PIN mode ----------
    def test_pin_lock_flow(self):
        store = server.build_store(str(self.root / "files2"), str(self.root / "state2.json"), pin="1234")
        httpd = server.make_server(store, "127.0.0.1", 0)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True); t.start()
        c = Client(port)
        try:
            st, data = c.json("GET", "/api/health")
            self.assertTrue(data["locked"] and data["pin"])
            st, _ = c.json("GET", "/api/state")
            self.assertEqual(st, 401)
            st, _h, _b = c.req("GET", "/")          # shell still served (shows lock screen)
            self.assertEqual(st, 200)
            st, _ = c.json("POST", "/api/unlock", {"pin": "0000"})
            self.assertEqual(st, 401)
            st, hdrs, _b = c.req("POST", "/api/unlock", {"pin": "1234"})
            self.assertEqual(st, 200)
            cookie = hdrs["set-cookie"].split(";")[0]
            st, _ = c.json("GET", "/api/state", headers={"Cookie": cookie})
            self.assertEqual(st, 200)
        finally:
            httpd.shutdown(); httpd.server_close()

    # ---------- netinfo ----------
    def test_netinfo_lists_localhost_first(self):
        st, data = self.c.json("GET", "/api/netinfo")
        self.assertEqual(st, 200)
        self.assertTrue(data["urls"][0]["url"].startswith("http://127.0.0.1:"))
        self.assertIn("storage", data)


if __name__ == "__main__":
    unittest.main()
