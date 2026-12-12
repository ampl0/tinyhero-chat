package app.tinyhero;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ArrayBlockingQueue;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CopyOnWriteArrayList;

/**
 * Rooms/messages/presence/files state. Mirrors the desktop server.py wire
 * format exactly (same JSON keys) so the shared web UI works unchanged.
 * Persistence: one JSON file, written atomically (tmp + rename).
 */
public class Store {
    public static final String VERSION = "1.0.0";
    static final int KEEP_MSGS = 800;
    static final int EVENT_LOG_MAX = 800;
    static final int MAX_MSG = 8000;

    public static class ApiEx extends RuntimeException {
        public final int status;
        public ApiEx(int status, String msg) { super(msg); this.status = status; }
    }

    private final File stateFile;
    public volatile File filesRoot;
    private JSONObject roomsObj = new JSONObject(); // id -> room object
    private int seq = 0;
    private final List<JSONObject> eventLog = new ArrayList<>();
    private final List<BlockingQueue<String>> subscribers = new CopyOnWriteArrayList<>();
    private final Map<String, JSONObject> presence = new LinkedHashMap<>();

    public Store(File stateFile, File filesRoot) {
        this.stateFile = stateFile;
        this.filesRoot = filesRoot;
        if (!filesRoot.exists()) filesRoot.mkdirs();
        load();
    }

    /** Switch the shared-files root live (Settings folder picker / public storage). */
    public synchronized void setFilesRoot(File newRoot) {
        if (newRoot == null) return;
        if (!newRoot.exists()) newRoot.mkdirs();
        this.filesRoot = newRoot;
        cachedUsage = null;
        cachedUsageAt = 0;
        refreshUsageAsync();
    }

    // Cached storage totals: walking a whole-phone root on every /api/state
    // call froze the chat UI for tens of seconds. Serve stale data instantly
    // and refresh on a daemon thread at most every 30 s.
    private JSONObject cachedUsage;
    private long cachedUsageAt = 0;
    private boolean computingUsage = false;

    public JSONObject storageUsage() {
        JSONObject cached;
        synchronized (this) {
            cached = cachedUsage;
            boolean stale = cached == null || System.currentTimeMillis() - cachedUsageAt > 30000;
            if (stale && !computingUsage) refreshUsageAsyncLocked();
        }
        if (cached != null) {
            try { return new JSONObject(cached.toString()); } catch (JSONException ignored) { return cached; }
        }
        JSONObject zero = new JSONObject();
        try { zero.put("bytes", 0); zero.put("files", 0); } catch (JSONException ignored) {}
        return zero;
    }

    private void refreshUsageAsync() {
        synchronized (this) { refreshUsageAsyncLocked(); }
    }

    private void refreshUsageAsyncLocked() {
        if (computingUsage) return;
        computingUsage = true;
        File root = filesRoot;
        Thread t = new Thread(() -> {
            JSONObject u = computeUsageWalk(root);
            synchronized (Store.this) {
                cachedUsage = u;
                cachedUsageAt = System.currentTimeMillis();
                computingUsage = false;
            }
        }, "tinyhero-usage");
        t.setDaemon(true);
        t.start();
    }

    private JSONObject computeUsageWalk(File root) {
        long total = 0; int count = 0;
        java.util.ArrayDeque<File> stack = new java.util.ArrayDeque<>();
        if (root != null) stack.push(root);
        while (!stack.isEmpty()) {
            File[] kids = stack.pop().listFiles();
            if (kids == null) continue;
            for (File k : kids) {
                if (k.isDirectory()) stack.push(k);
                else { total += k.length(); count++; }
            }
        }
        JSONObject o = new JSONObject();
        try { o.put("bytes", total); o.put("files", count); } catch (JSONException ignored) {}
        return o;
    }

