package app.tinyhero;

import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertTrue;

import org.json.JSONObject;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Host-JVM integration test of the embedded server (org.json test dep only;
 *  at Android runtime the framework provides org.json). */
public class TinyServerTest {
    private TinyServer server;
    private String base;

    @Before
    public void setUp() throws Exception {
        File dir = Files.createTempDirectory("tinyhero-test").toFile();
        server = new TinyServer("<html>tiny</html>".getBytes(StandardCharsets.UTF_8),
                new File(dir, "state.json"), new File(dir, "files"));
        int port = server.start(0);
        assertTrue("server must bind", port > 0);
        base = "http://127.0.0.1:" + server.getPort();
    }

    @After
    public void tearDown() {
        if (server != null) server.stop();
    }

    private String[] req(String method, String path, byte[] body) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(base + path).openConnection();
        c.setRequestMethod(method);
        c.setConnectTimeout(5000);
        c.setReadTimeout(5000);
        if (body != null) {
            c.setDoOutput(true);
            c.setRequestProperty("Content-Type", "application/json");
            try (OutputStream os = c.getOutputStream()) { os.write(body); }
        }
        int status = c.getResponseCode();
        InputStream is = status >= 400 ? c.getErrorStream() : c.getInputStream();
        String text = "";
        if (is != null) {
            ByteArrayOutputStream bos = new ByteArrayOutputStream();
            byte[] buf = new byte[8192]; int n;
            while ((n = is.read(buf)) > 0) bos.write(buf, 0, n);
            text = bos.toString("UTF-8");
        }
        c.disconnect();
        return new String[]{String.valueOf(status), text};
    }

    private JSONObject reqJson(String method, String path, String json) throws Exception {
        String[] r = req(method, path, json == null ? null : json.getBytes(StandardCharsets.UTF_8));
        return new JSONObject(r[1]);
    }

    @Test
    public void indexServed() throws Exception {
        String[] r = req("GET", "/", null);
        assertEquals("200", r[0]);
        assertTrue(r[1].contains("<html>tiny</html>"));
    }

    @Test
    public void healthAndState() throws Exception {
        JSONObject h = reqJson("GET", "/api/health", null);
        assertTrue(h.getBoolean("ok"));
        assertEquals(TinyServer.VERSION, h.getString("version"));
        JSONObject st = reqJson("GET", "/api/state", null);
        assertEquals("general", st.getJSONArray("rooms").getJSONObject(0).getString("id"));
    }

    @Test
    public void roomMessageUploadDownloadFlow() throws Exception {
        JSONObject room = reqJson("POST", "/api/rooms", "{\"name\":\"Family\"}");
        assertEquals("family", room.getString("id"));
        JSONObject msg = reqJson("POST", "/api/messages",
                "{\"room\":\"family\",\"userId\":\"u1\",\"userName\":\"Ana\",\"text\":\"hello android\"}");
        assertEquals("hello android", msg.getString("text"));

        byte[] blob = new byte[4096];
        for (int i = 0; i < blob.length; i++) blob[i] = (byte) (i % 251);
        String[] up = req("PUT", "/api/upload?name=blob.bin&room=family&chat=1&userId=u1&userName=Ana", blob);
        assertEquals("201", up[0]);
        JSONObject upJson = new JSONObject(up[1]);
        assertEquals("blob.bin", upJson.getString("name"));
        assertTrue(upJson.has("message"));

        HttpURLConnection c = (HttpURLConnection) new URL(base + "/files/" + upJson.getString("path")).openConnection();
        assertEquals(200, c.getResponseCode());
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        try (InputStream is = c.getInputStream()) {
            byte[] buf = new byte[8192]; int n;
            while ((n = is.read(buf)) > 0) bos.write(buf, 0, n);
        }
        c.disconnect();
        assertArrayEquals(blob, bos.toByteArray());

        JSONObject fs = reqJson("GET", "/api/fs?path=", null);
        boolean found = false;
        for (int i = 0; i < fs.getJSONArray("entries").length(); i++) {
            if ("blob.bin".equals(fs.getJSONArray("entries").getJSONObject(i).getString("name"))) found = true;
        }
        assertTrue("file manager lists uploaded file", found);
    }

    @Test
    public void traversalBlockedAndEmptyMessageRejected() throws Exception {
        String[] r = req("GET", "/files/%2e%2e/state.json", null);
        assertEquals("403", r[0]);
        String[] e = req("POST", "/api/messages",
                "{\"room\":\"general\",\"userId\":\"u\",\"userName\":\"A\",\"text\":\"  \"}".getBytes(StandardCharsets.UTF_8));
        assertEquals("400", e[0]);
    }

    @Test
    public void sseReceivesLiveMessage() throws Exception {
        List<String> lines = Collections.synchronizedList(new ArrayList<>());
        HttpURLConnection c = (HttpURLConnection) new URL(base + "/api/events?room=general&clientId=u9&name=Zed").openConnection();
        c.setConnectTimeout(5000);
        c.setReadTimeout(30000);
        InputStream is = c.getInputStream();
        Thread t = new Thread(() -> {
            try {
                java.io.BufferedReader br = new java.io.BufferedReader(new java.io.InputStreamReader(is, "UTF-8"));
                String line;
                while ((line = br.readLine()) != null) lines.add(line);
            } catch (Exception ignored) {}
        });
        t.setDaemon(true);
        t.start();
        long deadline = System.currentTimeMillis() + 5000;
        while (System.currentTimeMillis() < deadline && lines.stream().noneMatch(l -> l.contains("hello"))) Thread.sleep(50);
        assertNotNull("hello event", lines.stream().filter(l -> l.contains("hello")).findFirst().orElse(null));

        reqJson("POST", "/api/messages", "{\"room\":\"general\",\"userId\":\"u9\",\"userName\":\"Zed\",\"text\":\"via sse\"}");
        deadline = System.currentTimeMillis() + 5000;
        while (System.currentTimeMillis() < deadline && lines.stream().noneMatch(l -> l.contains("via sse"))) Thread.sleep(50);
        c.disconnect();
        assertTrue("SSE delivered live message: " + lines,
                lines.stream().anyMatch(l -> l.contains("via sse")));
    }
}
