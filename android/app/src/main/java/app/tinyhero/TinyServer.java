package app.tinyhero;

import android.content.Context;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.io.RandomAccessFile;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

/**
 * Embedded TinyHero server (Java port of server.py): same routes and JSON
 * wire format, served from the phone itself. Thread-per-connection over
 * ServerSocket, SSE + polling fallback, streaming uploads/downloads.
 */
public class TinyServer {
    public static final String VERSION = "1.2.0";
    static final int MAX_JSON = 1024 * 1024;

    static final String ICON_SVG =
            "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 192 192\">"
            + "<rect width=\"192\" height=\"192\" rx=\"44\" fill=\"#6750a4\"/>"
            + "<path d=\"M104 22 52 108h34l-14 62 66-92h-36l22-56z\" fill=\"#fff\"/></svg>";

    static final String MANIFEST =
            "{\"name\":\"TinyHero - offline LAN chat and files\",\"short_name\":\"TinyHero\","
            + "\"start_url\":\"/\",\"scope\":\"/\",\"display\":\"standalone\","
            + "\"background_color\":\"#141218\",\"theme_color\":\"#6750a4\","
            + "\"description\":\"Chat and share files between your devices. Fully offline.\","
            + "\"icons\":[{\"src\":\"/icon.svg\",\"sizes\":\"any\",\"type\":\"image/svg+xml\",\"purpose\":\"any\"}]}";

    // Android build: no service-worker shell. The app's own WebView reloads
    // the page straight from this server every time, and a stale cached shell
    // is a classic blank-screen trap — so the SW only cleans up + unregisters.
    static final String SW_JS =
            "self.addEventListener('install',e=>{self.skipWaiting();});"
            + "self.addEventListener('activate',e=>{e.waitUntil(caches.keys()"
            + ".then(ks=>Promise.all(ks.map(k=>caches.delete(k))))"
            + ".then(()=>self.registration.unregister()));});";

    static final String INDEX_CSP =
            "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
            + "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
            + "worker-src 'self' blob:; manifest-src 'self'; frame-ancestors 'none'; base-uri 'self'";

    private final Store store;
    private final byte[] indexHtml;
    private ServerSocket serverSocket;
    private ExecutorService pool;
    private volatile boolean running = false;
    private int port = -1;
    private android.net.ConnectivityManager connMgr;
    private volatile boolean bypassVpn = true;

    public void setBypassVpn(boolean v) { this.bypassVpn = v; }

    public TinyServer(byte[] indexHtml, File stateFile, File filesRoot) {
        this.indexHtml = indexHtml;
        this.store = new Store(stateFile, filesRoot);
    }