    // ---------- persistence ----------
    private synchronized void load() {
        try {
            if (stateFile.exists()) {
                JSONObject data = new JSONObject(readFile(stateFile));
                JSONObject r = data.optJSONObject("rooms");
                if (r != null && r.length() > 0) {
                    roomsObj = r;
                    seq = data.optInt("seq", 0);
                    return;
                }
            }
        } catch (Exception ignored) {}
        roomsObj = new JSONObject();
        try { roomsObj.put("general", blankRoom("general", "General")); } catch (JSONException ignored) {}
        saveLocked();
    }

    private static JSONObject blankRoom(String id, String name) throws JSONException {
        JSONObject r = new JSONObject();
        r.put("id", id); r.put("name", name);
        r.put("created", System.currentTimeMillis() / 1000.0);
        r.put("messages", new JSONArray());
        return r;
    }

    private synchronized void saveLocked() {
        try {
            JSONObject payload = new JSONObject();
            payload.put("rooms", roomsObj);
            payload.put("seq", seq);
            payload.put("version", VERSION);
            if (stateFile.getParentFile() != null) stateFile.getParentFile().mkdirs();
            File tmp = new File(stateFile.getParentFile(), stateFile.getName() + ".tmp");
            try (FileOutputStream fos = new FileOutputStream(tmp)) {
                fos.write(payload.toString().getBytes(StandardCharsets.UTF_8));
            }
            //noinspection ResultOfMethodCallIgnored
            tmp.renameTo(stateFile);
        } catch (Exception ignored) {}
    }

    private static String readFile(File f) throws Exception {
        java.io.ByteArrayOutputStream bos = new java.io.ByteArrayOutputStream();
        java.io.FileInputStream fis = new java.io.FileInputStream(f);
        byte[] buf = new byte[8192];
        int n;
        while ((n = fis.read(buf)) > 0) bos.write(buf, 0, n);
        fis.close();
        return bos.toString("UTF-8");
    }

    // ---------- events ----------
    public synchronized int currentSeq() { return seq; }

    public BlockingQueue<String> subscribe() {
        BlockingQueue<String> q = new ArrayBlockingQueue<>(2000);
        subscribers.add(q);
        return q;
    }

    public void unsubscribe(BlockingQueue<String> q) { subscribers.remove(q); }

    synchronized void broadcast(JSONObject event) {
        seq++;
        JSONObject rec = new JSONObject();
        try {
            rec.put("seq", seq);
            rec.put("event", event);
        } catch (JSONException ignored) {}
        eventLog.add(rec);
        if (eventLog.size() > EVENT_LOG_MAX) eventLog.subList(0, eventLog.size() - EVENT_LOG_MAX).clear();
        String line = rec.toString();
        for (BlockingQueue<String> q : subscribers) q.offer(line);
    }

    public synchronized JSONArray eventsSince(int since) {
        JSONArray out = new JSONArray();
        for (JSONObject rec : eventLog) if (rec.optInt("seq") > since) out.put(rec);
        return out;
    }

    private static JSONObject ev(String type, String room, JSONObject data) {
        JSONObject e = new JSONObject();
        try {
            e.put("type", type); e.put("room", room); e.put("data", data == null ? new JSONObject() : data);
        } catch (JSONException ignored) {}
        return e;
    }

    // ---------- rooms / messages ----------
    private JSONObject roomOr404(String id) {
        JSONObject r = roomsObj.optJSONObject(id == null ? "" : id);
        if (r == null) throw new ApiEx(404, "Chat not found");
        return r;
    }

