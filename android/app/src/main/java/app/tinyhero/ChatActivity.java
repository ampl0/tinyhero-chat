package app.tinyhero;

import android.Manifest;
import android.app.DownloadManager;
import android.content.ActivityNotFoundException;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.media.MediaRecorder;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.Toolbar;

import com.google.android.material.button.MaterialButton;
import com.google.android.material.card.MaterialCardView;
import com.google.android.material.progressindicator.LinearProgressIndicator;

import java.util.ArrayList;
import java.util.List;

/**
 * Chat screen (WebView over the embedded server on 127.0.0.1).
 * Never a dead white screen: loading progress, a watchdog, and an error card
 * with Retry / Open-in-browser / Copy-address if the page can't load
 * (missing WebView provider, renderer death, server stopped, …).
 * Supports file uploads, mic/camera permission prompts, and downloads.
 */
public class ChatActivity extends AppCompatActivity {
    private static final int REQ_FILE_CHOOSER = 1001;
    private static final int REQ_PERMISSIONS = 77;
    private static final int REQ_NATIVE_MIC = 79;
    private MediaRecorder recorder;
    private java.io.File recordFile;
    private android.app.Dialog recordDialog;
    private TextView recordTimer;
    private long recordStartMs = 0;
    private final Runnable recordTicker = new Runnable() {
        @Override public void run() {
            if (recorder == null || recordTimer == null) return;
            long elapsed = System.currentTimeMillis() - recordStartMs;
            long sec = elapsed / 1000;
            recordTimer.setText((sec / 60) + ":" + String.format(java.util.Locale.US, "%02d", sec % 60));
            if (elapsed >= 120000) {
                stopNativeRecording(true);
                return;
            }
            handler.postDelayed(this, 500);
        }
    };
    private static final long LOAD_WATCHDOG_MS = 12000;