    public static TinyServer fromContext(Context ctx) throws IOException {
        byte[] html;
        try (InputStream in = ctx.getAssets().open("index.html")) {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192];
            int n;
            while ((n = in.read(buf)) > 0) bos.write(buf, 0, n);
            html = bos.toByteArray();
        }
        File base = ctx.getFilesDir();
        TinyServer server = new TinyServer(html, new File(base, "tinyhero.json"), AndroidFileRoots.resolve(ctx));
        try {
            server.connMgr = (android.net.ConnectivityManager)
                    ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            server.bypassVpn = Prefs.getBypassVpn(ctx);
        } catch (Exception ignored) {}
        return server;
    }

    public synchronized int start(int preferredPort) {
        if (running) return port;
        applyNetworkBinding();
        for (int p = preferredPort; p < preferredPort + 30; p++) {
            try {
                ServerSocket ss = new ServerSocket();
                ss.setReuseAddress(true);
                ss.bind(new InetSocketAddress("0.0.0.0", p));
                serverSocket = ss;
                port = ss.getLocalPort();
                running = true;
                pool = Executors.newCachedThreadPool(r -> {
                    Thread t = new Thread(r, "tinyhero-conn");
                    t.setDaemon(true);
                    return t;
                });
                Thread at = new Thread(this::acceptLoop, "tinyhero-accept");
                at.setDaemon(true);
                at.start();
                return port;
            } catch (IOException ignored) {
                // port busy — try next, like the desktop server
            }
        }
        return -1;
    }

    private void applyNetworkBinding() {
        if (connMgr == null) return;
        try {
            if (bypassVpn) {
                android.net.Network n = NetworkUtil.findNonVpnNetwork(connMgr);
                connMgr.bindProcessToNetwork(n); // null = unbind (system default)
            } else {
                connMgr.bindProcessToNetwork(null);
            }
        } catch (Exception ignored) {}
    }

    public synchronized void stop() {
        running = false;
        if (connMgr != null) {
            try { connMgr.bindProcessToNetwork(null); } catch (Exception ignored) {}
        }
        if (serverSocket != null) {
            try { serverSocket.close(); } catch (IOException ignored) {}
            serverSocket = null;
        }
        if (pool != null) { pool.shutdownNow(); pool = null; }
        port = -1;
    }

    public boolean isRunning() { return running && serverSocket != null; }
    public int getPort() { return port; }
    public Store getStore() { return store; }

    /** Point the file manager + uploads at a new shared folder (live, no restart). */
    public void configureFilesRoot(File root) {
        store.setFilesRoot(root);
        store.broadcastFiles();
    }

    private void acceptLoop() {
        while (running) {
            try {
                Socket s = serverSocket.accept();
                pool.execute(() -> handleClient(s));
            } catch (IOException e) {
                if (running) { /* transient accept error; keep serving */ }
            }
        }
    }

    // ---------- per-connection ----------
    private void handleClient(Socket sock) {
        try {
            sock.setTcpNoDelay(true);
            InputStream in = new BufferedInputStream(sock.getInputStream(), 16384);
            OutputStream out = new BufferedOutputStream(sock.getOutputStream(), 16384);
            while (running) {
                String reqLine = readLine(in);
                if (reqLine == null) break;
                if (reqLine.isEmpty()) continue;
                String[] parts = reqLine.split(" ");
                if (parts.length < 2) break;
                String method = parts[0].toUpperCase(Locale.ROOT);
                String target = parts[1];
                Map<String, String> headers = new LinkedHashMap<>();
                String line;
                while ((line = readLine(in)) != null && !line.isEmpty()) {
                    int c = line.indexOf(':');
                    if (c > 0) headers.put(line.substring(0, c).trim().toLowerCase(Locale.ROOT),
                            line.substring(c + 1).trim());
                }
                boolean closeReq = "close".equalsIgnoreCase(headers.getOrDefault("connection", ""));
                boolean sse = false;
                try {
                    sse = route(method, target, headers, in, out, method.equals("HEAD"));
                } catch (Store.ApiEx e) {
                    sendJson(out, e.status, errObj(e.getMessage()), false);
                    out.flush();
                    break; // body may be unread — safest to close on error
                } catch (Exception e) {
                    try { sendJson(out, 500, errObj(String.valueOf(e)), false); out.flush(); } catch (Exception ignored) {}
                    break;
                }
                if (sse || closeReq) break;
            }
            try { out.flush(); } catch (Exception ignored) {}
            sock.close();
        } catch (Exception ignored) {
            try { sock.close(); } catch (Exception ignored2) {}
        }
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream(256);
        int c;
        boolean any = false;
        while ((c = in.read()) != -1) {
            any = true;
            if (c == '\n') break;
            if (c != '\r') bos.write(c);
            if (bos.size() > 65536) break;
        }
        if (!any && bos.size() == 0) return null;
        return new String(bos.toByteArray(), StandardCharsets.UTF_8);
    }

    // ---------- routing ----------
    private boolean route(String method, String target, Map<String, String> headers,
                          InputStream in, OutputStream out, boolean headOnly) throws Exception {
        String rawPath = target;
        String rawQuery = "";
        int q = target.indexOf('?');
        if (q >= 0) { rawPath = target.substring(0, q); rawQuery = target.substring(q + 1); }
        String path = urlDecode(rawPath);
        Map<String, String> query = parseQuery(rawQuery);
        int myPort = port;

        if (method.equals("GET") || method.equals("HEAD")) {
            return routeGet(path, query, headers, in, out, headOnly, myPort);
        }
        if (method.equals("POST")) {
            if (path.equals("/api/upload")) { handleUpload(query, headers, in, out); return false; }
            return routePost(path, query, headers, in, out);
        }
        if (method.equals("PUT")) {
            if (path.equals("/api/upload")) { handleUpload(query, headers, in, out); return false; }
            throw new Store.ApiEx(404, "Not found");
        }
        if (method.equals("DELETE")) {
            routeDelete(path, query, out);
            return false;
        }
        throw new Store.ApiEx(404, "Not found");
    }

    private boolean routeGet(String path, Map<String, String> query, Map<String, String> headers,
                             InputStream in, OutputStream out, boolean headOnly, int myPort) throws Exception {
        if (path.equals("/") || path.equals("/index.html")) {
            Map<String, String> extra = new LinkedHashMap<>();
            extra.put("Cache-Control", "no-cache");
            extra.put("Content-Security-Policy", INDEX_CSP);
            sendBytes(out, 200, indexHtml, "text/html; charset=utf-8", extra, headOnly);
            return false;
        }
        if (path.equals("/manifest.webmanifest")) {
            sendBytes(out, 200, MANIFEST.getBytes(StandardCharsets.UTF_8),
                    "application/json; charset=utf-8", null, headOnly); return false;
        }
        if (path.equals("/sw.js")) {
            sendBytes(out, 200, SW_JS.getBytes(StandardCharsets.UTF_8),
                    "text/javascript; charset=utf-8", null, headOnly); return false;
        }
        if (path.equals("/icon.svg")) {
            Map<String, String> extra = new LinkedHashMap<>();
            extra.put("Cache-Control", "public, max-age=86400");
            sendBytes(out, 200, ICON_SVG.getBytes(StandardCharsets.UTF_8), "image/svg+xml", extra, headOnly);
            return false;
        }
        if (path.equals("/qr.svg")) {
            String text = query.getOrDefault("text", "");
            if (text.length() > 400) text = text.substring(0, 400);
            if (text.isEmpty()) throw new Store.ApiEx(400, "Missing ?text=");
            Map<String, String> extra = new LinkedHashMap<>();
            extra.put("Cache-Control", "private, max-age=300");
            sendBytes(out, 200, QrCode.toSvg(text).getBytes(StandardCharsets.UTF_8),
                    "image/svg+xml", extra, headOnly);
            return false;
        }
        if (path.equals("/api/health")) {
            JSONObject o = new JSONObject();
            o.put("ok", true); o.put("version", VERSION); o.put("app", "TinyHero");
            o.put("locked", false); o.put("pin", false);
            sendJson(out, 200, o, headOnly); return false;
        }
        if (path.equals("/api/netinfo")) {
            JSONObject o = new JSONObject();
            o.put("version", VERSION); o.put("pin", false);
            JSONArray urls = new JSONArray();
            for (String[] u : IpUtil.urls(myPort)) {
                JSONObject e = new JSONObject();
                e.put("label", u[0].equals("127.0.0.1") ? "This device" : u[0]);
                e.put("kind", u[1]); e.put("url", u[2]); e.put("local", u[0].equals("127.0.0.1"));
                urls.put(e);
            }
            o.put("urls", urls);
            o.put("storage", store.storageUsage());
            sendJson(out, 200, o, headOnly); return false;
        }
        if (path.equals("/api/state")) {
            String roomId = query.getOrDefault("room", "");
            JSONArray rooms = store.roomList();
            if (roomId.isEmpty() && rooms.length() > 0) roomId = rooms.getJSONObject(0).getString("id");
            JSONObject o = new JSONObject();
            o.put("version", VERSION);
            o.put("rooms", rooms);
            o.put("room", roomId);
            o.put("messages", roomId.isEmpty() ? new JSONArray() : store.roomMessages(roomId, 0, 300));
            o.put("presence", store.presenceList(""));
            o.put("storage", store.storageUsage());
            sendJson(out, 200, o, headOnly); return false;
        }
        if (path.equals("/api/messages")) {
            double after = parseDouble(query.get("after"), 0);
            int limit = (int) Math.min(parseInt(query.get("limit"), 300), 1000);
            JSONObject o = new JSONObject();
            o.put("messages", store.roomMessages(query.getOrDefault("room", ""), after, limit));
            sendJson(out, 200, o, headOnly); return false;
        }
        if (path.equals("/api/presence")) {
            JSONObject o = new JSONObject();
            o.put("people", store.presenceList(query.getOrDefault("room", "")));
            sendJson(out, 200, o, headOnly); return false;
        }
        if (path.equals("/api/poll")) {
            int since = parseInt(query.get("since"), 0);
            JSONObject o = new JSONObject();
            o.put("seq", store.currentSeq());
            o.put("events", store.eventsSince(since));
            sendJson(out, 200, o, headOnly); return false;
        }
        if (path.equals("/api/events")) {
            if (headOnly) throw new Store.ApiEx(400, "Bad request");
            handleSse(query, out);
            return true;
        }
        if (path.equals("/api/fs")) {
            JSONObject o = store.listDir(query.getOrDefault("path", ""));
            sendJson(out, 200, o, headOnly); return false;
        }
        if (path.startsWith("/files/")) {
            serveFile(path.substring("/files/".length()), query, headers, out, headOnly);
            return false;
        }
        throw new Store.ApiEx(404, "Not found");
    }

    private void handleSse(Map<String, String> query, OutputStream out) throws Exception {
        String room = query.getOrDefault("room", "");
        String clientId = query.getOrDefault("clientId", "");
        String name = query.getOrDefault("name", "Guest");
        BlockingQueue<String> queue = store.subscribe();
        try {
            StringBuilder head = new StringBuilder();
            head.append("HTTP/1.1 200 OK\r\n");
            head.append("Content-Type: text/event-stream; charset=utf-8\r\n");
            head.append("Cache-Control: no-cache, no-transform\r\n");
            head.append("Connection: keep-alive\r\n");
            head.append("X-Accel-Buffering: no\r\n");
            head.append("X-Content-Type-Options: nosniff\r\n\r\n");
            out.write(head.toString().getBytes(StandardCharsets.UTF_8));
            out.flush();
            if (!clientId.isEmpty()) store.heartbeat(clientId, name, room);
            JSONObject hello = new JSONObject();
            JSONObject ev = new JSONObject();
            ev.put("type", "hello"); ev.put("room", room);
            JSONObject data = new JSONObject();
            data.put("people", store.presenceList(room));
            ev.put("data", data);
            hello.put("seq", store.currentSeq()); hello.put("event", ev);
            out.write(("data: " + hello.toString() + "\n\n").getBytes(StandardCharsets.UTF_8));
            out.flush();
            while (true) {
                String rec = queue.poll(20, TimeUnit.SECONDS);
                if (rec == null) {
                    out.write(": ping\n\n".getBytes(StandardCharsets.UTF_8));
                } else {
                    out.write(("data: " + rec + "\n\n").getBytes(StandardCharsets.UTF_8));
                }
                out.flush();
            }
        } catch (Exception e) {
            // client went away (screen lock, wifi drop) — normal for SSE
            if (!(e instanceof InterruptedException)) throw e;
        } finally {
            store.unsubscribe(queue);
        }
    }

    private boolean routePost(String path, Map<String, String> query, Map<String, String> headers,
                              InputStream in, OutputStream out) throws Exception {
        if (path.equals("/api/unlock")) {
            readJsonBody(headers, in); // no PIN on Android build — accept & ignore
            JSONObject o = new JSONObject(); o.put("ok", true);
            sendJson(out, 200, o, false); return false;
        }
        JSONObject body = readJsonBody(headers, in);

        if (path.equals("/api/rooms")) {
            JSONObject r = store.createRoom(body.optString("name", "Chat"));
            sendJson(out, 201, r, false); return false;
        }
        if (path.equals("/api/rooms/delete")) {
            store.deleteRoom(body.optString("id", "")); sendJson(out, 200, okObj(), false); return false;
        }
        if (path.equals("/api/rooms/clear")) {
            store.clearRoom(body.optString("id", "")); sendJson(out, 200, okObj(), false); return false;
        }
        if (path.equals("/api/rooms/delete-all")) {
            store.deleteAllRooms(); sendJson(out, 200, okObj(), false); return false;
        }
        if (path.equals("/api/messages")) {
            String text = body.optString("text", "");
            if (text.trim().isEmpty()) throw new Store.ApiEx(400, "Empty message");
            JSONObject m = store.addMessage(body.optString("room", ""), body.optString("userId", ""),
                    body.optString("userName", "Guest"), text, null, "text");
            sendJson(out, 201, m, false); return false;
        }
        if (path.equals("/api/messages/file")) {
            Store.PathResult pr = store.safeJoin(body.optString("path", ""));
            if (!pr.file.isFile()) throw new Store.ApiEx(404, "File not found");
            JSONObject meta = new JSONObject();
            meta.put("path", pr.rel);
            meta.put("name", pr.file.getName());
            meta.put("size", pr.file.length());
            String mime = Store.mimeFor(pr.file.getName(), null);
            meta.put("mime", mime);
            JSONObject m = store.addMessage(body.optString("room", ""), body.optString("userId", ""),
                    body.optString("userName", "Guest"), body.optString("text", ""),
                    meta, Store.kindFor(mime));
            sendJson(out, 201, m, false); return false;
        }
        if (path.equals("/api/messages/delete")) {
            store.deleteMessage(body.optString("id", "")); sendJson(out, 200, okObj(), false); return false;
        }
        if (path.equals("/api/messages/react")) {
            store.reactMessage(body.optString("id", ""), body.optString("emoji", ""),
                    body.optString("userId", ""));
            sendJson(out, 200, okObj(), false); return false;
        }
        if (path.equals("/api/typing")) {
            store.setTyping(body.optString("userId", ""), body.optString("userName", ""),
                    body.optString("room", ""), body.optBoolean("typing", false));
            sendJson(out, 200, okObj(), false); return false;
        }
        if (path.equals("/api/presence")) {
            JSONObject o = new JSONObject();
            o.put("people", store.heartbeat(body.optString("clientId", ""),
                    body.optString("name", "Guest"), body.optString("room", "")));
            sendJson(out, 200, o, false); return false;
        }
        if (path.equals("/api/call")) {
            Object payload = body.has("payload") && !body.isNull("payload") ? body.opt("payload") : JSONObject.NULL;
            String payloadStr = payload.toString();
            if (payloadStr.length() > 70000) throw new Store.ApiEx(413, "Signal too large");
            JSONObject data = new JSONObject();
            data.put("fromId", body.optString("fromId", ""));
            data.put("fromName", body.optString("fromName", ""));
            data.put("toId", body.optString("toId", ""));
            data.put("kind", body.optString("kind", ""));
            data.put("callKind", body.optString("callKind", "video"));
            data.put("payload", payload);
            JSONObject ev = new JSONObject();
            ev.put("type", "call"); ev.put("room", body.optString("room", "")); ev.put("data", data);
            store.broadcast(ev);
            sendJson(out, 200, okObj(), false); return false;
        }
        if (path.equals("/api/fs/mkdir")) {
            Store.PathResult pr = store.safeJoin(body.optString("path", ""));
            String name = Store.sanitizeName(body.optString("name", ""), "New folder");
            File target = new File(pr.file, name);
            if (target.exists()) throw new Store.ApiEx(409, "Already exists");
            if (!target.mkdirs() && !target.exists()) throw new Store.ApiEx(500, "Could not create folder");
            store.broadcastFiles();
            JSONObject o = new JSONObject();
            o.put("path", pr.rel.isEmpty() ? name : pr.rel + "/" + name);
            sendJson(out, 201, o, false); return false;
        }
        if (path.equals("/api/fs/delete")) {
            deletePath(body.optString("path", ""));
            sendJson(out, 200, okObj(), false); return false;
        }
        if (path.equals("/api/fs/rename")) {
            Store.PathResult pr = store.safeJoin(body.optString("path", ""));
            if (!pr.file.exists()) throw new Store.ApiEx(404, "Not found");
            String newName = Store.sanitizeName(body.optString("name", ""), pr.file.getName());
            File dest = new File(pr.file.getParentFile(), newName);
            if (dest.exists() && !dest.equals(pr.file)) dest = store.uniqueTarget(dest);
            if (!pr.file.renameTo(dest)) throw new Store.ApiEx(500, "Rename failed");
            store.broadcastFiles();
            JSONObject o = new JSONObject();
            o.put("ok", true);
            o.put("path", relativeToRoot(dest));
            sendJson(out, 200, o, false); return false;
        }
        throw new Store.ApiEx(404, "Not found");
    }

    private void routeDelete(String path, Map<String, String> query, OutputStream out) throws Exception {
        if (path.equals("/api/rooms")) {
            store.deleteAllRooms();
        } else if (path.startsWith("/api/rooms/")) {
            store.deleteRoom(path.substring("/api/rooms/".length()));
        } else if (path.startsWith("/api/messages/")) {
            store.deleteMessage(path.substring("/api/messages/".length()));
        } else if (path.equals("/api/fs")) {
            deletePath(query.getOrDefault("path", ""));
        } else {
            throw new Store.ApiEx(404, "Not found");
        }
        sendJson(out, 200, okObj(), false);
    }

    private void deletePath(String rel) {
        Store.PathResult pr = store.safeJoin(rel);
        try {
            if (pr.file.getCanonicalPath().equals(store.filesRoot.getCanonicalPath())) {
                throw new Store.ApiEx(400, "Cannot delete the root folder");
            }
        } catch (IOException ignored) {}
        if (!pr.file.exists()) throw new Store.ApiEx(404, "Not found");
        deleteRecursive(pr.file);
        store.broadcastFiles();
    }

    private static void deleteRecursive(File f) {
        if (f.isDirectory()) {
            File[] kids = f.listFiles();
            if (kids != null) for (File k : kids) deleteRecursive(k);
        }
        //noinspection ResultOfMethodCallIgnored
        f.delete();
    }

    private String relativeToRoot(File f) {
        try {
            String root = store.filesRoot.getCanonicalPath();
            String p = f.getCanonicalPath();
            if (p.startsWith(root)) return p.substring(root.length()).replace(File.separator, "/").replaceFirst("^/", "");
        } catch (IOException ignored) {}
        return f.getName();
    }

    // ---------- upload ----------
    private void handleUpload(Map<String, String> query, Map<String, String> headers,
                              InputStream in, OutputStream out) throws Exception {
        Store.PathResult pr = store.safeJoin(query.getOrDefault("dir", ""));
        if (pr.file.exists() && !pr.file.isDirectory()) throw new Store.ApiEx(400, "Not a folder");
        pr.file.mkdirs();
        String name = Store.sanitizeName(query.getOrDefault("name", "file"));
        File tmp = new File(pr.file, ".upload-" + Store.newId() + ".part");
        long size;
        try (FileOutputStream fos = new FileOutputStream(tmp)) {
            size = streamBodyTo(headers, in, fos);
        } catch (Exception e) {
            //noinspection ResultOfMethodCallIgnored
            tmp.delete();
            throw e;
        }
        File fin = store.uniqueTarget(new File(pr.file, name));
        if (!tmp.renameTo(fin)) {
            // cross-device rename fallback_copy
            try (InputStream tin = new FileInputStream(tmp); FileOutputStream fos = new FileOutputStream(fin)) {
                byte[] buf = new byte[65536]; int n;
                while ((n = tin.read(buf)) > 0) fos.write(buf, 0, n);
            }
            //noinspection ResultOfMethodCallIgnored
            tmp.delete();
        }
        String rel = pr.rel.isEmpty() ? fin.getName() : pr.rel + "/" + fin.getName();
        String mime = Store.mimeFor(fin.getName(), query.getOrDefault("mime", ""));
        JSONObject meta = new JSONObject();
        meta.put("path", rel); meta.put("name", fin.getName()); meta.put("size", size); meta.put("mime", mime);
        JSONObject result = new JSONObject();
        result.put("ok", true);
        result.put("path", rel); result.put("name", fin.getName());
        result.put("size", size); result.put("mime", mime);
        String room = query.getOrDefault("room", "");
        if ("1".equals(query.getOrDefault("chat", "0")) && !room.isEmpty()) {
            JSONObject msg = store.addMessage(room, query.getOrDefault("userId", ""),
                    query.getOrDefault("userName", "Guest"), query.getOrDefault("text", ""),
                    meta, Store.kindFor(mime));
            result.put("message", msg);
        }
        store.broadcastFiles();
        sendJson(out, 201, result, false);
    }

    private long streamBodyTo(Map<String, String> headers, InputStream in, OutputStream out) throws Exception {
        long total = 0;
        byte[] buf = new byte[1024 * 1024];
        if ("chunked".equalsIgnoreCase(headers.getOrDefault("transfer-encoding", ""))) {
            while (true) {
                String sizeLine = readLine(in);
                if (sizeLine == null) throw new Store.ApiEx(400, "Upload interrupted");
                if (sizeLine.isEmpty()) continue;
                int semi = sizeLine.indexOf(';');
                if (semi >= 0) sizeLine = sizeLine.substring(0, semi);
                long size;
                try { size = Long.parseLong(sizeLine.trim(), 16); }
                catch (NumberFormatException e) { throw new Store.ApiEx(400, "Bad chunked encoding"); }
                if (size == 0) {
                    String t;
                    while ((t = readLine(in)) != null && !t.isEmpty()) { /* trailing headers */ }
                    break;
                }
                long remaining = size;
                while (remaining > 0) {
                    int want = (int) Math.min(buf.length, remaining);
                    int n = in.read(buf, 0, want);
                    if (n < 0) throw new Store.ApiEx(400, "Upload interrupted");
                    out.write(buf, 0, n);
                    total += n; remaining -= n;
                }
                // consume CRLF (or LF) after chunk
                int c = in.read();
                if (c == '\r') in.read();
            }
            return total;
        }
        long remaining = parseLong(headers.get("content-length"), 0);
        while (remaining > 0) {
            int want = (int) Math.min(buf.length, remaining);
            int n = in.read(buf, 0, want);
            if (n < 0) throw new Store.ApiEx(400, "Upload interrupted");
            out.write(buf, 0, n);
            total += n; remaining -= n;
        }
        return total;
    }

    private JSONObject readJsonBody(Map<String, String> headers, InputStream in) throws Exception {
        String te = headers.getOrDefault("transfer-encoding", "");
        long len = parseLong(headers.get("content-length"), 0);
        if (!"chunked".equalsIgnoreCase(te) && len > MAX_JSON) throw new Store.ApiEx(413, "Request too large");
        if (!"chunked".equalsIgnoreCase(te) && len == 0) return new JSONObject();
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        streamBodyTo(headers, in, bos);
        if (bos.size() > MAX_JSON) throw new Store.ApiEx(413, "Request too large");
        String s = bos.toString("UTF-8").trim();
        if (s.isEmpty()) return new JSONObject();
        try { return new JSONObject(s); }
        catch (JSONException e) { throw new Store.ApiEx(400, "Invalid JSON"); }
    }

    // ---------- file serving ----------
    private void serveFile(String rel, Map<String, String> query, Map<String, String> headers,
                           OutputStream out, boolean headOnly) throws Exception {
        Store.PathResult pr = store.safeJoin(rel);
        File f = pr.file;
        if (!f.isFile()) throw new Store.ApiEx(404, "File not found");
        long size = f.length();
        long mtime = f.lastModified();
        String mime = Store.mimeFor(f.getName(), null);
        boolean download = "1".equals(query.getOrDefault("dl", ""))
                || mime.equals("text/html") || mime.equals("application/xhtml+xml")
                || mime.equals("image/svg+xml");
        String etag = "\"" + Long.toHexString(size) + "-" + Long.toHexString(mtime / 1000) + "\"";
        long start = 0, end = size - 1;
        int status = 200;
        String range = headers.getOrDefault("range", "");
        if (range.startsWith("bytes=") && size > 0) {
            String spec = range.substring(6).split(",")[0].trim();
            int dash = spec.indexOf('-');
            try {
                if (dash == 0) {
                    long suffix = Long.parseLong(spec.substring(1));
                    start = Math.max(0, size - suffix);
                } else {
                    start = Long.parseLong(spec.substring(0, dash));
                    String b = spec.substring(dash + 1);
                    end = b.isEmpty() ? size - 1 : Long.parseLong(b);
                }
                end = Math.min(end, size - 1);
                if (start > end || start < 0) throw new NumberFormatException();
                status = 206;
            } catch (NumberFormatException e) {
                throw new Store.ApiEx(416, "Invalid range");
            }
        }
        long length = size == 0 ? 0 : end - start + 1;
        String disp = (download ? "attachment" : "inline")
                + "; filename*=UTF-8''" + urlEncodePathSegment(f.getName());
        Map<String, String> extra = new LinkedHashMap<>();
        extra.put("Accept-Ranges", "bytes");
        extra.put("ETag", etag);
        extra.put("Last-Modified", httpDate(mtime));
        extra.put("Content-Disposition", disp);
        extra.put("Content-Security-Policy", "default-src 'none'; sandbox");
        extra.put("Cache-Control", "private, max-age=60");
        if (status == 206) extra.put("Content-Range", "bytes " + start + "-" + end + "/" + size);
        writeHead(out, status, mime, length, extra);
        if (headOnly || length == 0) { out.flush(); return; }
        try (RandomAccessFile raf = new RandomAccessFile(f, "r")) {
            raf.seek(start);
            long remaining = length;
            byte[] buf = new byte[262144];
            while (remaining > 0) {
                int want = (int) Math.min(buf.length, remaining);
                int n = raf.read(buf, 0, want);
                if (n < 0) break;
                out.write(buf, 0, n);
                remaining -= n;
            }
        }
        out.flush();
    }

    // ---------- response helpers ----------
    private static String reason(int status) {
        switch (status) {
            case 200: return "OK";
            case 201: return "Created";
            case 206: return "Partial Content";
            case 400: return "Bad Request";
            case 401: return "Unauthorized";
            case 403: return "Forbidden";
            case 404: return "Not Found";
            case 409: return "Conflict";
            case 413: return "Payload Too Large";
            case 416: return "Range Not Satisfiable";
            default: return "Error";
        }
    }

    private void writeHead(OutputStream out, int status, String ctype, long contentLength,
                           Map<String, String> extra) throws IOException {
        StringBuilder sb = new StringBuilder();
        sb.append("HTTP/1.1 ").append(status).append(' ').append(reason(status)).append("\r\n");
        sb.append("Content-Type: ").append(ctype).append("\r\n");
        sb.append("Content-Length: ").append(contentLength).append("\r\n");
        sb.append("X-Content-Type-Options: nosniff\r\n");
        sb.append("Referrer-Policy: no-referrer\r\n");
        sb.append("Content-Security-Policy: default-src 'none'; sandbox\r\n");
        if (extra != null) {
            for (Map.Entry<String, String> e : extra.entrySet()) {
                // skip duplicates already emitted above unless overriding CSP (index page)
                if (e.getKey().equalsIgnoreCase("Content-Security-Policy")) {
                    // emit second CSP header value merged by replacing: simplest is to emit only override
                    // (browsers intersect multiple CSP headers; index CSP is stricter-enough superset for self)
                }
                sb.append(e.getKey()).append(": ").append(e.getValue()).append("\r\n");
            }
        }
        sb.append("\r\n");
        out.write(sb.toString().getBytes(StandardCharsets.UTF_8));
    }

    private void sendBytes(OutputStream out, int status, byte[] body, String ctype,
                           Map<String, String> extra, boolean headOnly) throws IOException {
        // Index page needs its own CSP instead of the default sandbox one:
        // strip the default when an override is supplied.
        if (extra != null && extra.containsKey("Content-Security-Policy")) {
            writeHeadCustom(out, status, ctype, body.length, extra, headOnly);
            if (!headOnly) out.write(body);
            out.flush();
            return;
        }
        writeHead(out, status, ctype, body.length, extra);
        if (!headOnly) out.write(body);
        out.flush();
    }

    private void writeHeadCustom(OutputStream out, int status, String ctype, long contentLength,
                                 Map<String, String> extra, boolean headOnly) throws IOException {
        StringBuilder sb = new StringBuilder();
        sb.append("HTTP/1.1 ").append(status).append(' ').append(reason(status)).append("\r\n");
        sb.append("Content-Type: ").append(ctype).append("\r\n");
        sb.append("Content-Length: ").append(contentLength).append("\r\n");
        sb.append("X-Content-Type-Options: nosniff\r\n");
        sb.append("Referrer-Policy: no-referrer\r\n");
        if (extra != null) {
            for (Map.Entry<String, String> e : extra.entrySet()) {
                sb.append(e.getKey()).append(": ").append(e.getValue()).append("\r\n");
            }
        }
        sb.append("\r\n");
        out.write(sb.toString().getBytes(StandardCharsets.UTF_8));
        out.flush();
    }

    private void sendJson(OutputStream out, int status, JSONObject obj, boolean headOnly) throws IOException {
        byte[] body = obj.toString().getBytes(StandardCharsets.UTF_8);
        Map<String, String> extra = new LinkedHashMap<>();
        extra.put("Cache-Control", "no-store");
        writeHead(out, status, "application/json; charset=utf-8", body.length, extra);
        if (!headOnly) out.write(body);
        out.flush();
    }

    private static JSONObject okObj() {
        JSONObject o = new JSONObject();
        try { o.put("ok", true); } catch (JSONException ignored) {}
        return o;
    }

    private static JSONObject errObj(String msg) {
        JSONObject o = new JSONObject();
        try { o.put("error", msg); } catch (JSONException ignored) {}
        return o;
    }

    // ---------- small utils ----------
    static String urlDecode(String s) {
        try { return URLDecoder.decode(s, "UTF-8"); } catch (Exception e) { return s; }
    }

    static Map<String, String> parseQuery(String raw) {
        Map<String, String> out = new LinkedHashMap<>();
        if (raw == null || raw.isEmpty()) return out;
        for (String pair : raw.split("&")) {
            int eq = pair.indexOf('=');
            if (eq < 0) out.put(urlDecode(pair), "");
            else out.put(urlDecode(pair.substring(0, eq)), urlDecode(pair.substring(eq + 1)));
        }
        return out;
    }

    static String urlEncodePathSegment(String s) {
        StringBuilder sb = new StringBuilder();
        for (byte b : s.getBytes(StandardCharsets.UTF_8)) {
            int c = b & 0xFF;
            boolean unreserved = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')
                    || c == '-' || c == '_' || c == '.' || c == '~';
            if (unreserved) sb.append((char) c);
            else sb.append(String.format(Locale.ROOT, "%%%02X", c));
        }
        return sb.toString();
    }

    static String httpDate(long millis) {
        java.text.SimpleDateFormat fmt = new java.text.SimpleDateFormat(
                "EEE, dd MMM yyyy HH:mm:ss 'GMT'", Locale.US);
        fmt.setTimeZone(java.util.TimeZone.getTimeZone("GMT"));
        return fmt.format(new java.util.Date(millis));
    }

    static long parseLong(String s, long def) {
        try { return s == null ? def : Long.parseLong(s.trim()); } catch (Exception e) { return def; }
    }

    static double parseDouble(String s, double def) {
        try { return s == null ? def : Double.parseDouble(s.trim()); } catch (Exception e) { return def; }
    }

    static int parseInt(String s, int def) {
        try { return s == null ? def : Integer.parseInt(s.trim()); } catch (Exception e) { return def; }
    }
}