    public synchronized JSONArray roomList() {
        JSONArray out = new JSONArray();
        try {
            Iterator<String> keys = roomsObj.keys();
            while (keys.hasNext()) {
                JSONObject r = roomsObj.getJSONObject(keys.next());
                JSONArray msgs = r.getJSONArray("messages");
                JSONObject last = msgs.length() > 0 ? msgs.getJSONObject(msgs.length() - 1) : null;
                JSONObject o = new JSONObject();
                o.put("id", r.getString("id"));
                o.put("name", r.getString("name"));
                o.put("created", r.optDouble("created", 0));
                o.put("count", msgs.length());
                o.put("lastTs", last == null ? 0 : last.optDouble("ts", 0));
                String lt = "";
                if (last != null) {
                    lt = last.optString("text", "");
                    if (lt.isEmpty() && !last.isNull("file") && last.has("file")) {
                        JSONObject f = last.optJSONObject("file");
                        if (f != null) lt = "📎 " + f.optString("name", "");
                    }
                }
                o.put("lastText", lt.length() > 90 ? lt.substring(0, 90) : lt);
                out.put(o);
            }
            // sort by lastTs desc, then created asc (simple insertion via convert to list)
            List<JSONObject> list = new ArrayList<>();
            for (int i = 0; i < out.length(); i++) list.add(out.getJSONObject(i));
            list.sort((a, b) -> {
                int c = Double.compare(b.optDouble("lastTs"), a.optDouble("lastTs"));
                return c != 0 ? c : Double.compare(a.optDouble("created"), b.optDouble("created"));
            });
            JSONArray sorted = new JSONArray();
            for (JSONObject o : list) sorted.put(o);
            return sorted;
        } catch (JSONException e) {
            return out;
        }
    }

    static String slugify(String name) {
        String s = name.toLowerCase().replaceAll("[^a-z0-9_-]", "-").replaceAll("^-+|-+$", "");
        return s.isEmpty() ? newId() : s;
    }

    public synchronized JSONObject createRoom(String name) {
        String n = name == null ? "" : name.trim().substring(0, Math.min(60, name.trim().length()));
        if (n.isEmpty()) n = "Chat";
        String base = slugify(n);
        String rid = base;
        int k = 2;
        while (roomsObj.has(rid)) rid = base + "-" + (k++);
        try {
            JSONObject room = blankRoom(rid, n);
            roomsObj.put(rid, room);
            saveLocked();
            JSONObject data = new JSONObject();
            data.put("id", rid); data.put("name", n);
            broadcast(ev("room_created", rid, data));
            JSONObject ret = new JSONObject();
            ret.put("id", rid); ret.put("name", n);
            return ret;
        } catch (JSONException e) { throw new ApiEx(500, "Internal error"); }
    }

    public synchronized void deleteRoom(String rid) {
        if (!roomsObj.has(rid)) throw new ApiEx(404, "Chat not found");
        roomsObj.remove(rid);
        try {
            if (roomsObj.length() == 0) roomsObj.put("general", blankRoom("general", "General"));
        } catch (JSONException ignored) {}
        saveLocked();
        JSONObject d = new JSONObject();
        try { d.put("id", rid); } catch (JSONException ignored) {}
        broadcast(ev("room_deleted", rid, d));
    }

    public synchronized void deleteAllRooms() {
        roomsObj = new JSONObject();
        try { roomsObj.put("general", blankRoom("general", "General")); } catch (JSONException ignored) {}
        saveLocked();
        broadcast(ev("all_deleted", "", new JSONObject()));
    }

    public synchronized void clearRoom(String rid) {
        JSONObject r = roomOr404(rid);
        try { r.put("messages", new JSONArray()); } catch (JSONException ignored) {}
        saveLocked();
        JSONObject d = new JSONObject();
        try { d.put("id", rid); } catch (JSONException ignored) {}
        broadcast(ev("room_cleared", rid, d));
    }

    public synchronized JSONObject addMessage(String roomId, String userId, String userName,
                                               String text, JSONObject file, String kind) {
        JSONObject room = roomOr404(roomId);
        try {
            JSONObject msg = new JSONObject();
            msg.put("id", newId());
            msg.put("room", roomId);
            msg.put("userId", userId == null ? "" : userId);
            String un = userName == null ? "" : userName.trim();
            msg.put("userName", un.isEmpty() ? "Guest" : un.substring(0, Math.min(40, un.length())));
            String t = text == null ? "" : text;
            msg.put("text", t.length() > MAX_MSG ? t.substring(0, MAX_MSG) : t);
            msg.put("kind", kind);
            if (file == null) msg.put("file", JSONObject.NULL); else msg.put("file", file);
            msg.put("ts", System.currentTimeMillis() / 1000.0);
            msg.put("reactions", new JSONObject());
            JSONArray msgs = room.getJSONArray("messages");
            msgs.put(msg);
            while (msgs.length() > KEEP_MSGS) msgs.remove(0);
            saveLocked();
            broadcast(ev("message", roomId, msg));
            return new JSONObject(msg.toString());
        } catch (JSONException e) { throw new ApiEx(500, "Internal error"); }
    }

