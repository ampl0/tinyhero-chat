package app.tinyhero;

import android.Manifest;
import android.content.ActivityNotFoundException;
import android.content.pm.PackageManager;
import android.media.MediaPlayer;
import android.media.MediaRecorder;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.view.LayoutInflater;
import android.view.Menu;
import android.view.MenuItem;
import android.view.View;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AlertDialog;
import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.Toolbar;

import com.google.android.material.button.MaterialButton;

import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Production control screen: hero server card (status pill, primary address,
 * start/stop, open chat, port/settings), tappable address rows (each opens a
 * bottom sheet with QR + Open/Share/Copy + reachability test), primary QR.
 */
public class MainActivity extends AppCompatActivity {
    private TinyServer server;
    private TextView statusPill;
    private TextView primaryAddress;
    private MaterialButton toggleBtn;
    private MaterialButton openChatBtn;
    private MaterialButton portSettingsBtn;
    private LinearLayout addressesContainer;
    private ImageView qrImage;
    private TextView vpnHintText;
    private final ExecutorService bg = Executors.newCachedThreadPool();
    private com.google.android.material.button.MaterialButton micTestBtn;
    private MediaRecorder recorder;
    private java.io.File micTestFile;
    private boolean recordingMic = false;
    private boolean pendingMicTest = false;
    private boolean pendingCaptureVideo = false;
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final Runnable micStopRunnable = () -> { if (recordingMic) stopMicTest(true); };
    private static final int PERM_MIC = 301;
    private static final int PERM_CAMERA = 302;
    private static final int REQ_CAPTURE_IMG = 2002;
    private static final int REQ_CAPTURE_VID = 2003;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        server = ((TinyHeroApp) getApplication()).getServer();

        Toolbar toolbar = findViewById(R.id.toolbar);
        setSupportActionBar(toolbar);

        statusPill = findViewById(R.id.statusPill);
        primaryAddress = findViewById(R.id.primaryAddress);
        toggleBtn = findViewById(R.id.toggleBtn);
        openChatBtn = findViewById(R.id.openChatBtn);
        portSettingsBtn = findViewById(R.id.portSettingsBtn);
        addressesContainer = findViewById(R.id.addressesContainer);
        qrImage = findViewById(R.id.qrImage);
        vpnHintText = findViewById(R.id.vpnHintText);

        toggleBtn.setOnClickListener(v -> {
            if (server.isRunning()) {
                server.stop();
                Toast.makeText(this, "Server stopped", Toast.LENGTH_SHORT).show();
            } else {
                int wanted = Prefs.getPort(this);
                int p = server.start(wanted);
                if (p < 0) {
                    Toast.makeText(this, "Could not bind port " + wanted + " — open Settings and try another (e.g. 4444)", Toast.LENGTH_LONG).show();
                } else {
                    Toast.makeText(this, "TinyHero running on port " + p, Toast.LENGTH_SHORT).show();
                }
            }
            refreshUi();
        });
        openChatBtn.setOnClickListener(v -> openChat());
        portSettingsBtn.setOnClickListener(v -> startActivity(new Intent(this, SettingsActivity.class)));
        micTestBtn = findViewById(R.id.micTestBtn);
        micTestBtn.setOnClickListener(v -> toggleMicTest());
        findViewById(R.id.cameraBtn).setOnClickListener(v -> launchCapture(false));
        findViewById(R.id.videoBtn).setOnClickListener(v -> launchCapture(true));
        findViewById(R.id.phoneFilesBtn).setOnClickListener(v -> openPhoneFiles());
        primaryAddress.setOnClickListener(v -> showUrlDialog(NetworkUtil.primary(this, currentPort())));
        primaryAddress.setOnLongClickListener(v -> { copyUrl(primaryUrl()); return true; });
        qrImage.setOnClickListener(v -> showUrlDialog(NetworkUtil.primary(this, currentPort())));