    private WebView webView;
    private LinearProgressIndicator loadProgress;
    private MaterialCardView errorCard;
    private TextView errorTitle;
    private TextView errorText;
    private ValueCallback<Uri[]> filePathCallback;
    private PermissionRequest pendingPermissionRequest;
    private String targetUrl;
    private boolean pageFinished = false;
    private boolean openFilesExtra = false;
    private boolean filesViewApplied = false;
    private static final int REQ_PRE_PERMISSIONS = 78;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private final Runnable watchdog = () -> {
        if (!pageFinished && errorCard != null && errorCard.getVisibility() != View.VISIBLE) {
            showError("Still loading…",
                    "The chat screen didn't finish loading from the built-in server.\n\n"
                            + "Address: " + targetUrl + "\n\n"
                            + "Try Retry, or open it in your browser instead.");
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        try {
            setContentView(R.layout.activity_chat);
        } catch (Exception e) {
            // No WebView provider (bare devices / lite emulators): degrade, never crash.
            TextView tv = new TextView(this);
            tv.setText("WebView is not available on this device.\n\n"
                    + "Open TinyHero in your browser instead: start the server on the "
                    + "main screen and use its address there.");
            tv.setPadding(56, 56, 56, 56);
            tv.setTextSize(17);
            setContentView(tv);
            return;
        }

        TinyServer server = ((TinyHeroApp) getApplication()).getServer();
        Toolbar toolbar = findViewById(R.id.toolbar);
        setSupportActionBar(toolbar);
        toolbar.setNavigationOnClickListener(v -> {
            if (webView != null && webView.canGoBack()) webView.goBack();
            else finish();
        });
        toolbar.inflateMenu(R.menu.chat_menu);
        toolbar.setOnMenuItemClickListener(item -> {
            int id = item.getItemId();
            if (id == R.id.action_record_voice) {
                startNativeRecordingFlow();
                return true;
            }
            if (id == R.id.action_refresh) {
                retryLoad();
                return true;
            }
            if (id == R.id.action_open_browser) {
                openInBrowser();
                return true;
            }
            if (id == R.id.action_copy_url) {
                copyText(targetUrl);
                return true;
            }
            if (id == R.id.action_share_url) {
                shareUrl();
                return true;
            }
            return false;
        });

        loadProgress = findViewById(R.id.loadProgress);
        errorCard = findViewById(R.id.errorCard);
        errorTitle = findViewById(R.id.errorTitle);
        errorText = findViewById(R.id.errorText);
        findViewById(R.id.retryBtn).setOnClickListener(v -> retryLoad());
        findViewById(R.id.openBrowserBtn).setOnClickListener(v -> openInBrowser());
        findViewById(R.id.copyUrlBtn).setOnClickListener(v -> copyText(targetUrl));

        if (!server.isRunning()) {
            targetUrl = "http://127.0.0.1:" + Prefs.getPort(this) + "/";
            showError("Server isn't running",
                    "Start it from the main screen, then tap Retry.\n\nAddress: " + targetUrl);
            return;
        }
        targetUrl = "http://127.0.0.1:" + server.getPort() + "/";
        openFilesExtra = getIntent().getBooleanExtra("open_files", false);

        webView = findViewById(R.id.webview);
        webView.getSettings().setJavaScriptEnabled(true);
        webView.getSettings().setDomStorageEnabled(true);
        webView.getSettings().setMediaPlaybackRequiresUserGesture(false);
        webView.getSettings().setAllowFileAccess(false);
        webView.getSettings().setLoadsImagesAutomatically(true);
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                pageFinished = false;
                if (loadProgress != null) loadProgress.setVisibility(View.VISIBLE);
                if (errorCard != null) errorCard.setVisibility(View.GONE);
                handler.removeCallbacks(watchdog);
                handler.postDelayed(watchdog, LOAD_WATCHDOG_MS);
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                pageFinished = true;
                handler.removeCallbacks(watchdog);
                if (loadProgress != null) loadProgress.setVisibility(View.GONE);
                if (errorCard != null) errorCard.setVisibility(View.GONE);
                if (openFilesExtra && !filesViewApplied) {
                    filesViewApplied = true;
                    view.evaluateJavascript("if(window.setView)window.setView('files');", null);
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    String desc = error != null && error.getDescription() != null
                            ? error.getDescription().toString() : "Unknown error";
                    showError("Couldn’t load the chat",
                            desc + "\n\nAddress: " + targetUrl
                                    + "\n\nIs the server still running? Try Retry, or open it in your browser.");
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse errorResponse) {
                if (request != null && request.isForMainFrame() && errorResponse != null
                        && errorResponse.getStatusCode() >= 400) {
                    showError("Server returned HTTP " + errorResponse.getStatusCode(),
                            "Address: " + targetUrl + "\n\nTry Retry, or open it in your browser instead.");
                }
            }
        });
        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (filePathCallback != null) filePathCallback.onReceiveValue(null);
                filePathCallback = callback;
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                String[] accept = params == null ? null : params.getAcceptTypes();
                if (accept != null && accept.length > 0 && accept[0] != null && !accept[0].isEmpty()) {
                    intent.setType(accept[0]);
                    if (accept.length > 1) intent.putExtra(Intent.EXTRA_MIME_TYPES, accept);
                } else {
                    intent.setType("*/*");
                }
                if (params != null) intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,
                        params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                try {
                    startActivityForResult(Intent.createChooser(intent, "Choose file"), REQ_FILE_CHOOSER);
                } catch (ActivityNotFoundException e) {
                    filePathCallback = null;
                    callback.onReceiveValue(null);
                }
                return true;
            }

            @Override
            public void onPermissionRequest(PermissionRequest request) {
                handlePermissionRequest(request);
            }
        });
        webView.setDownloadListener((url, userAgent, contentDisposition, mimeType, contentLength) -> {
            try {
                DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                String cookies = CookieManager.getInstance().getCookie(url);
                if (cookies != null) req.addRequestHeader("Cookie", cookies);
                req.setMimeType(mimeType);
                String fileName = URLUtil.guessFileName(url, contentDisposition, mimeType);
                req.setTitle(fileName);
                req.setDescription("TinyHero download");
                req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, fileName);
                req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                req.setAllowedOverMetered(true);
                DownloadManager dm = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
                if (dm != null) dm.enqueue(req);
                Toast.makeText(this, "Downloading to Downloads…", Toast.LENGTH_SHORT).show();
            } catch (Exception e) {
                Toast.makeText(this, "Download failed: " + e.getMessage(), Toast.LENGTH_LONG).show();
            }
        });

        webView.loadUrl(targetUrl);
        maybePreRequestMicrophone();
    }

    /** Pre-grant mic permission so getUserMedia inside the page never races a
     *  permission prompt (the old "wait, then error" failure). */
    private void maybePreRequestMicrophone() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) return;
        new androidx.appcompat.app.AlertDialog.Builder(this)
                .setTitle("Allow microphone?")
                .setMessage("Voice notes and calls in TinyHero need the microphone. "
                        + "Android will ask right after this — tap Allow there. "
                        + "Nothing is recorded unless you tap record/call in the chat.")
                .setPositiveButton("Allow microphone", (d, w) ->
                        requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_PRE_PERMISSIONS))
                .setNegativeButton("Not now", null)
                .show();
    }

    private void showError(String title, String message) {
        if (errorCard == null) return;
        if (loadProgress != null) loadProgress.setVisibility(View.GONE);
        errorTitle.setText(title);
        errorText.setText(message);
        errorCard.setVisibility(View.VISIBLE);
    }

    private void hideError() {
        if (errorCard != null) errorCard.setVisibility(View.GONE);
    }

    private void retryLoad() {
        if (webView == null) {
            recreate();
            return;
        }
        hideError();
        pageFinished = false;
        if (loadProgress != null) loadProgress.setVisibility(View.VISIBLE);
        handler.removeCallbacks(watchdog);
        handler.postDelayed(watchdog, LOAD_WATCHDOG_MS);
        String current = webView.getUrl();
        if (current == null || current.equals("about:blank")) webView.loadUrl(targetUrl);
        else webView.reload();
    }

    private void openInBrowser() {
        String url = targetUrl != null ? targetUrl : "http://127.0.0.1:" + Prefs.getPort(this) + "/";
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "No browser found on this device", Toast.LENGTH_LONG).show();
        }
    }

    private void copyText(String text) {
        if (text == null) return;
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("TinyHero URL", text));
        Toast.makeText(this, "Copied " + text, Toast.LENGTH_SHORT).show();
    }

    private void shareUrl() {
        if (targetUrl == null) return;
        Intent send = new Intent(Intent.ACTION_SEND);
        send.setType("text/plain");
        send.putExtra(Intent.EXTRA_SUBJECT, "TinyHero address");
        send.putExtra(Intent.EXTRA_TEXT, targetUrl);
        startActivity(Intent.createChooser(send, "Share TinyHero address"));
    }

    // ---------- native voice recording (no WebView/getUserMedia involved) ----------
    private void startNativeRecordingFlow() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) {
            showRecordDialog();
            return;
        }
        new androidx.appcompat.app.AlertDialog.Builder(this)
                .setTitle("Allow microphone?")
                .setMessage("Native voice recording needs the microphone permission. "
                        + "Android will ask right after this — tap Allow there. "
                        + "Recording only happens while this dialog is open.")
                .setPositiveButton("Allow microphone", (d, w) ->
                        requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_NATIVE_MIC))
                .setNegativeButton("Not now", null)
                .show();
    }

    private void showRecordDialog() {
        if (recorder != null) return;
        View view = getLayoutInflater().inflate(R.layout.dialog_record, null);
        recordTimer = view.findViewById(R.id.recordTimer);
        androidx.appcompat.app.AlertDialog.Builder builder =
                new androidx.appcompat.app.AlertDialog.Builder(this);
        builder.setView(view);
        builder.setCancelable(false);
        recordDialog = builder.create();
        view.findViewById(R.id.recordCancelBtn).setOnClickListener(v -> stopNativeRecording(false));
        view.findViewById(R.id.recordSendBtn).setOnClickListener(v -> stopNativeRecording(true));
        recordDialog.show();
        startRecorderInternal();
    }

    private void startRecorderInternal() {
        try {
            recordFile = new java.io.File(getCacheDir(), "voice-" + System.currentTimeMillis() + ".m4a");
            recorder = new MediaRecorder();
            recorder.setAudioSource(MediaRecorder.AudioSource.MIC);
            recorder.setOutputFormat(MediaRecorder.OutputFormat.MPEG_4);
            recorder.setAudioEncoder(MediaRecorder.AudioEncoder.AAC);
            recorder.setOutputFile(recordFile.getAbsolutePath());
            recorder.prepare();
            recorder.start();
            recordStartMs = System.currentTimeMillis();
            handler.postDelayed(recordTicker, 500);
        } catch (Exception e) {
            Toast.makeText(this, "Recording failed (" + e.getClass().getSimpleName()
                    + ") — check microphone permission in Android Settings → Apps → TinyHero → Permissions.", Toast.LENGTH_LONG).show();
            cleanupRecorder();
            if (recordDialog != null && recordDialog.isShowing()) recordDialog.dismiss();
            recordDialog = null;
        }
    }

    private void cleanupRecorder() {
        handler.removeCallbacks(recordTicker);
        try { if (recorder != null) recorder.release(); } catch (Exception ignored) {}
        recorder = null;
    }

    private void stopNativeRecording(boolean send) {
        cleanupRecorder();
        if (recordDialog != null && recordDialog.isShowing()) recordDialog.dismiss();
        recordDialog = null;
        java.io.File file = recordFile;
        recordFile = null;
        recordTimer = null;
        if (!send || file == null || !file.exists() || file.length() == 0) {
            if (file != null && file.exists()) file.delete();
            return;
        }
        uploadNativeVoice(file);
    }

    private void uploadNativeVoice(java.io.File file) {
        if (webView == null) return;
        // Ask the page which room/name this device is chatting as, then upload
        // through TinyServer's normal chat-upload endpoint (SSE delivers it live).
        webView.evaluateJavascript(
                "(()=>{try{return [localStorage.getItem('th_room')||'general',"
                        + "localStorage.getItem('th_me_name')||'Guest',"
                        + "localStorage.getItem('th_me_id')||''].join('|')}catch(e){return 'general|Guest|'}})()",
                value -> {
                    String room = "general", name = "Guest", id = "";
                    try {
                        Object parsed = new org.json.JSONTokener(value).nextValue();
                        if (parsed instanceof String) {
                            String[] parts = ((String) parsed).split("\\|", -1);
                            if (parts.length > 0 && !parts[0].isEmpty()) room = parts[0];
                            if (parts.length > 1 && !parts[1].isEmpty()) name = parts[1];
                            if (parts.length > 2) id = parts[2];
                        }
                    } catch (Exception ignored) {}
                    final String fRoom = room, fName = name, fId = id;
                    new Thread(() -> {
                        int code = -1;
                        try {
                            TinyServer server = ((TinyHeroApp) getApplication()).getServer();
                            String qs = "?chat=1&room=" + java.net.URLEncoder.encode(fRoom, "UTF-8")
                                    + "&userId=" + java.net.URLEncoder.encode(fId, "UTF-8")
                                    + "&userName=" + java.net.URLEncoder.encode(fName, "UTF-8")
                                    + "&name=" + java.net.URLEncoder.encode(file.getName(), "UTF-8")
                                    + "&mime=audio%2Fmp4";
                            java.net.HttpURLConnection conn = (java.net.HttpURLConnection)
                                    new java.net.URL("http://127.0.0.1:" + server.getPort() + "/api/upload" + qs).openConnection();
                            conn.setRequestMethod("POST");
                            conn.setDoOutput(true);
                            conn.setChunkedStreamingMode(8192);
                            conn.setRequestProperty("Content-Type", "audio/mp4");
                            try (java.io.InputStream in = new java.io.FileInputStream(file);
                                 java.io.OutputStream out = conn.getOutputStream()) {
                                byte[] buf = new byte[65536];
                                int n;
                                while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                            }
                            code = conn.getResponseCode();
                            conn.disconnect();
                        } catch (Exception ignored) {}
                        final int fCode = code;
                        runOnUiThread(() -> Toast.makeText(this,
                                fCode >= 200 && fCode < 300 ? "Voice note sent ✓"
                                        : "Voice upload failed (HTTP " + fCode + ") — is the server still running?",
                                Toast.LENGTH_LONG).show());
                    }, "tinyhero-voice-upload").start();
                });
    }

    private void handlePermissionRequest(PermissionRequest request) {
        List<String> granted = new ArrayList<>();
        List<String> needed = new ArrayList<>();
        for (String resource : request.getResources()) {
            String permission = null;
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource)) {
                permission = Manifest.permission.RECORD_AUDIO;
            } else if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(resource)) {
                permission = Manifest.permission.CAMERA;
            }
            if (permission == null) {
                granted.add(resource);
            } else if (checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED) {
                granted.add(resource);
            } else if (!needed.contains(permission)) {
                needed.add(permission);
            }
        }
        if (needed.isEmpty()) {
            request.grant(granted.toArray(new String[0]));
            return;
        }
        pendingPermissionRequest = request;
        requestPermissions(needed.toArray(new String[0]), REQ_PERMISSIONS);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_NATIVE_MIC) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            if (granted) showRecordDialog();
            else Toast.makeText(this, "Microphone denied — allow it in Android Settings → Apps → TinyHero → Permissions. The chat mic button in the web UI needs it too.", Toast.LENGTH_LONG).show();
            return;
        }
        if (requestCode == REQ_PRE_PERMISSIONS) {
            boolean granted = grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED;
            Toast.makeText(this, granted
                    ? "Microphone allowed ✓ — voice notes & calls are ready"
                    : "Microphone not allowed — text/files still work. Allow anytime in Android Settings → Apps → TinyHero → Permissions.",
                    Toast.LENGTH_LONG).show();
            return;
        }
        if (requestCode != REQ_PERMISSIONS || pendingPermissionRequest == null) return;
        PermissionRequest request = pendingPermissionRequest;
        pendingPermissionRequest = null;
        List<String> granted = new ArrayList<>();
        for (String resource : request.getResources()) {
            String permission = null;
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource)) permission = Manifest.permission.RECORD_AUDIO;
            else if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(resource)) permission = Manifest.permission.CAMERA;
            if (permission == null || checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED) {
                granted.add(resource);
            }
        }
        if (granted.isEmpty()) request.deny();
        else request.grant(granted.toArray(new String[0]));
    }

    @Override
    @SuppressWarnings("deprecation")
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_FILE_CHOOSER) return;
        Uri[] results = null;
        if (resultCode == RESULT_OK && data != null) {
            ClipData clip = data.getClipData();
            if (clip != null) {
                results = new Uri[clip.getItemCount()];
                for (int i = 0; i < clip.getItemCount(); i++) results[i] = clip.getItemAt(i).getUri();
            } else if (data.getData() != null) {
                results = new Uri[]{data.getData()};
            }
        }
        if (filePathCallback != null) {
            filePathCallback.onReceiveValue(results);
            filePathCallback = null;
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) webView.goBack();
        else super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        cleanupRecorder();
        if (recordDialog != null && recordDialog.isShowing()) recordDialog.dismiss();
        handler.removeCallbacks(watchdog);
        if (webView != null) {
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