    public synchronized JSONArray roomMessages(String rid, double afterTs, int limit) {
        JSONObject room = roomOr404(rid);
        JSONArray out = new JSONArray();
        try {
            JSONArray msgs = room.getJSONArray("messages");
            for (int i = Math.max(0, msgs.length() - limit); i < msgs.length(); i++) {
                JSONObject m = msgs.getJSONObject(i);
                if (afterTs == 0 || m.optDouble("ts") > afterTs) out.put(m);
            }
        } catch (JSONException ignored) {}
        return out;
    }

    private static class Found { JSONObject room; JSONObject msg; }

    private Found findLocked(String mid) {
        Found f = new Found();
        try {
            Iterator<String> keys = roomsObj.keys();
            while (keys.hasNext()) {
                JSONObject room = roomsObj.getJSONObject(keys.next());
                JSONArray msgs = room.getJSONArray("messages");
                for (int i = 0; i < msgs.length(); i++) {
                    JSONObject m = msgs.getJSONObject(i);
                    if (mid != null && mid.equals(m.optString("id"))) { f.room = room; f.msg = m; return f; }
                }
            }
        } catch (JSONException ignored) {}
        return f;
    }

    public synchronized void deleteMessage(String mid) {
        Found f = findLocked(mid);
        if (f.msg == null) throw new ApiEx(404, "Message not found");
        try {
            JSONArray msgs = f.room.getJSONArray("messages");
            JSONArray keep = new JSONArray();
            for (int i = 0; i < msgs.length(); i++) {
                JSONObject m = msgs.getJSONObject(i);
                if (!mid.equals(m.optString("id"))) keep.put(m);
            }
            f.room.put("messages", keep);
        } catch (JSONException ignored) {}
        saveLocked();
        JSONObject d = new JSONObject();
        try { d.put("id", mid); } catch (JSONException ignored) {}
        broadcast(ev("message_deleted", f.room.optString("id"), d));
    }

    public synchronized void reactMessage(String mid, String emoji, String userId) {
        if (emoji == null) emoji = "";
        emoji = emoji.trim();
        if (emoji.length() > 8) emoji = emoji.substring(0, 8);
        if (emoji.isEmpty()) throw new ApiEx(400, "Missing emoji");
        Found f = findLocked(mid);
        if (f.msg == null) throw new ApiEx(404, "Message not found");
        try {
            JSONObject reactions = f.msg.optJSONObject("reactions");
            if (reactions == null) { reactions = new JSONObject(); f.msg.put("reactions", reactions); }
            JSONArray users = reactions.optJSONArray(emoji);
            if (users == null) users = new JSONArray();
            boolean present = false;
            for (int i = 0; i < users.length(); i++) if (userId != null && userId.equals(users.optString(i))) { present = true; users.remove(i); break; }
            if (!present) users.put(userId);
            if (users.length() == 0) reactions.remove(emoji); else reactions.put(emoji, users);
            saveLocked();
            JSONObject d = new JSONObject();
            d.put("id", mid); d.put("reactions", reactions);
            broadcast(ev("reaction", f.room.optString("id"), d));
        } catch (JSONException e) { throw new ApiEx(500, "Internal error"); }
    }

    // ---------- presence ----------
    public synchronized JSONArray presenceList(String roomId) {
        double cutoff = System.currentTimeMillis() / 1000.0 - 40;
        JSONArray out = new JSONArray();
        Iterator<Map.Entry<String, JSONObject>> it = presence.entrySet().iterator();
        while (it.hasNext()) {
            JSONObject p = it.next().getValue();
            if (p.optDouble("last", 0) < cutoff) { it.remove(); continue; }
            if (roomId == null || roomId.isEmpty() || roomId.equals(p.optString("room", ""))) {
                try { out.put(new JSONObject(p.toString())); } catch (JSONException ignored) {}
            }
        }
        return out;
    }