        if (Prefs.getAutoStart(this) && !server.isRunning()) {
            server.start(Prefs.getPort(this));
        }
        refreshUi();
    }

    @Override
    public boolean onCreateOptionsMenu(Menu menu) {
        getMenuInflater().inflate(R.menu.main_menu, menu);
        return true;
    }

    @Override
    public boolean onOptionsItemSelected(MenuItem item) {
        int id = item.getItemId();
        if (id == R.id.action_settings) {
            startActivity(new Intent(this, SettingsActivity.class));
            return true;
        }
        if (id == R.id.action_share) {
            shareUrl(primaryUrl());
            return true;
        }
        if (id == R.id.action_about) {
            showAbout();
            return true;
        }
        return super.onOptionsItemSelected(item);
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshUi();
    }

    private int currentPort() {
        return server.isRunning() ? server.getPort() : Prefs.getPort(this);
    }

    private String primaryUrl() {
        return NetworkUtil.primary(this, currentPort()).url(currentPort());
    }

    private void openChat() {
        if (!server.isRunning()) return;
        if (Prefs.getOpenInBrowser(this)) {
            openInBrowser("http://127.0.0.1:" + server.getPort() + "/");
        } else {
            startActivity(new Intent(this, ChatActivity.class));
        }
    }

    void openInBrowser(String url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "No browser found on this device", Toast.LENGTH_LONG).show();
        }
    }

    void shareUrl(String url) {
        Intent send = new Intent(Intent.ACTION_SEND);
        send.setType("text/plain");
        send.putExtra(Intent.EXTRA_SUBJECT, "TinyHero address");
        send.putExtra(Intent.EXTRA_TEXT, url);
        startActivity(Intent.createChooser(send, "Share TinyHero address"));
    }

    void copyUrl(String url) {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("TinyHero URL", url));
        Toast.makeText(this, "Copied " + url, Toast.LENGTH_SHORT).show();
    }

    private void openPhoneFiles() {
        if (!server.isRunning()) {
            Toast.makeText(this, "Start the server first — then Phone files opens the file browser.", Toast.LENGTH_LONG).show();
            return;
        }
        if (Prefs.getOpenInBrowser(this)) {
            openInBrowser("http://127.0.0.1:" + server.getPort() + "/#view=files");
        } else {
            Intent i = new Intent(this, ChatActivity.class);
            i.putExtra("open_files", true);
            startActivity(i);
        }
    }

    private void toggleMicTest() {
        if (recordingMic) {
            stopMicTest(true);
            return;
        }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            startMicTest();
            return;
        }
        new AlertDialog.Builder(this)
                .setTitle("Allow microphone?")
                .setMessage("TinyHero uses the microphone only when you tap Mic test, record a voice note, or start a call. Nothing is recorded in the background.")
                .setPositiveButton("Allow microphone", (d, w) -> {
                    pendingMicTest = true;
                    requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, PERM_MIC);
                })
                .setNegativeButton("Not now", null)
                .show();
    }

    private void startMicTest() {
        try {
            micTestFile = new java.io.File(getCacheDir(), "mic-test.m4a");
            if (micTestFile.exists()) micTestFile.delete();
            recorder = new MediaRecorder();
            recorder.setAudioSource(MediaRecorder.AudioSource.MIC);
            recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
            recorder.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
            recorder.setOutputFile(micTestFile.getAbsolutePath());
            recorder.prepare();
            recorder.start();
            recordingMic = true;
            micTestBtn.setText("Recording… tap to stop");
            Toast.makeText(this, "Recording — speak, then tap Mic test again to stop & play", Toast.LENGTH_LONG).show();
            mainHandler.postDelayed(micStopRunnable, 10000);
        } catch (Exception e) {
            recordingMic = false;
            if (micTestBtn != null) micTestBtn.setText("Mic test");
            Toast.makeText(this, "Mic test failed (" + e.getClass().getSimpleName() + "). Check Settings → Apps → TinyHero → Permissions → Microphone.", Toast.LENGTH_LONG).show();
            try { if (recorder != null) recorder.release(); } catch (Exception ignored) {}
            recorder = null;
        }
    }

    private void stopMicTest(boolean play) {
        mainHandler.removeCallbacks(micStopRunnable);
        try { if (recorder != null) recorder.stop(); } catch (Exception ignored) {}
        try { if (recorder != null) recorder.release(); } catch (Exception ignored) {}
        recorder = null;
        recordingMic = false;
        if (micTestBtn != null) micTestBtn.setText("Mic test");
        if (!play || micTestFile == null || !micTestFile.exists() || micTestFile.length() == 0) return;
        try {
            MediaPlayer mp = MediaPlayer.create(this, Uri.fromFile(micTestFile));
            if (mp != null) {
                mp.setOnCompletionListener(m -> m.release());
                mp.start();
                Toast.makeText(this, "Mic works ✓ played your " + micTestFile.length() + "-byte recording", Toast.LENGTH_LONG).show();
            }
        } catch (Exception e) {
            Toast.makeText(this, "Recorded, but playback failed: " + e.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    private void launchCapture(boolean video) {
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            pendingCaptureVideo = video;
            new AlertDialog.Builder(this)
                    .setTitle("Allow camera?")
                    .setMessage("TinyHero opens your camera app only when you tap Camera/Video here (or join a video call). Nothing runs in the background.")
                    .setPositiveButton("Allow camera", (d, w) ->
                            requestPermissions(new String[]{Manifest.permission.CAMERA}, PERM_CAMERA))
                    .setNegativeButton("Not now", null)
                    .show();
            return;
        }
        doLaunchCapture(video);
    }

    private void doLaunchCapture(boolean video) {
        Intent capture = new Intent(video ? MediaStore.ACTION_VIDEO_CAPTURE : MediaStore.ACTION_IMAGE_CAPTURE);
        try {
            startActivityForResult(capture, video ? REQ_CAPTURE_VID : REQ_CAPTURE_IMG);
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "No camera app found on this device", Toast.LENGTH_LONG).show();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
        if (requestCode == PERM_MIC) {
            boolean pending = pendingMicTest;
            pendingMicTest = false;
            if (granted) {
                Toast.makeText(this, "Microphone allowed ✓", Toast.LENGTH_SHORT).show();
                if (pending) startMicTest();
            } else {
                Toast.makeText(this, "Microphone denied — allow it in Android Settings → Apps → TinyHero → Permissions to use voice notes/calls. Text and files still work.", Toast.LENGTH_LONG).show();
            }
        } else if (requestCode == PERM_CAMERA) {
            if (granted) doLaunchCapture(pendingCaptureVideo);
            else Toast.makeText(this, "Camera denied — allow it in Android Settings → Apps → TinyHero → Permissions, or just use your normal camera app and Share → TinyHero.", Toast.LENGTH_LONG).show();
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (resultCode != RESULT_OK) return;
        if (requestCode == REQ_CAPTURE_IMG && data != null && data.getExtras() != null) {
            Object bmp = data.getExtras().get("data");
            if (bmp instanceof android.graphics.Bitmap) {
                ImageView preview = new ImageView(this);
                preview.setImageBitmap((android.graphics.Bitmap) bmp);
                preview.setAdjustViewBounds(true);
                new AlertDialog.Builder(this)
                        .setTitle("Photo captured ✓")
                        .setView(preview)
                        .setMessage("This thumbnail is from your camera app. To send the full photo into TinyHero, use Share → TinyHero from your gallery.")
                        .setPositiveButton("OK", null)
                        .show();
            }
        } else if (requestCode == REQ_CAPTURE_VID && data != null && data.getData() != null) {
            final Uri videoUri = data.getData();
            new AlertDialog.Builder(this)
                    .setTitle("Video recorded ✓")
                    .setMessage("Open the clip, or share it to TinyHero from your gallery/Videos app to send it into a chat.")
                    .setPositiveButton("Open video", (d, w) -> {
                        try { startActivity(new Intent(Intent.ACTION_VIEW, videoUri)); }
                        catch (Exception e) { Toast.makeText(this, "No app can play this video", Toast.LENGTH_SHORT).show(); }
                    })
                    .setNegativeButton("Close", null)
                    .show();
        }
    }

    private void showAbout() {
        new AlertDialog.Builder(this)
                .setTitle("About TinyHero")
                .setMessage("TinyHero " + TinyServer.VERSION + " for Android\n\n"
                        + "This phone is the server: chat and share any file with nearby "
                        + "devices over Wi-Fi, hotspot, or USB — fully offline, no account.\n\n"
                        + "Desktop version: run server.py on a PC (same chat, same files).")
                .setPositiveButton("OK", null)
                .show();
    }

    private void refreshUi() {
        boolean running = server.isRunning();
        int port = currentPort();
        NetworkUtil.Addr primary = NetworkUtil.primary(this, port);

        statusPill.setText(running ? ("● Running · " + port) : "● Stopped");
        statusPill.setBackgroundResource(running ? R.drawable.pill_running : R.drawable.pill_stopped);
        toggleBtn.setText(running ? "Stop server" : "Start server");
        openChatBtn.setEnabled(running);
        openChatBtn.setText(Prefs.getOpenInBrowser(this) ? "Open in browser" : "Open chat");
        primaryAddress.setText(running ? primary.url(port) : ("Port " + port + " — tap Start server"));
        portSettingsBtn.setText("Port " + port + " · Settings");

        // Address rows (tappable -> QR sheet)
        addressesContainer.removeAllViews();
        List<NetworkUtil.Addr> addrs = NetworkUtil.list(this);
        boolean hasVpn = false;
        if (addrs.isEmpty()) {
            addressesContainer.addView(addressRow(new NetworkUtil.Addr(
                    "127.0.0.1", "lo", "This device",
                    "localhost — always works, no network needed", false, 0), port));
        }
        for (NetworkUtil.Addr a : addrs) {
            if (a.isVpn) hasVpn = true;
            addressesContainer.addView(addressRow(a, port));
        }
        if (hasVpn) {
            vpnHintText.setText("A VPN is active on this phone. Devices on your Wi-Fi usually "
                    + "CANNOT reach a VPN address — use the Wi-Fi address above. TinyHero can "
                    + "bypass the VPN for server replies: Settings → “Force LAN connection "
                    + "(bypass VPN)”, then restart the server. You can also disconnect the VPN "
                    + "or split-tunnel this app in your VPN app.");
        } else {
            vpnHintText.setText("Use the same Wi-Fi on both devices, or this phone's hotspot. "
                    + "A VPN address is only reachable from inside that VPN — prefer the Wi-Fi "
                    + "address. On Windows, allow TinyHero/Python through the firewall (Private networks).");
        }

        try {
            qrImage.setImageBitmap(QrRender.render(primary.url(port), 720));
        } catch (Exception e) {
            qrImage.setImageBitmap(null);
        }
    }

    private View addressRow(NetworkUtil.Addr a, int port) {
        View row = LayoutInflater.from(this).inflate(R.layout.row_address, addressesContainer, false);
        ImageView icon = row.findViewById(R.id.addrIcon);
        icon.setImageResource(a.isVpn ? R.drawable.ic_shield : R.drawable.ic_wifi);
        TextView url = row.findViewById(R.id.addrUrl);
        TextView detail = row.findViewById(R.id.addrDetail);
        url.setText(a.url(port));
        detail.setText(a.label + " · " + a.detail);
        if (a.isVpn) detail.setTextColor(getColor(R.color.th_error));
        row.setOnClickListener(v -> showUrlDialog(a));
        row.setOnLongClickListener(v -> { copyUrl(a.url(port)); return true; });
        return row;
    }

    /** Bottom sheet: QR for ONE address + Open / Share / Copy + reachability test. */
    void showUrlDialog(NetworkUtil.Addr addr) {
        int port = currentPort();
        String url = addr.url(port);
        View sheet = LayoutInflater.from(this).inflate(R.layout.dialog_url, null);
        TextView kindLabel = sheet.findViewById(R.id.urlKindLabel);
        TextView title = sheet.findViewById(R.id.urlTitle);
        TextView detail = sheet.findViewById(R.id.urlDetail);
        ImageView qr = sheet.findViewById(R.id.urlQr);
        TextView testResult = sheet.findViewById(R.id.urlTestResult);
        MaterialButton openBtn = sheet.findViewById(R.id.openBtn);
        MaterialButton shareBtn = sheet.findViewById(R.id.shareBtn);
        MaterialButton copyBtn = sheet.findViewById(R.id.copyBtn);

        kindLabel.setText(addr.label.toUpperCase());
        title.setText(url);
        detail.setText(addr.detail + (addr.iface == null || addr.iface.isEmpty() ? "" : "  ·  interface " + addr.iface));
        try {
            qr.setImageBitmap(QrRender.render(url, 760));
        } catch (Exception e) {
            qr.setImageBitmap(null);
            testResult.setText("QR too large to render");
        }
        openBtn.setOnClickListener(v -> openInBrowser(url));
        shareBtn.setOnClickListener(v -> shareUrl(url));
        copyBtn.setOnClickListener(v -> copyUrl(url));

        // Centered modal (not a peek-by-default bottom sheet) so the QR and
        // every action button are always visible without dragging.
        AlertDialog dialog = new AlertDialog.Builder(this)
                .setView(sheet)
                .create();
        dialog.show();

        if (server.isRunning()) {
            testResult.setText("Testing this address from this phone…");
            bg.execute(() -> {
                String tmpResult;
                int tmpColor;
                try (Socket s = new Socket()) {
                    s.connect(new InetSocketAddress(addr.ip, port), 2500);
                    tmpResult = "✓ This phone can reach " + url + " (server is listening)";
                    tmpColor = R.color.th_ok;
                } catch (Exception e) {
                    tmpResult = "✗ This phone can't reach this address (" + e.getClass().getSimpleName()
                            + "). Try the Wi-Fi address, or enable VPN bypass in Settings.";
                    tmpColor = R.color.th_error;
                }
                final String result = tmpResult;
                final int c = getColor(tmpColor);
                runOnUiThread(() -> {
                    testResult.setText(result);
                    testResult.setTextColor(c);
                });
            });
        } else {
            testResult.setText("Server is stopped — start it to test this address.");
        }
    }
}
