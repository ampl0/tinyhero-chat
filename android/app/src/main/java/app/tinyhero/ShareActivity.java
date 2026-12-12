package app.tinyhero;

import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.widget.ImageView;
import android.widget.TextView;
import android.widget.Toast;

import androidx.appcompat.app.AppCompatActivity;
import androidx.appcompat.widget.Toolbar;

import com.google.android.material.button.MaterialButton;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;

/**
 * "Share to TinyHero" target (Android share sheet): copies shared files into
 * the shared folder, starts the server if needed, and shows a scannable
 * LAN download link (QR + Open/Share/Copy) for the copied file.
 */
public class ShareActivity extends AppCompatActivity {
    private TextView statusText;
    private TextView fileNameText;
    private TextView urlText;
    private ImageView qrImage;
    private MaterialButton openChatBtn;
    private MaterialButton copyLinkBtn;
    private MaterialButton shareLinkBtn;
    private String firstUrl = null;
    private final List<String> allUrls = new ArrayList<>();

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_share);
        Toolbar toolbar = findViewById(R.id.toolbar);
        setSupportActionBar(toolbar);
        toolbar.setNavigationOnClickListener(v -> finish());

        statusText = findViewById(R.id.statusText);
        fileNameText = findViewById(R.id.fileNameText);
        urlText = findViewById(R.id.urlText);
        qrImage = findViewById(R.id.qrImage);
        openChatBtn = findViewById(R.id.openChatBtn);
        copyLinkBtn = findViewById(R.id.copyLinkBtn);
        shareLinkBtn = findViewById(R.id.shareLinkBtn);
        openChatBtn.setEnabled(false);
        copyLinkBtn.setEnabled(false);
        shareLinkBtn.setEnabled(false);
        openChatBtn.setOnClickListener(v -> {
            TinyServer server = ((TinyHeroApp) getApplication()).getServer();
            if (Prefs.getOpenInBrowser(this)) {
                try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("http://127.0.0.1:" + server.getPort() + "/"))); }
                catch (Exception e) { Toast.makeText(this, "No browser found", Toast.LENGTH_SHORT).show(); }
            } else {
                startActivity(new Intent(this, ChatActivity.class));
            }
        });
        copyLinkBtn.setOnClickListener(v -> {
            if (firstUrl == null) return;
            ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
            if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("TinyHero download link", firstUrl));
            Toast.makeText(this, "Download link copied ✓", Toast.LENGTH_SHORT).show();
        });
        shareLinkBtn.setOnClickListener(v -> {
            if (allUrls.isEmpty()) return;
            Intent send = new Intent(Intent.ACTION_SEND);
            send.setType("text/plain");
            send.putExtra(Intent.EXTRA_SUBJECT, "TinyHero download");
            send.putExtra(Intent.EXTRA_TEXT, String.join("\n", allUrls));
            startActivity(Intent.createChooser(send, "Share download link"));
        });

        List<Uri> uris = collectUris(getIntent());
        if (uris.isEmpty()) {
            statusText.setText("No file was shared");
            fileNameText.setText("Share a file to TinyHero from any app (Photos, Files, WhatsApp…) and its download link will appear here.");
            return;
        }
        new Thread(() -> {
            try {
                TinyServer server = ((TinyHeroApp) getApplication()).getServer();
                if (!server.isRunning()) server.start(Prefs.getPort(this));
                File root = AndroidFileRoots.resolve(this);
                root.mkdirs();
                List<String> names = new ArrayList<>();
                for (Uri uri : uris) {
                    String name = displayName(uri);
                    File dest = server.getStore().uniqueTarget(new File(root, Store.sanitizeName(name)));
                    try (InputStream in = getContentResolver().openInputStream(uri);
                         OutputStream out = new FileOutputStream(dest)) {
                        if (in == null) throw new IllegalStateException("Could not open shared file");
                        byte[] buf = new byte[65536];
                        int n;
                        while ((n = in.read(buf)) > 0) out.write(buf, 0, n);
                    }
                    String rel = relativePath(root, dest);
                    names.add(dest.getName());
                    String encoded = Uri.encode(rel, "/");
                    String url = NetworkUtil.primary(this, server.getPort()).url(server.getPort())
                            + "files/" + encoded;
                    synchronized (allUrls) {
                        if (firstUrl == null) firstUrl = url;
                        allUrls.add(url);
                    }
                }
                server.getStore().broadcastFiles();
                final String namesText = String.join(", ", names);
                final String shownUrl = firstUrl;
                runOnUiThread(() -> {
                    statusText.setText("Saved to TinyHero ✓");
                    fileNameText.setText(namesText
                            + (names.size() > 1 ? "  (+" + (names.size() - 1) + " more in Files)" : ""));
                    urlText.setText(shownUrl);
                    try {
                        qrImage.setImageBitmap(QrRender.render(shownUrl, 720));
                    } catch (Exception ignored) {}
                    openChatBtn.setEnabled(true);
                    copyLinkBtn.setEnabled(true);
                    shareLinkBtn.setEnabled(true);
                });
            } catch (Exception e) {
                runOnUiThread(() -> {
                    statusText.setText("Sharing failed");
                    fileNameText.setText(e.getClass().getSimpleName() + ": " + e.getMessage()
                            + "\nIf you chose Whole phone storage, grant all-files access in TinyHero Settings first.");
                });
            }
        }, "tinyhero-share").start();
    }

    private List<Uri> collectUris(Intent intent) {
        List<Uri> uris = new ArrayList<>();
        if (intent == null) return uris;
        String action = intent.getAction();
        if (Intent.ACTION_SEND_MULTIPLE.equals(action)) {
            List<Uri> list;
            if (Build.VERSION.SDK_INT >= 33) {
                list = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM, Uri.class);
            } else {
                ArrayList<android.os.Parcelable> raw =
                        intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
                list = new ArrayList<>();
                if (raw != null) {
                    for (android.os.Parcelable parcelable : raw) {
                        if (parcelable instanceof Uri) list.add((Uri) parcelable);
                    }
                }
            }
            if (list != null) uris.addAll(list);
        } else if (Intent.ACTION_SEND.equals(action)) {
            Uri single;
            if (Build.VERSION.SDK_INT >= 33) {
                single = intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri.class);
            } else {
                @SuppressWarnings("deprecation")
                Uri old = intent.getParcelableExtra(Intent.EXTRA_STREAM);
                single = old;
            }
            if (single != null) uris.add(single);
        }
        return uris;
    }

    private String displayName(Uri uri) {
        String name = null;
        try (Cursor c = getContentResolver().query(uri, new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                int idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) name = c.getString(idx);
            }
        } catch (Exception ignored) {}
        if (name == null || name.isEmpty()) {
            String path = uri.getLastPathSegment();
            name = path == null ? "shared-file" : path;
            int slash = name.lastIndexOf('/');
            if (slash >= 0) name = name.substring(slash + 1);
        }
        return name;
    }

    private static String relativePath(File root, File file) {
        try {
            String r = root.getCanonicalPath();
            String f = file.getCanonicalPath();
            if (f.startsWith(r)) {
                String rel = f.substring(r.length());
                while (rel.startsWith(File.separator)) rel = rel.substring(1);
                return rel.replace(File.separator, "/");
            }
        } catch (Exception ignored) {}
        return file.getName();
    }
}