    public synchronized JSONArray heartbeat(String clientId, String name, String roomId) {
        if (clientId == null || clientId.isEmpty()) return presenceList(roomId);
        double now = System.currentTimeMillis() / 1000.0;
        JSONObject cur = presence.get(clientId);
        boolean changed = cur == null
                || !name.equals(cur.optString("name")) || !roomId.equals(cur.optString("room", ""));
        JSONObject p = new JSONObject();
        try {
            p.put("id", clientId);
            p.put("name", name == null || name.isEmpty() ? "Guest" : name.substring(0, Math.min(40, name.length())));
            p.put("room", roomId == null ? "" : roomId);
            p.put("last", now);
            boolean typing = cur != null && cur.optBoolean("typing")
                    && now - cur.optDouble("typing_at", 0) < 5;
            p.put("typing", typing);
            p.put("typing_at", cur != null ? cur.optDouble("typing_at", 0) : 0);
        } catch (JSONException ignored) {}
        presence.put(clientId, p);
        if (changed) broadcastPresence(roomId);
        return presenceList(roomId);
    }

    public synchronized void setTyping(String clientId, String name, String roomId, boolean typing) {
        if (clientId == null || clientId.isEmpty()) return;
        double now = System.currentTimeMillis() / 1000.0;
        JSONObject p = presence.get(clientId);
        if (p == null) p = new JSONObject();
        try {
            p.put("id", clientId);
            p.put("name", name == null || name.isEmpty() ? "Guest" : name.substring(0, Math.min(40, name.length())));
            p.put("room", roomId == null ? "" : roomId);
            p.put("last", now);
            p.put("typing", typing);
            p.put("typing_at", now);
        } catch (JSONException ignored) {}
        presence.put(clientId, p);
        JSONObject d = new JSONObject();
        try { d.put("userId", clientId); d.put("name", p.optString("name")); d.put("typing", typing); }
        catch (JSONException ignored) {}
        broadcast(ev("typing", roomId == null ? "" : roomId, d));
    }

    public synchronized void broadcastPresence(String roomId) {
        JSONObject d = new JSONObject();
        try {
            d.put("people", presenceList(roomId));
            d.put("all", presenceList(""));
        } catch (JSONException ignored) {}
        broadcast(ev("presence", roomId == null ? "" : roomId, d));
    }

    // ---------- filesystem ----------
    public static class PathResult { public File file; public String rel; }

    public PathResult safeJoin(String rel) {
        String r = rel == null ? "" : rel.replace("\\", "/");
        List<String> parts = new ArrayList<>();
        for (String p : r.split("/")) {
            if (p.isEmpty() || p.equals(".")) continue;
            if (p.equals("..")) throw new ApiEx(403, "Invalid path");
            parts.add(p);
        }
        File root = filesRoot;
        try {
            File rootCanon = root.getCanonicalFile();
            File target = parts.isEmpty() ? rootCanon : new File(rootCanon, String.join(File.separator, parts));
            File targetCanon = target.getCanonicalFile();
            String rootPath = rootCanon.getPath();
            if (!targetCanon.getPath().equals(rootPath) && !targetCanon.getPath().startsWith(rootPath + File.separator)) {
                throw new ApiEx(403, "Invalid path");
            }
            PathResult out = new PathResult();
            out.file = targetCanon;
            out.rel = String.join("/", parts);
            return out;
        } catch (java.io.IOException e) {
            throw new ApiEx(403, "Invalid path");
        }
    }

    public File uniqueTarget(File target) {
        if (!target.exists()) return target;
        String name = target.getName();
        int dot = name.lastIndexOf('.');
        String stem = dot > 0 ? name.substring(0, dot) : name;
        String suffix = dot > 0 ? name.substring(dot) : "";
        for (int n = 2; n < 10000; n++) {
            File cand = new File(target.getParentFile(), stem + " (" + n + ")" + suffix);
            if (!cand.exists()) return cand;
        }
        return new File(target.getParentFile(), stem + "-" + newId() + suffix);
    }

    public JSONObject listDir(String rel) {
        PathResult pr = safeJoin(rel);
        if (!pr.file.exists()) pr.file.mkdirs();
        if (!pr.file.isDirectory()) throw new ApiEx(400, "Not a folder");
        JSONArray entries = new JSONArray();
        File[] kids = pr.file.listFiles();
        List<File> list = new ArrayList<>();
        if (kids != null) for (File k : kids) list.add(k);
        list.sort((a, b) -> {
            if (a.isDirectory() != b.isDirectory()) return a.isDirectory() ? -1 : 1;
            return a.getName().toLowerCase().compareTo(b.getName().toLowerCase());
        });
        for (File child : list) {
            JSONObject e = new JSONObject();
            try {
                e.put("name", child.getName());
                e.put("path", pr.rel.isEmpty() ? child.getName() : pr.rel + "/" + child.getName());
                e.put("type", child.isDirectory() ? "dir" : "file");
                e.put("size", child.isDirectory() ? 0 : child.length());
                e.put("mtime", child.lastModified() / 1000.0);
                e.put("mime", child.isFile() ? mimeFor(child.getName(), null) : "");
                entries.put(e);
            } catch (JSONException ignored) {}
        }
        JSONObject out = new JSONObject();
        try {
            out.put("path", pr.rel);
            out.put("entries", entries);
            out.put("storage", storageUsage());
        } catch (JSONException ignored) {}
        return out;
    }


    public void broadcastFiles() {
        broadcast(ev("files", "", new JSONObject()));
    }

    // ---------- statics ----------
    public static String newId() {
        return UUID.randomUUID().toString().replace("-", "").substring(0, 16);
    }

    public static String sanitizeName(String name) { return sanitizeName(name, "file"); }

    public static String sanitizeName(String name, String fallback) {
        String n = name == null ? "" : name.replace("\\", "/");
        int slash = n.lastIndexOf('/');
        if (slash >= 0) n = n.substring(slash + 1);
        n = n.replaceAll("[\\u0000-\\u001f\\u007f<>:\"|?*/]", "_").trim();
        while (n.startsWith(".")) n = n.substring(1);
        n = n.replaceAll("\\s+", " ").trim();
        if (n.length() > 180) n = n.substring(0, 180).trim();
        return n.isEmpty() ? fallback : n;
    }

    public static String mimeFor(String name, String given) {
        if (given != null && !given.isEmpty() && !given.equals("application/octet-stream")) {
            int semi = given.indexOf(';');
            return (semi >= 0 ? given.substring(0, semi) : given).trim();
        }
        String ext = "";
        int dot = name == null ? -1 : name.lastIndexOf('.');
        if (dot >= 0) ext = name.substring(dot + 1).toLowerCase();
        switch (ext) {
            case "png": return "image/png";
            case "jpg": case "jpeg": return "image/jpeg";
            case "gif": return "image/gif";
            case "webp": return "image/webp";
            case "svg": return "image/svg+xml";
            case "mp4": return "video/mp4";
            case "webm": return "video/webm";
            case "mov": return "video/quicktime";
            case "mp3": return "audio/mpeg";
            case "wav": return "audio/wav";
            case "ogg": case "opus": return "audio/ogg";
            case "m4a": return "audio/mp4";
            case "txt": return "text/plain";
            case "html": return "text/html";
            case "pdf": return "application/pdf";
            case "json": return "application/json";
            case "zip": return "application/zip";
            default: return "application/octet-stream";
        }
    }

    public static String kindFor(String mime) {
        if (mime == null) return "file";
        if (mime.startsWith("image/")) return "image";
        if (mime.startsWith("video/")) return "video";
        if (mime.startsWith("audio/")) return "audio";
        return "file";
    }
}
